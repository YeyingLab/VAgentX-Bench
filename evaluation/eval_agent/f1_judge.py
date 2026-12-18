# UVAH-CANARY-EVAL-0633456B230C8AEB
"""F1 judge entry (DRAFT f1-v0.1, additive: core.py, schemas, TYPE_TO_CARD and the v1.3 skills are NOT modified).

    python -m eval_agent.f1_judge prep|run <run_id> <video.mp4> <propositions_f1.json> [--go]

Sandbox = frames + strips + manifest (as the frame judge) + the F1 units + skills_f1/ only. The judge writes output/f1_result.json. The harness validates it,
fills missing check verdicts as unclear, downgrades holds/not_holds without a valid frame id, applies the fidelity gate and returns score-ready units (f1_score).
"""
from __future__ import annotations
from . import paths

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

from . import run_agent
from .prepare_sandbox import build_from_video

ROOT = Path(__file__).resolve().parents[1]
SB_ROOT = paths.EVAL_WS / "sandboxes" / "f1"
RES = paths.EVAL_WS / "f1" / "results"
CAP_FILE = paths.EVAL_WS / "pilot" / "scoring" / "TOKEN_CAP.json"
SKILLS = sorted(p.name for p in (ROOT / "skills_f1").iterdir() if p.is_dir())
TASK = ("You are the F1 (identity consistency) evaluation agent. Read skills/uvah-f1-agent/SKILL.md first and follow it exactly. Every unit in propositions.json names its card skill "
        "in `mode`; read that card under skills/ before judging the unit. Judge every unit for the film in this sandbox, every check of every part separately, and write the single file "
        "output/f1_result.json. Use only files inside this working directory.")
V = {"holds", "not_holds", "unclear"}
REASONS = {"absent", "too_small", "turned_away", "occluded", "blurred", "style_mismatch", "fewer_than_two_dimensions", "no_anchor", "not_applicable", "dimension_not_visible", "story_event_not_visible", "no_evidence", "missing_check"}


def pack_sha() -> str:
    return hashlib.sha256(b"".join((ROOT / "skills_f1" / n / "SKILL.md").read_bytes() for n in SKILLS)).hexdigest()


def build(run_id: str, video: Path, units: list[dict]) -> Path:
    sb = SB_ROOT / run_id
    props = [{"id": u["id"], "type": "f1", "mode": u["card"], "text": f"[entity={u['entity']}][kind={u['kind']}][unit={u['unit']}][part_basis={u['part_basis']}][checks={','.join(u['checks'])}] {u['text']}"} for u in units]
    build_from_video(sb, video, run_id, props, "nat", None, 6)
    for p in (sb / "skills").iterdir():
        shutil.rmtree(p)
    for n in SKILLS:
        shutil.copytree(ROOT / "skills_f1" / n, sb / "skills" / n)
    return sb


def partkey(p: dict) -> str:
    if p.get("shots"):
        return "shot " + ",".join(str(s) for s in p["shots"])
    return str(p.get("label") or "film")


