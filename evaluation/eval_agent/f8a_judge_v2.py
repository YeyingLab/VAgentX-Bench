# UVAH-CANARY-EVAL-0633456B230C8AEB
"""F8 visible-artefact judge entry (DRAFT f8a-v0.1, additive: core.py, schemas and every other pack are NOT modified).

    python -m eval_agent.f8a_judge run <run_id> <video.mp4> [--go]

Sandbox = frames (one shot = the whole clip, 6 frames) + strip + manifest + skills_f8a_v2/ only. The judge writes output/f8a_result.json; the harness validates it
(frame ids exist, class in the list, at most 8 items, none_seen consistent) and returns the validated list. Design-stage budget: counts against eval_ws/fdesign/DESIGN_BUDGET.json.
"""
from __future__ import annotations
from . import paths

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

from . import f2_judge, run_agent   # f2_judge import extends run_agent.DENY_PATHS (shared deny list)
from .prepare_sandbox import build_from_video, probe_duration

ROOT = Path(__file__).resolve().parents[1]
SB_ROOT = paths.EVAL_WS / "sandboxes" / "f58v2_f8a"
RES = paths.EVAL_WS / "f58v2_results" / "f8a_scratch"
CAP_FILE = paths.EVAL_WS / "pilot" / "scoring" / "TOKEN_CAP.json"
BUD_FILE = paths.EVAL_WS / "fdesign" / "DESIGN_BUDGET.json"
SKILLS = sorted(p.name for p in (ROOT / "skills_f8a_v2").iterdir() if p.is_dir())
TASK = ("You are the F8 visible-artefact evaluation agent. Read skills/uvah-f8a-agent/SKILL.md first and follow it exactly. Look at every frame in this sandbox, list the visible picture artefacts "
        "label first with frame ids, and write the single file output/f8a_result.json. Use only files inside this working directory.")
CLASSES = {"body_distortion", "object_deformation", "ghosting_double", "duplicate_object", "smear_melt", "text_garble", "other"}


def pack_sha() -> str:
    return hashlib.sha256(b"".join((ROOT / "skills_f8a_v2" / n / "SKILL.md").read_bytes() for n in SKILLS)).hexdigest()


def build(run_id: str, video: Path) -> Path:
    sb = SB_ROOT / run_id
    dur = probe_duration(video)
    build_from_video(sb, video, run_id, [], "nat", None, 6, bounds=[(0.0, float(dur))], shot_ids=[1])
    for p in (sb / "skills").iterdir():
        shutil.rmtree(p)
    for n in SKILLS:
        shutil.copytree(ROOT / "skills_f8a_v2" / n, sb / "skills" / n)
    return sb


def validate(sb: Path):
    man = json.loads((sb / "frames" / "manifest.json").read_text(encoding="utf-8"))
    ids = {f["id"]: f for f in man["frames"]}
    rp = sb / "output" / "f8a_result.json"
    if not rp.exists():
        return None, [{"code": "NO_RESULT_FILE", "detail": "agent did not write output/f8a_result.json"}]
    try:
        res = json.loads(rp.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return None, [{"code": "SCHEMA_INVALID", "detail": str(e)}]
    viol, items = [], []
    for a in (res.get("artefacts") or [])[:8]:
        if not isinstance(a, dict):
            viol.append({"code": "BAD_ITEM", "detail": repr(a)[:80]}); continue
        fr, cl, cf = a.get("frame"), a.get("class"), a.get("confidence")
        if fr not in ids:
            viol.append({"code": "UNKNOWN_FRAME_ID", "detail": str(fr)}); continue
        if cl not in CLASSES:
            viol.append({"code": "BAD_CLASS", "detail": str(cl)}); continue
        cf = cf if isinstance(cf, int) and not isinstance(cf, bool) and 1 <= cf <= 5 else None
        if cf is None:
            viol.append({"code": "BAD_CONFIDENCE", "detail": f"{fr} {cl}"}); continue
        sup = sorted({s for s in (a.get("supporting_frames") or []) if s in ids} | {fr})
        raw_cf = cf
        if cf >= 3 and len(sup) < 2:   # v2 rule: multi-frame support; harness caps single-frame flags at 2
            cf = 2
            viol.append({"code": "SINGLE_FRAME_CAPPED", "detail": f"{fr} {cl}: raw confidence {raw_cf} -> 2"})
        items.append({"frame": fr, "t": ids[fr].get("t_s"), "class": cl, "where": str(a.get("where", ""))[:200], "confidence": cf, "raw_confidence": raw_cf, "supporting_frames": sup})
    if len(res.get("artefacts") or []) > 8:
        viol.append({"code": "TOO_MANY_ITEMS", "detail": str(len(res["artefacts"]))})
    ns = res.get("none_seen")
    if ns is True and any(i["confidence"] >= 3 for i in items):
        viol.append({"code": "NONE_SEEN_INCONSISTENT", "detail": "none_seen true with confidence>=3 items"})
    if ns is False and not items:
        viol.append({"code": "NONE_SEEN_FALSE_NO_ITEMS", "detail": "none_seen false with no valid items"})
    return {"frames_readable": res.get("frames_readable"), "none_seen": ns, "artefacts": items, "note": res.get("note", "")}, viol


def add_tokens(n: int) -> None:
    n = int(n or 0)
    for f, k in ((CAP_FILE, "used_tokens"), (BUD_FILE, "used_tokens")):
        c = json.loads(f.read_text(encoding="utf-8")); c[k] += n; f.write_text(json.dumps(c), encoding="utf-8")


def run_one(run_id: str, video: Path, go: bool):
    sb = build(run_id, video)
    if not go:
        return None
    cap = json.loads(CAP_FILE.read_text(encoding="utf-8")); bud = json.loads(BUD_FILE.read_text(encoding="utf-8"))
    if cap["used_tokens"] >= 0.8 * cap["cap_tokens"]:
        raise SystemExit("usage near the 80% line: stop and report")
    out = RES / run_id
    out.mkdir(parents=True, exist_ok=True)
    info = run_agent.run_agent(sb, model="sonnet", traj_path=out / "trajectory.jsonl", task=TASK)
    r, viol = validate(sb)
    res = {"schema": "uvah.f8a_eval_output/0.2-v2trial", "run_id": run_id, "f8a_skill_pack_sha256": pack_sha(), "judge": {"model": info.get("model"), "usage": {"input_tokens": info.get("input_tokens"), "output_tokens": info.get("output_tokens")}},
           "result": r, "violations": viol, "cost": {"tokens": info.get("tokens")}, "rc": info.get("rc")}
    (out / "f8a_eval_output.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    add_tokens(info.get("tokens"))
    print(json.dumps({"run": run_id, "tokens": info.get("tokens"), "violations": sorted({v["code"] for v in viol}), "n_items": len((r or {}).get("artefacts", []))}), flush=True)
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("run_id")
    ap.add_argument("video")
    ap.add_argument("--go", action="store_true")
    a = ap.parse_args(argv)
    run_one(a.run_id, Path(a.video), a.go)
    return 0


if __name__ == "__main__":
    sys.exit(main())
