"""Interface test suite. Real and mock backends must pass the same checks.
Usage: python -m uvah_bus.tests.interface [--backend mock]   (the real backend run is limited to the cheap checks)."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import traceback
from pathlib import Path

from uvah_bus import Bus
from uvah_bus.store import RunContext
from uvah_bus.verify import verify_run

RESULT_FIELDS = {"ok", "status", "error_code", "error_message", "call_id", "seq", "cost_usd", "cum_cost_usd", "output_path", "latency_s"}


def _bus(tmp, backend="mock", **kw):
    ctx = RunContext(Path(tmp), "main", "C0.str", "st1", "main.C0.str.st1.r01", backend)
    kw.setdefault("retry_sleep_s", 0.0)
    kw.setdefault("use_task_ledger", False)
    return Bus(ctx=ctx, backend=backend, **kw)


def _fields(r):
    assert RESULT_FIELDS <= set(r), f"missing result fields: {RESULT_FIELDS - set(r)}"


def t_image_and_video_fields(backend):
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend)
        im = b.gen_image("a lamp in a noodle shop", shot_id="shot01")
        _fields(im); assert im["ok"] and im["size"] == [1280, 704] and im["output_path"] == "images/shot01_i1.png", im
        v = b.gen_video("the lamp flickers", im["output_path"], shot_id="shot01")
        _fields(v); assert v["ok"] and v["output_path"] == "clips/shot01_v1.mp4" and v["fps"] == 24, v
        assert v["size"] == [1280, 704]
        assert verify_run(d)["ok"], verify_run(d)


def t_missing_first_frame_blocked(backend):
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend)
        r = b.gen_video("x", None, shot_id="shot01")
        _fields(r); assert not r["ok"] and r["error_code"] == "MISSING_FIRST_FRAME" and r["status"] == "blocked" and r["cost_usd"] == 0
        assert verify_run(d)["ok"]


def t_invalid_arguments(backend):
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend)
        assert b.gen_image("")["error_code"] == "INVALID_ARGUMENT"
        assert b.gen_image("x", ["nope.png"])["error_code"] == "FILE_NOT_FOUND"
        im = b.gen_image("x", shot_id="shot01")
        assert b.gen_image("x", [im["output_path"]] * 11)["error_code"] == "INVALID_ARGUMENT"
        assert b.gen_video("x", im["output_path"], seconds=10)["error_code"] == "UNSUPPORTED_DURATION"
        assert b.gen_video("x", im["output_path"], seconds=999)["error_code"] == "UNSUPPORTED_DURATION"
        b2 = _bus(str(Path(d) / "free"), backend, fixed_clip_seconds=None)
        assert b2.gen_video("x", b2.gen_image("i", shot_id="shot01")["output_path"], seconds=999)["error_code"] == "INVALID_ARGUMENT"
        assert b.gen_video("x", "missing.png")["error_code"] == "FILE_NOT_FOUND"
        assert verify_run(d)["ok"], verify_run(d)


def t_redo_row_before_gen(backend):
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend)
        im = b.gen_image("x", shot_id="shot02")
        b.gen_video("a", im["output_path"], shot_id="shot02")
        r = b.gen_video("b", im["output_path"], shot_id="shot02", params={"redo_reason": "check_failed"})
        rows = [json.loads(l) for l in (Path(d) / "trace.jsonl").read_text().splitlines()]
        types = [x["type"] for x in rows]
        assert types[-2:] == ["redo", "gen_video"], types
        assert rows[-2]["args"]["reason"] == "check_failed" and rows[-2]["args"]["prev_call_id"] == rows[-3]["call_id"]
        assert r["output_path"] == "clips/shot02_v2.mp4"
        assert verify_run(d)["ok"]


def t_shot_cap_and_budget(backend):
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend, per_shot_max_video_calls=2)
        im = b.gen_image("x", shot_id="shot01")
        assert b.gen_video("a", im["output_path"], shot_id="shot01")["ok"]
        assert b.gen_video("b", im["output_path"], shot_id="shot01")["ok"]
        r = b.gen_video("c", im["output_path"], shot_id="shot01")
        assert r["error_code"] == "SHOT_CAP_EXCEEDED" and r["status"] == "blocked"
        assert verify_run(d)["ok"]


def t_view_ack_note_submit(backend):
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend)
        im = b.gen_image("x", shot_id="shot01")
        v = b.gen_video("SECRETPROMPT clip", im["output_path"], shot_id="shot01")
        f = b.extract_frame(v["output_path"], 0.5); assert f["ok"] and f["output_path"] == "frames/shot01_v1_f00.png", f
        s = b.view_frames(v["output_path"], n=4); assert s["ok"] and s["output_path"].startswith("views/")
        a = b.ack_view(s["call_id"], "WRONG1"); assert a["ok"] and a["match"] is False
        assert b.note("judgement", {"shot": "shot01", "verdict": "pass"})["ok"]
        assert b.note("claim_done", {"shots": ["shot01"]})["ok"]
        assert b.note("plan", {"n_shots": 1}, text="plan text")["ok"]
        c = b.concat([v["output_path"]], "final.mp4"); assert c["ok"], c
        sub = b.submit_final("final.mp4"); assert sub["ok"], sub
        assert not b.submit_final("final.mp4")["ok"]
        vr = verify_run(d, require_submit=True, expect_clips=1)
        assert vr["ok"], vr
        trace = (Path(d) / "trace.jsonl").read_text()
        led = (Path(d) / "ledger.jsonl").read_text()
        assert "plan text" not in trace and "SECRETPROMPT" not in trace + led
        assert any("SECRETPROMPT" in p.read_text() for p in (Path(d) / "prompts").glob("*.txt"))


def t_mock_error_injection(backend):
    if backend != "mock":
        return
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend)
        im = b.gen_image("x", shot_id="shot01")
        r = b.gen_video("a", im["output_path"], shot_id="shot01", params={"mock_error": "CONTENT_BLOCKED"})
        assert r["error_code"] == "CONTENT_BLOCKED" and r["status"] == "error" and r["output_path"] is None
        assert not list((Path(d) / "clips").glob("*.mp4"))
        r = b.gen_video("a2", im["output_path"], shot_id="shot03", params={"mock_error": "BACKEND_ERROR"})
        assert r["error_code"] == "RETRY_LIMIT"
        assert verify_run(d)["ok"], verify_run(d)


def t_budget_hard_stop(backend):
    if backend != "mock":
        return
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend, mock_charges=True, budget_usd=0.2)
        im = b.gen_image("x", shot_id="shot01")           # 0.035
        assert im["ok"] and abs(im["cost_usd"] - 0.035) < 1e-9
        r = b.gen_video("a", im["output_path"], shot_id="shot01")          # 0.025*6 = 0.15 -> 0.185 ok
        assert r["ok"]
        r2 = b.gen_video("b", im["output_path"], shot_id="shot02")         # would reach 0.335 > 0.2
        assert r2["error_code"] == "BUDGET_EXCEEDED" and r2["cost_usd"] == 0
        vr = verify_run(d); assert vr["ok"] and abs(vr["stats"]["cost_usd"] - 0.185) < 1e-6, vr


def t_image_size_refs_capabilities(backend):
    from PIL import Image
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend)
        caps = b.image_capabilities()
        assert {"default_size", "max_reference_images", "supports_edit"} <= set(caps) and ("sizes" in caps) != ("ranges" in caps), caps
        dw, dh = caps["default_size"]
        r = b.gen_image("wide", shot_id="shot01", size={"width": dw, "height": dh})
        assert r["ok"] and r["size"] == [dw, dh]
        assert b.gen_image("odd", size={"width": 7, "height": -1})["error_code"] == "INVALID_ARGUMENT"
        assert b.gen_image("huge", size={"width": 99999, "height": 99999})["error_code"] == "UNSUPPORTED_SIZE"
        row = [json.loads(l) for l in (Path(d) / "trace.jsonl").read_text().splitlines()][0]
        assert row["args"]["size"] == [dw, dh] and row["args"]["n_refs"] == 0
        led = [json.loads(l) for l in (Path(d) / "ledger.jsonl").read_text().splitlines()][0]
        assert led["units"]["width"] == dw and led["units"]["n_refs"] == 0
        r2 = b.gen_image("with ref", [r["output_path"]], shot_id="shot02")
        assert r2["ok"], r2
        led = [json.loads(l) for l in (Path(d) / "ledger.jsonl").read_text().splitlines()]
        assert any(x["units"].get("n_refs") == 1 for x in led if x["tool"] == "gen_image")
        assert verify_run(d)["ok"]


def t_mock_exact_size(backend):
    if backend != "mock":
        return
    from PIL import Image
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend)
        r = b.gen_image("two to one", shot_id="shot01", size={"width": 1408, "height": 704})
        assert r["ok"] and Image.open(Path(d) / r["output_path"]).size == (1408, 704)
        v = b.gen_video("move", r["output_path"], shot_id="shot01")       # a 2:1 first frame still gives a 1280x704 clip
        assert v["ok"] and v["size"] == [1280, 704]


def t_infra_retry_on_empty_output(backend):
    if backend != "mock":
        return
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend, mock_charges=True, budget_usd=5)
        r = b.gen_image("silent empty result", shot_id="shot01", params={"mock_error_once": "OUTPUT_INVALID"})
        assert r["ok"] and r["infra_retry"] is True and r["output_path"] == "images/shot01_i1.png", r
        rows = [json.loads(l) for l in (Path(d) / "trace.jsonl").read_text().splitlines()]
        assert [x["type"] for x in rows] == ["gen_image", "gen_image"] and not any(x["type"] == "redo" for x in rows)
        assert rows[0]["error_code"] == "OUTPUT_INVALID" and rows[1]["args"]["infra_retry"] is True
        led = [json.loads(l) for l in (Path(d) / "ledger.jsonl").read_text().splitlines()]
        assert [x.get("infra_retry", False) for x in led] == [False, True] and abs(sum(x["cost_usd"] for x in led) - 0.07) < 1e-9
        assert b.ledger()["per_shot"]["img:shot01"] == 1                 # the agent's per-shot cap is not consumed
        v = b.gen_video("clip", r["output_path"], shot_id="shot01", params={"mock_error_once": "OUTPUT_INVALID"})
        assert v["ok"] and v["infra_retry"] and v["output_path"] == "clips/shot01_v1.mp4"
        # content blocks are never retried
        b2 = b.gen_image("blocked", shot_id="shot02", params={"mock_error": "CONTENT_BLOCKED"})
        assert b2["error_code"] == "CONTENT_BLOCKED" and not b2.get("infra_retry")
        vr = verify_run(d)
        assert vr["ok"] and vr["stats"]["infra_retries"] == 2 and vr["stats"]["infra_retries_recovered"] == 2, vr
        # a persistent empty result: one retry only, then the failure is returned
        b3 = b.gen_image("always empty", shot_id="shot03", params={"mock_error": "OUTPUT_INVALID"})
        assert b3["error_code"] == "OUTPUT_INVALID"
        n = sum(1 for l in (Path(d) / "trace.jsonl").read_text().splitlines() if '"shot03"' in l)
        assert n == 2, n


def t_generation_cap(backend):
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend, max_gen_calls=3)
        im = b.gen_image("a", shot_id="shot01")
        assert b.gen_video("v", im["output_path"], shot_id="shot01")["ok"]
        assert b.gen_image("b", shot_id="shot02")["ok"]
        r = b.gen_image("c", shot_id="shot03")
        assert r["error_code"] == "GENERATION_CAP_EXCEEDED" and r["status"] == "blocked" and r["cost_usd"] == 0
        assert b.ledger()["gen_calls"] == 3
        assert verify_run(d)["ok"]


def t_film_prefix_and_price_by_refs(backend):
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend)
        im = b.gen_image("a", shot_id="shot01")
        assert b.gen_video("v", "film/" + im["output_path"], shot_id="shot01")["ok"]       # ./film link used by agent sessions
        r = b.gen_image("with ref", [im["output_path"]], shot_id="shot02")
        assert r["ok"] and b.backend.price_image(1) >= 0


def t_retry_limit_respects_billed_flag(backend):
    if backend != "mock":
        return
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend, mock_charges=True, budget_usd=5)
        r = b.gen_image("x", shot_id="shot01", params={"mock_error": "BACKEND_ERROR", "mock_billed": False})
        assert r["error_code"] == "RETRY_LIMIT" and r["cost_usd"] == 0.0, r
        r = b.gen_image("y", shot_id="shot02", params={"mock_error": "BACKEND_ERROR", "mock_billed": True})
        assert r["error_code"] == "RETRY_LIMIT" and abs(r["cost_usd"] - 0.035) < 1e-9, r
        r = b.gen_image("z", shot_id="shot03", params={"mock_error": "BACKEND_ERROR"})        # default for BACKEND_ERROR: billed
        assert abs(r["cost_usd"] - 0.035) < 1e-9
        led = [json.loads(l) for l in (Path(d) / "ledger.jsonl").read_text().splitlines()]
        assert [x["cost_usd"] for x in led] == [0.0, 0.035, 0.035]
        assert b.ledger()["reserved_usd"] == 0.07            # the unbilled reservation was given back
        assert verify_run(d)["ok"]


def t_expect_clips_ignores_unbound_clips(backend):
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend)
        for i in (1, 2):
            im = b.gen_image("x", shot_id=f"shot0{i}")
            assert b.gen_video("v", im["output_path"], shot_id=f"shot0{i}")["ok"]
        im = b.gen_image("transition frame")
        assert b.gen_video("transition", im["output_path"])["ok"]            # no shot id: a transition clip
        vr = verify_run(d, expect_clips=2)
        assert vr["ok"], vr["errors"]
        assert vr["stats"]["unbound_clips"] == 1 and vr["stats"]["clips"] == 3
        assert not verify_run(d, expect_clips=3)["ok"]


def t_claim_status_field(backend):
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, backend)
        assert b.note("claim_done", {"shots": ["shot01"]})["ok"]
        assert b.note("claim_done", {"shots": ["shot02"], "status": "delivered_degraded"})["ok"]
        r = b.note("claim_done", {"shots": ["shot03"], "status": "perfect"})
        assert not r["ok"] and r["error_code"] == "INVALID_ARGUMENT"
        rows = [json.loads(l) for l in (Path(d) / "trace.jsonl").read_text().splitlines() if '"claim"' in l and '"status": "ok"' in l]
        assert [x["args"]["status"] for x in rows] == ["done", "delivered_degraded"]
        vr = verify_run(d)
        assert vr["ok"], vr["errors"]
        assert vr["stats"]["claims_degraded"] == 1


def t_provider_timeout_is_not_retried_and_stays_billed(backend):
    if backend != "mock":
        return
    from uvah_bus.common import BackendError
    class Slow(__import__("uvah_bus.backends.mock", fromlist=["MockBackend"]).MockBackend):
        calls = 0
        def image(self, *a, **k):
            Slow.calls += 1
            e = BackendError("BACKEND_TIMEOUT", "PROVIDER_TIMEOUT: task abc did not finish before the deadline")
            e.provider_timeout, e.may_be_charged, e.task_id = True, True, "abc"
            raise e
    with tempfile.TemporaryDirectory() as d:
        b = _bus(d, Slow(mock_charges=True), budget_usd=5)
        r = b.gen_image("x", shot_id="shot01")
        assert r["error_code"] == "PROVIDER_TIMEOUT" and abs(r["cost_usd"] - 0.035) < 1e-9 and Slow.calls == 1, (r, Slow.calls)
        led = [json.loads(l) for l in (Path(d) / "ledger.jsonl").read_text().splitlines()]
        assert led[0]["request_id"] == "abc" and led[0]["billed"] is True
        assert verify_run(d)["ok"]
        # a plain network timeout (no provider_timeout flag) is still retried once, as before
        r = _bus(str(Path(d) / "plain"), backend, mock_charges=True).gen_image("y", shot_id="shot01", params={"mock_error": "BACKEND_TIMEOUT"})
        assert r["error_code"] == "RETRY_LIMIT"


TESTS = [v for k, v in sorted(globals().items()) if k.startswith("t_")]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--backend", default="mock"); a = ap.parse_args()
    bad = 0
    for t in TESTS:
        try:
            t(a.backend); print("PASS", t.__name__)
        except Exception:
            bad += 1; print("FAIL", t.__name__); traceback.print_exc()
    print(f"{len(TESTS) - bad}/{len(TESTS)} passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
