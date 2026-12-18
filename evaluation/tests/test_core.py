# UVAH-CANARY-EVAL-0633456B230C8AEB
"""Unit tests for the deterministic core: unclear is never promoted; evidence rules; aggregation."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval_agent import core  # noqa: E402

MAN = {"frames": [{"id": f"F{s:02d}_{k:02d}", "shot": s} for s in range(1, 6) for k in range(6)]}


def part(v, shots=(1,), ev=("F01_00",), label="p"):
    return {"label": label, "shots": list(shots), "verdict": v, "evidence": list(ev), "observed": "x"}


def finding(pid, card, verdict, parts):
    return {"proposition_id": pid, "card": card, "verdict": verdict, "shots": [1], "evidence": ["F01_00"], "confidence": 3,
            "parts": parts, **({"unclear_reason": "not_visible"} if verdict == "unclear" else {})}


def test_derive_rules():
    d = core.derive_verdict
    assert d("hold", ["holds", "holds", "unclear"]) == "holds"        # 2 >= max(2, ceil(1.5)=2)
    assert d("hold", ["holds", "unclear", "unclear"]) == "unclear"
    assert d("hold", ["holds", "holds", "not_holds"]) == "not_holds"
    assert d("hold", ["holds"]) == "holds"                             # single part: all parts
    assert d("hold", ["unclear"]) == "unclear"
    assert d("change", ["holds", "unclear"]) == "unclear"             # strict
    assert d("irreversible", ["holds", "holds", "holds"]) == "holds"
    assert d("-", ["holds", "not_holds"]) == "not_holds"
    assert d("-", []) == "unclear"


def test_unclear_never_promoted():
    props = [{"id": "P1", "type": "state", "mode": "change", "text": "t", "shots": None}]
    f = finding("P1", "M7.state_prop", "holds", [part("holds"), part("unclear", ev=("F02_00",))])  # agent over-claims
    res = {"findings": [f]}
    viol, out = core.validate_judge_result(res, props, MAN)
    assert out[0]["verdict"] == "unclear"
    assert any(v["code"] == "VERDICT_RECOMPUTED" for v in viol)
    fam = core.aggregate(out, props)
    assert fam["F3"]["counts"]["holds"] == 0 and fam["F3"]["score"] is None and fam["F3"]["unclear_rate"] == 1.0


def test_unknown_frame_downgrades_part():
    props = [{"id": "P1", "type": "loc", "mode": "hold", "text": "t", "shots": None}]
    f = finding("P1", "M5.loc_lar", "holds", [part("holds", ev=("NOPE",)), part("holds", ev=("F01_01",))])
    viol, out = core.validate_judge_result({"findings": [f]}, props, MAN)
    codes = {v["code"] for v in viol}
    assert "UNKNOWN_FRAME_ID" in codes and "EVIDENCE_INSUFFICIENT" in codes
    assert out[0]["verdict"] == "unclear"      # one part downgraded, one left: below support threshold


def test_event_needs_two_frames():
    props = [{"id": "E1", "type": "event", "mode": "-", "text": "t", "shots": None}]
    f = finding("E1", "M8.event_prop", "holds", [part("holds", ev=("F01_00",))])
    viol, out = core.validate_judge_result({"findings": [f]}, props, MAN)
    assert out[0]["verdict"] == "unclear"
    f = finding("E1", "M8.event_prop", "holds", [part("holds", ev=("F01_00", "F01_03"))])
    viol, out = core.validate_judge_result({"findings": [f]}, props, MAN)
    assert out[0]["verdict"] == "holds"


def test_missing_and_degenerate():
    props = [{"id": "P1", "type": "id", "mode": "hold", "text": "t", "shots": None},
             {"id": "P2", "type": "id", "mode": "hold", "text": "t", "shots": None}]
    viol, out = core.validate_judge_result({"findings": []}, props, MAN)
    assert [v["code"] for v in viol] == ["MISSING_FINDING", "MISSING_FINDING"]
    fam = core.aggregate(out, props)
    assert fam["F1"]["counts"]["missing"] == 2 and fam["F1"]["score_floor"] == 0.0 and fam["F1"]["unclear_rate"] == 1.0
    f = finding("P1", "M3.id_prop", "holds", [part("holds"), part("holds", ev=("F01_00", "F01_01"))])
    viol, out = core.validate_judge_result({"findings": [f]}, props[:1], MAN)
    assert core.aggregate(out, props[:1])["F1"]["score"] == 1.0
    assert core.aggregate(out, props[:1], degenerate=True)["F1"]["score_floor"] == 0.0


def test_schemas_valid():
    from jsonschema import Draft202012Validator
    for f in (core.SCHEMAS).glob("*.json"):
        Draft202012Validator.check_schema(json.loads(f.read_text(encoding="utf-8")))


def test_schema_rejects_bad_judge_result():
    bad = {"schema": "uvah.judge_result/0.1", "video_id": "v",
           "findings": [{"proposition_id": "P", "card": "M3.id_prop", "verdict": "maybe", "shots": [1], "evidence": [],
                         "confidence": 3, "parts": []}]}
    assert core.schema_errors(bad, "judge_result.schema.json")
    nounclearreason = {"schema": "uvah.judge_result/0.1", "video_id": "v",
                       "findings": [finding("P", "M3.id_prop", "unclear", [part("unclear")])]}
    del nounclearreason["findings"][0]["unclear_reason"]
    assert core.schema_errors(nounclearreason, "judge_result.schema.json")


def test_hedged_holds_is_downgraded():
    props = [{"id": "P1", "type": "state", "mode": "change", "text": "t", "shots": None}]
    hedged = part("holds", ev=("F01_00", "F01_01")); hedged["observed"] = "The item is not clearly the notebook but it seems to be"
    f = finding("P1", "M7.state_prop", "holds", [hedged, part("holds", ev=("F02_00",), shots=(2,))])
    viol, out = core.validate_judge_result({"findings": [f]}, props, MAN)
    assert any(v["code"] == "HEDGED_EVIDENCE" for v in viol) and out[0]["verdict"] == "unclear"


def test_normalise_repairs_without_changing_verdicts():
    f = finding("P1", "M3.id_prop", "unclear", [part("unclear")])
    f["unclear_reason"] = "cropped"
    f["parts"][0]["unclear_reason"] = "something odd"
    f["parts"][0]["observed"] = "x" * 400
    res, viol = core.normalise_judge_result({"schema": "uvah.judge_result/0.1", "video_id": "v", "findings": [f]})
    assert not core.schema_errors(res, "judge_result.schema.json")
    assert res["findings"][0]["verdict"] == "unclear" and len(viol) == 3


def test_empty_shots_only_allowed_for_unclear():
    props = [{"id": "E1", "type": "event", "mode": "-", "text": "t", "shots": None}]
    pt = part("unclear", shots=(1,)); pt["shots"] = []
    f = finding("E1", "M8.event_prop", "unclear", [pt])
    assert not core.schema_errors({"schema": "uvah.judge_result/0.1", "video_id": "v", "findings": [f]}, "judge_result.schema.json")
    bad = part("holds", ev=("F01_00", "F01_03")); bad["shots"] = []
    f = finding("E1", "M8.event_prop", "holds", [bad])
    viol, out = core.validate_judge_result({"findings": [f]}, props, MAN)
    assert out[0]["verdict"] == "unclear"


def _obs(shot, label, v="holds", ev=None):
    return {"label": f"shot {shot}", "shots": [shot], "verdict": v, "evidence": ev or [f"F{shot:02d}_00"], "observed": "x", "state_label": label}


def test_state_observation_table():
    props = [{"id": "S1", "type": "state", "mode": "irreversible", "text": "t", "shots": None}]

    def run(parts, ns=2):
        f = finding("S1", "M7.state_prop", "holds", parts)
        f["n_stages"] = ns
        viol, out = core.validate_judge_result({"findings": [f]}, props, MAN)
        return out[0]
    assert run([_obs(1, 0), _obs(2, 0), _obs(3, 1), _obs(4, 1)])["verdict"] == "holds"
    assert run([_obs(1, 0), _obs(3, 1), _obs(4, 0)])["verdict"] == "not_holds"        # reversion
    assert run([_obs(1, 1), _obs(3, 0)])["verdict"] == "not_holds"                    # wrong order
    assert run([_obs(1, 0), _obs(2, 0)])["verdict"] == "unclear"                       # final stage never seen
    assert run([_obs(1, 0), _obs(2, 0, "unclear")])["verdict"] == "unclear"
    assert run([_obs(1, 0), _obs(2, 5)])["verdict"] == "unclear"                       # label out of range -> unclear part
    r = run([_obs(1, 0), _obs(2, 1)])
    fam = core.aggregate([r], props)
    assert fam["F3"]["components"][0]["extras"]["completion"] == 1.0


def test_pool_compare_and_roundtrip(tmp_path):
    import json as _j
    from eval_agent import pool
    props = [{"id": "S1", "type": "state", "mode": "roundtrip", "text": "t", "shots": None},
             {"id": "I1#anchor", "type": "id", "mode": "hold", "text": "t", "shots": None, "family": "F5"}]
    f = finding("S1", "M7.state_prop", "holds", [_obs(1, 0), _obs(2, 1), _obs(3, 2)]); f["n_stages"] = 3
    viol, out = core.validate_judge_result({"findings": [f]}, props[:1], MAN)
    assert out[0]["verdict"] == "holds"                      # roundtrip: return is its own stage
    fam = core.aggregate([], props)
    assert set(fam) == {"F3", "F5"} and fam["F5"]["counts"]["missing"] == 1
    for judge, v in (("a", "holds"), ("b", "unclear")):
        d = tmp_path / judge / "vid1"; d.mkdir(parents=True)
        fm = core.aggregate([{**out[0], "verdict": v, "parts": out[0]["parts"]}], props[:1])
        (d / "eval_output.json").write_text(_j.dumps({"judge": {"agent": judge, "model": judge}, "inputs": {"cards": []},
            "findings": [{"proposition_id": "S1", "verdict": v}], "families": fm}), encoding="utf-8")
    r = pool.compare(tmp_path / "a", tmp_path / "b", B=50)
    assert r["propositions"] == 1 and r["unclear_only_b"] == 1 and r["holds_not_holds_flips"] == 0


def test_video_evidence_rule():
    man = {"frames": [{"id": "F01_00", "shot": 1, "t_s": 1.0}, {"id": "F01_01", "shot": 1, "t_s": 3.0}, {"id": "F02_00", "shot": 2, "t_s": 9.0}]}
    props = [{"id": "P1", "type": "state", "mode": "change", "text": "t", "shots": None}]

    def run(ev, ctx):
        pt = _obs(1, 0, ev=ev)
        pt["video_evidence"] = [{"call_id": "c1", "start_s": 0.5, "end_s": 3.5}]
        pt2 = _obs(2, 1, ev=["F02_00"])
        f = finding("P1", "M7.state_prop", "holds", [pt, pt2]); f["n_stages"] = 2
        viol, out = core.validate_judge_result({"findings": [f]}, props, man, ctx)
        return viol, out[0]
    log = {"c1": {"status": "ok", "proposition_id": "P1", "start_s": 0.0, "end_s": 4.0}}
    v, o = run(["F01_00"], {"log": log, "read_frames": {"F01_00", "F02_00"}})
    assert o["verdict"] == "holds" and o["parts"][0]["video_evidence"][0]["frame_ids"] == ["F01_00", "F01_01"]
    v, o = run(["F02_00"], {"log": log, "read_frames": {"F02_00"}})              # cites no frame from the range
    assert o["verdict"] == "unclear" and any(x["code"] == "VIDEO_EVIDENCE_UNCORROBORATED" for x in v)
    v, o = run(["F01_00"], {"log": log, "read_frames": {"F02_00"}})              # cited but never read
    assert o["verdict"] == "unclear"
    v, o = run(["F01_00"], {"log": {}, "read_frames": None})                      # invented call id
    assert o["verdict"] == "unclear" and any(x["code"] == "VIDEO_EVIDENCE_INVALID" for x in v)
    v, o = run(["F01_00"], {"log": log, "read_frames": None})                     # reads cannot be verified: range check only
    assert o["verdict"] == "holds"
