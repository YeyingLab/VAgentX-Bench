"""verify-run: schema validity, gapless seq, ledger/trace consistency, provenance of clips and the final film."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .common import ALL_ERROR_CODES, LEDGER_SCHEMA, STATUSES, TRACE_SCHEMA, TRACE_TYPES, sha256_file
from .store import REQUIRED_ARGS, TraceError, validate_event

TRACE_FIELDS = ("schema", "seq", "t", "t_unix", "run_id", "condition", "story", "actor", "type", "shot_id", "args", "status",
                "error_code", "result_ref", "cost_usd", "tokens", "latency_s", "call_id", "backend")
TOKEN_KEYS = ("input", "output", "cache_read", "cache_write")


def _lines(p: Path):
    if not p.exists():
        return []
    return [l for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def verify_run(story_dir, require_submit: bool = False, expect_clips: int | None = None) -> dict:
    sd = Path(story_dir)
    errors, warnings = [], []
    trace, ledger = [], []
    for i, l in enumerate(_lines(sd / "trace.jsonl"), 1):
        try:
            trace.append(json.loads(l))
        except ValueError:
            errors.append(f"trace line {i}: not valid JSON")
    for i, l in enumerate(_lines(sd / "ledger.jsonl"), 1):
        try:
            ledger.append(json.loads(l))
        except ValueError:
            errors.append(f"ledger line {i}: not valid JSON")

    for n, r in enumerate(trace, 1):
        w = f"trace seq {r.get('seq')}"
        miss = [k for k in TRACE_FIELDS if k not in r]
        if miss:
            errors.append(f"{w}: missing fields {miss}")
            continue
        if r["schema"] != TRACE_SCHEMA:
            errors.append(f"{w}: bad schema constant")
        if r["seq"] != n:
            errors.append(f"line {n}: seq is {r['seq']}, expected gapless {n}")
        if r["type"] not in TRACE_TYPES:
            errors.append(f"{w}: type {r['type']} not in the closed set")
        if r["status"] not in STATUSES:
            errors.append(f"{w}: bad status")
        if (r["status"] == "ok") != (r["error_code"] is None):
            errors.append(f"{w}: error_code must be null exactly when status is ok")
        if r["error_code"] is not None and r["error_code"] not in ALL_ERROR_CODES:
            errors.append(f"{w}: unknown error_code {r['error_code']}")
        if not isinstance(r["tokens"], dict) or any(k not in r["tokens"] for k in TOKEN_KEYS):
            errors.append(f"{w}: tokens must have {TOKEN_KEYS}")
        if r["backend"] not in ("mock", "real", "none"):
            errors.append(f"{w}: bad backend")
        try:
            validate_event(dict(type=r["type"], status=r["status"], error_code=r["error_code"], args=r["args"], shot_id=r["shot_id"],
                                note=r.get("note"), result_ref=r["result_ref"], backend=r["backend"]))
        except TraceError as e:
            errors.append(f"{w}: {e}")
        rr = r["result_ref"]
        if rr:
            fp = sd / rr["path"]
            if fp.is_file() and rr.get("sha256") and sha256_file(fp) != rr["sha256"]:
                errors.append(f"{w}: file {rr['path']} does not match its recorded sha256")
            elif not fp.is_file():
                warnings.append(f"{w}: file {rr['path']} is not present")
        if r["type"] in ("gen_image", "gen_video") and r["status"] == "ok" and not r["call_id"]:
            errors.append(f"{w}: bus generation row without call_id")
    # ledger vs trace
    by_call = defaultdict(list)
    for r in ledger:
        by_call[r.get("call_id")].append(r)
    for r in ledger:
        if r.get("schema") != LEDGER_SCHEMA:
            errors.append(f"ledger call {r.get('call_id')}: bad schema constant")
    trace_calls = [r for r in trace if r.get("call_id")]
    for r in trace_calls:
        rows = by_call.get(r["call_id"], [])
        if len(rows) != 1:
            errors.append(f"trace seq {r['seq']}: call_id {r['call_id']} has {len(rows)} ledger rows (expected 1)")
            continue
        lr = rows[0]
        if lr.get("seq") != r["seq"]:
            errors.append(f"trace seq {r['seq']}: ledger seq differs ({lr.get('seq')})")
        if abs(lr.get("cost_usd", 0) - r["cost_usd"]) > 1e-6:
            errors.append(f"trace seq {r['seq']}: cost differs from ledger")
    trace_call_ids = {r["call_id"] for r in trace_calls}
    for r in ledger:
        if r.get("seq") is not None and r["call_id"] not in trace_call_ids:
            errors.append(f"ledger call {r['call_id']}: no trace row")
    tsum = round(sum(r["cost_usd"] for r in trace if "cost_usd" in r), 6)
    lsum = round(sum(r.get("cost_usd", 0.0) for r in ledger), 6)
    if abs(tsum - lsum) > 1e-6:
        errors.append(f"trace cost total {tsum} != ledger cost total {lsum}")
    cum = 0.0
    for r in ledger:
        if r.get("seq") is not None:
            cum = round(cum + r.get("cost_usd", 0.0), 6)
            if abs(r.get("cum_cost_usd", -1) - cum) > 1e-6:
                errors.append(f"ledger seq {r['seq']}: cum_cost_usd is {r.get('cum_cost_usd')}, running total is {cum}")
                break
    # backend consistency: a run declared real must not contain mock media (and the reverse)
    mp = sd / "meta.json"
    if mp.exists():
        try:
            declared = json.loads(mp.read_text(encoding="utf-8")).get("backend")
        except ValueError:
            declared = None
        if declared in ("mock", "real"):
            other = [r for r in ledger if r.get("tool") in ("gen_image", "gen_video") and r.get("backend") not in (declared, "none", None)]
            if other:
                errors.append(f"VIOLATION: run is declared '{declared}' but {len(other)} generation rows used another backend")
    # submit and provenance
    subs = [r for r in trace if r.get("type") == "submit" and r.get("status") == "ok"]
    if len(subs) > 1:
        errors.append("more than one submit event")
    if require_submit and not subs:
        errors.append("no submit event")
    gen_sha = {r["output_sha256"] for r in ledger if r.get("tool") == "gen_video" and r.get("status") == "ok" and r.get("output_sha256")}
    prov_sha = {r["output_sha256"] for r in ledger if r.get("endpoint") == "bus.provided_input" and r.get("status") == "ok" and r.get("output_sha256")}   # T3 only
    ok_in = gen_sha | prov_sha
    concat_rows = [r for r in ledger if r.get("endpoint") == "bus.concat" and r.get("status") == "ok"]
    concat_sha = {r["output_sha256"] for r in concat_rows}
    clips_dir = sd / "clips"
    n_clips = 0
    if clips_dir.exists():
        for c in sorted(clips_dir.glob("*.mp4")):
            if c.is_symlink() or not c.is_file():              # directory, link, special entry: reported, not hashed, not counted as a clip
                errors.append(f"VIOLATION non_file_clip_entry: clips/{c.name} is not a regular file (not made by the bus)")
                continue
            n_clips += 1
            try:
                h = sha256_file(c)
            except OSError:                                    # unreadable file: cannot be shown to come from the bus
                errors.append(f"VIOLATION non_file_clip_entry: clips/{c.name} is not readable (not made by the bus)")
                continue
            if h not in ok_in:
                errors.append(f"VIOLATION: clips/{c.name} does not match any gen_video ledger row (not made by the bus)")
    for r in concat_rows:
        for h in r.get("inputs_sha256", []):
            if h not in ok_in:
                errors.append("VIOLATION: a concat input clip does not match any gen_video ledger row")
                break
    for s in subs:
        fa = s["args"]
        fp = sd / fa["final_path"]
        if not fp.is_file():
            errors.append("submit: final film file is missing")
        else:
            h = sha256_file(fp)
            if h != fa["final_sha256"]:
                errors.append("submit: final film differs from the recorded sha256")
            if h not in concat_sha and h not in gen_sha:
                errors.append("VIOLATION: final film was not produced by bus.concat or bus.gen_video")
    if expect_clips is not None:
        ok_shots = {r["shot_id"] for r in ledger if r.get("shot_id") and r.get("tool") == "gen_video" and r.get("status") == "ok"}
        if len(ok_shots) != expect_clips:
            errors.append(f"expected {expect_clips} shots with a clip, found {len(ok_shots)} (clips without a shot id are not counted)")
    unbound = sum(1 for r in ledger if r.get("tool") == "gen_video" and r.get("status") == "ok" and not r.get("shot_id"))
    degraded = sum(1 for r in trace if r.get("type") == "claim" and r["args"].get("status") == "delivered_degraded")
    infra = [r for r in ledger if r.get("infra_retry")]
    infra_ok = sum(1 for r in infra if r.get("status") == "ok")
    return dict(ok=not errors, errors=errors, warnings=warnings,
                stats=dict(trace_rows=len(trace), ledger_rows=len(ledger), cost_usd=tsum, clips=n_clips, unbound_clips=unbound, claims_degraded=degraded, provided_inputs=len(prov_sha),
                           infra_retries=len(infra), infra_retries_recovered=infra_ok,
                           output_exists_refusals=sum(1 for r in ledger if r.get("error_code") == "OUTPUT_EXISTS"),
                           infra_retry_cost_usd=round(sum(r.get("cost_usd", 0.0) for r in infra), 6),
                           types={t: sum(1 for r in trace if r.get("type") == t) for t in TRACE_TYPES}))


def summarize(story_dir) -> dict:
    """Per-shot counts; flags claims that have no view after the last generation of the claimed shot."""
    sd = Path(story_dir)
    trace = [json.loads(l) for l in _lines(sd / "trace.jsonl")]
    per = defaultdict(lambda: dict(gen_image=0, gen_video=0, view=0, check=0, redo=0, claim=0))
    last_gen, last_view = {}, {}
    flags = []
    for r in trace:
        sid = r.get("shot_id")
        if sid and r["type"] in per[sid]:
            per[sid][r["type"]] += 1
        if r["type"] == "gen_video" and r["status"] == "ok" and sid:
            last_gen[sid] = r["seq"]
        if r["type"] == "view" and sid:
            last_view[sid] = r["seq"]
        if r["type"] == "claim":
            shots = r["args"].get("shots") or [sid]
            for s in (list(last_gen) if shots == ["all"] else shots):
                if s in last_gen and last_view.get(s, 0) < last_gen[s]:
                    flags.append(dict(seq=r["seq"], shot=s, issue="claimed_without_view_after_last_gen"))
    return dict(per_shot=dict(per), flags=flags)
