"""T3 "provided input clips": clips that the task gives to the agent (agent_inputs/<task>/clips_defective) may be reused in the film.

Only on when the driver sets UVAH_PROVIDED_CLIPS_DIR (T3 runs). At bus start every *.mp4 in that directory is registered in the ledger by SHA-256
as endpoint `bus.provided_input` (tool "other": no cost, not a video call, not counted against shot caps). verify accepts a concat input / clip in
clips/ when it is a gen_video output of this run OR a registered provided input with an identical SHA-256; anything else (edited, re-encoded,
external, other task) is still a violation. `write_provenance(run_dir)` records per film shot source=generated|provided_input."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .common import sha256_file

ENV = "UVAH_PROVIDED_CLIPS_DIR"
ENDPOINT = "bus.provided_input"


def _rows(sd: Path):
    p = sd / "ledger.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.is_file() else []


def registered(sd) -> dict:
    """sha256 -> original file stem for every registered provided input of the run."""
    return {r["output_sha256"]: r.get("provided_name") for r in _rows(Path(sd)) if r.get("endpoint") == ENDPOINT and r.get("status") == "ok"}


def register_from_env(store, ctx) -> int:
    d = os.environ.get(ENV)
    if not d:
        return 0
    have, n = registered(ctx.story_dir), 0
    for f in sorted(Path(d).glob("*.mp4")):
        h = sha256_file(f)
        if h in have:
            continue
        store.ledger_only(dict(schema="uvah.ledger/0.1", seq=None, call_id="provided_" + h[:12], tool="other", endpoint=ENDPOINT, status="ok",
                               error_code=None, cost_usd=0.0, units={}, run_id=ctx.run_id, condition=ctx.condition, story=ctx.story, backend="none",
                               shot_id=None, latency_s=0.0, prompt_sha256=None, output_sha256=h, request_id=None,
                               provided_name=f.stem, provided_file=f.name))
        n += 1
    return n


def write_provenance(run_dir) -> dict:
    """clip_provenance.json: the concat inputs of the film in order with source; shot_manifest.json shots get `source` (+ provided_name, sha256)."""
    sd = Path(run_dir)
    rows = _rows(sd)
    prov = registered(sd)
    gen = {r["output_sha256"] for r in rows if r.get("tool") == "gen_video" and r.get("status") == "ok" and r.get("output_sha256")}

    def src(h):
        return dict(source="provided_input", provided_name=prov[h], sha256=h) if h in prov else (dict(source="generated", sha256=h) if h in gen else dict(source="unknown", sha256=h))
    cc = [r for r in rows if r.get("endpoint") == "bus.concat" and r.get("status") == "ok"]
    out = dict(concats=[[src(h) for h in r.get("inputs_sha256", [])] for r in cc])
    (sd / "clip_provenance.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    for mp in (sd / "shot_manifest.json", sd / "deliverables" / "shot_manifest.json"):
        if not mp.is_file():
            continue
        m = json.loads(mp.read_text(encoding="utf-8"))
        for s in m.get("shots", []):
            for k in ("clip", "clip_path", "file", "video", "path"):
                v = s.get(k)
                f = (sd / v) if isinstance(v, str) else None
                if f and f.is_file():
                    s.update({x: y for x, y in src(sha256_file(f)).items() if x != "sha256"} | dict(clip_sha256=sha256_file(f)))
                    break
        mp.write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
    return out