def validate(sb: Path, units: list[dict]):
    man = json.loads((sb / "frames" / "manifest.json").read_text(encoding="utf-8"))
    ids = {f["id"] for f in man["frames"]}
    viol, out = [], []
    rp = sb / "output" / "f1_result.json"
    if not rp.exists():
        return [], [{"code": "NO_RESULT_FILE", "detail": "agent did not write output/f1_result.json"}]
    try:
        res = json.loads(rp.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [], [{"code": "SCHEMA_INVALID", "detail": str(e)}]
    got = {f.get("proposition_id"): f for f in res.get("findings", []) if isinstance(f, dict)}
    for u in units:
        f = got.get(u["id"])
        if f is None:
            viol.append({"code": "MISSING_FINDING", "detail": u["id"]})
            out.append({"proposition_id": u["id"], "parts": []})
            continue
        parts = []
        for p in f.get("parts", []) or []:
            ev = [e for e in (p.get("evidence") or []) if e in ids]
            bad = [e for e in (p.get("evidence") or []) if e not in ids]
            if bad:
                viol.append({"code": "UNKNOWN_FRAME_ID", "detail": f"{u['id']} {partkey(p)}: {bad}"})
            have = {c.get("dimension"): c for c in (p.get("checks") or []) if isinstance(c, dict)}
            checks = []
            for d in u["checks"]:
                c = have.get(d)
                if c is None:
                    viol.append({"code": "CHECK_MISSING_FILLED_UNCLEAR", "detail": f"{u['id']} {partkey(p)} {d}"})
                    checks.append({"dimension": d, "verdict": "unclear", "reason": "missing_check"})
                    continue
                v, r = c.get("verdict"), c.get("reason")
                if v not in V:
                    viol.append({"code": "BAD_CHECK_VERDICT", "detail": f"{u['id']} {partkey(p)} {d}"})
                    v = "unclear"
                if v in ("holds", "not_holds") and not ev:
                    viol.append({"code": "EVIDENCE_INSUFFICIENT", "detail": f"{u['id']} {partkey(p)} {d}: downgraded to unclear"})
                    v, r = "unclear", "no_evidence"
                if v == "unclear" and r not in REASONS:
                    r = "dimension_not_visible" if r is None else r
                checks.append({"dimension": d, "verdict": v, "reason": r if v == "unclear" else None, "observed": c.get("observed", "")})
            parts.append({"key": partkey(p), "state": p.get("state"), "view": p.get("view"), "evidence": ev, "observed": p.get("observed", ""), "checks": checks})
        out.append({"proposition_id": u["id"], "parts": parts, "judge_verdict": f.get("verdict"), "note": f.get("note", "")})
    return out, viol


def score_units(findings: list[dict], units: list[dict]) -> list[dict]:
    """f1_score input; fidelity gate: a (entity, shot) whose outfit_vs_brief part has a not_holds check is excluded from the consistency units."""
    fm = {f["proposition_id"]: f for f in findings}
    gate_bad = set()
    for u in units:
        if u["unit"] == "outfit_vs_brief":
            for p in fm.get(u["id"], {}).get("parts", []):
                if any(c["verdict"] == "not_holds" for c in p["checks"]):
                    gate_bad.add((u["entity"], p["key"]))
    su = []
    for u in units:
        gated = u["unit"] in ("identity_cross_shot", "outfit_vs_anchor", "within_shot")
        checks = []
        for d in u["checks"]:
            parts = []
            for p in fm.get(u["id"], {}).get("parts", []):
                c = next((c for c in p["checks"] if c["dimension"] == d), None)
                if c is None:
                    continue
                parts.append({"shot": p["key"], "verdict": c["verdict"], "gate": not (gated and (u["entity"], p["key"]) in gate_bad), "reason": c.get("reason"), "evidence": p["evidence"]})
            checks.append({"dim": d, "parts": parts, "min_parts": u["min_parts"]})
        su.append({"id": u["id"], "axis": u["axis"], "entity": u["entity"], "unit": u["unit"], "checks": checks})
    return su


def add_tokens(n: int) -> None:
    c = json.loads(CAP_FILE.read_text(encoding="utf-8"))
    c["used_tokens"] += int(n or 0)
    CAP_FILE.write_text(json.dumps(c), encoding="utf-8")


def run_one(run_id: str, video: Path, units: list[dict], go: bool):
    sb = build(run_id, video, units)
    print("sandbox", sb)
    if not go:
        return None
    cap = json.loads(CAP_FILE.read_text(encoding="utf-8"))
    if cap["used_tokens"] >= 0.8 * cap["cap_tokens"]:
        raise SystemExit("usage near the 80% line: stop and report")
    out = RES / run_id
    out.mkdir(parents=True, exist_ok=True)
    info = run_agent.run_agent(sb, model="sonnet", traj_path=out / "trajectory.jsonl", task=TASK)
    findings, viol = validate(sb, units)
    res = {"schema": "uvah.f1_eval_output/0.1", "run_id": run_id, "f1_skill_pack_sha256": pack_sha(), "judge": {"model": info.get("model"), "usage": {"input_tokens": info.get("input_tokens"), "output_tokens": info.get("output_tokens")}},
           "findings": findings, "violations": viol, "cost": {"tokens": info.get("tokens")}, "rc": info.get("rc")}
    (out / "f1_eval_output.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    add_tokens(info.get("tokens"))
    print(json.dumps({"usage": res["judge"]["usage"], "violations": sorted({v["code"] for v in viol}), "n_findings": len(findings)}))
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prep", "run"])
    ap.add_argument("run_id")
    ap.add_argument("video")
    ap.add_argument("units")
    ap.add_argument("--go", action="store_true")
    a = ap.parse_args(argv)
    d = json.loads(Path(a.units).read_text(encoding="utf-8"))
    run_one(a.run_id, Path(a.video), d["units"] if isinstance(d, dict) else d, a.cmd == "run" and a.go)
    return 0


if __name__ == "__main__":
    sys.exit(main())
