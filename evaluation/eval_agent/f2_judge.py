# UVAH-CANARY-EVAL-0633456B230C8AEB
"""F2 judge entry (DRAFT f2-v0.1, additive: core.py, schemas, TYPE_TO_CARD and the v1.3 skills are NOT modified).

    python -m eval_agent.f2_judge prep|run <run_id> <video.mp4> <propositions_f2.json> [--go]

Sandbox = frames + strips + manifest + the F2 units + skills_f2/ only. The judge writes output/f2_result.json. The harness validates it, fills missing check verdicts as unclear,
downgrades holds/not_holds without a valid frame id, derives the state-order checks from the observation table, applies the fidelity gates and returns score-ready units (f1_score).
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
SB_ROOT = paths.EVAL_WS / "sandboxes" / "f2"
RES = paths.EVAL_WS / "f2" / "results"
CAP_FILE = paths.EVAL_WS / "pilot" / "scoring" / "TOKEN_CAP.json"
SKILLS = sorted(p.name for p in (ROOT / "skills_f2").iterdir() if p.is_dir())
TASK = ("You are the F2 (location / props / state) evaluation agent. Read skills/uvah-f2-agent/SKILL.md first and follow it exactly. Every unit in propositions.json names its card skill "
        "in `mode`; read that card under skills/ before judging the unit. Judge every unit for the film in this sandbox (every check of every part separately; for state / condition units with "
        "[part_basis=stages] write the observation table only) and write the single file output/f2_result.json. Use only files inside this working directory.")
V = {"holds", "not_holds", "unclear"}
REASONS = {"absent", "too_small", "close_up_no_fixed_features", "occluded", "blurred", "dimension_not_visible", "object_not_visible", "state_unreadable", "story_event_not_visible", "not_applicable",
           "no_evidence", "missing_check", "unspecified"}


def pack_sha() -> str:
    return hashlib.sha256(b"".join((ROOT / "skills_f2" / n / "SKILL.md").read_bytes() for n in SKILLS)).hexdigest()


def build(run_id: str, video: Path, units: list[dict]) -> Path:
    sb = SB_ROOT / run_id
    props = []
    for u in units:
        st = ("[stages=" + " | ".join(f"{i}:{s}" for i, s in enumerate(u["stages"])) + f"][mode={u.get('mode')}]") if u.get("stages") else ""
        props.append({"id": u["id"], "type": "f2", "mode": u["card"], "text": f"[entity={u['entity']}][kind={u['kind']}][unit={u['unit']}][part_basis={u['part_basis']}][checks={','.join(u['checks'])}]{st} {u['text']}"})
    build_from_video(sb, video, run_id, props, "nat", None, 6)
    for p in (sb / "skills").iterdir():
        shutil.rmtree(p)
    for n in SKILLS:
        shutil.copytree(ROOT / "skills_f2" / n, sb / "skills" / n)
    return sb


def partkey(p: dict) -> str:
    if p.get("shots"):
        return "shot " + ",".join(str(s) for s in p["shots"])
    return str(p.get("label") or "film")


def validate(sb: Path, units: list[dict]):
    man = json.loads((sb / "frames" / "manifest.json").read_text(encoding="utf-8"))
    ids = {f["id"] for f in man["frames"]}
    viol, out = [], []
    rp = sb / "output" / "f2_result.json"
    if not rp.exists():
        return [], [{"code": "NO_RESULT_FILE", "detail": "agent did not write output/f2_result.json"}]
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
            if u["part_basis"] == "stages":
                lab = p.get("state_label")
                if isinstance(lab, str) and lab.strip().lstrip("-").isdigit():
                    lab = int(lab.strip())                       # harness tolerance: the judge wrote the stage index as a string
                    viol.append({"code": "FIELD_REPAIRED_HARNESS", "detail": f"{u['id']} {partkey(p)}: state_label string -> int"})
                lab = lab if isinstance(lab, int) and not isinstance(lab, bool) and 0 <= lab < len(u["stages"]) else None
                pv = p.get("verdict")
                if lab is not None and p.get("state") != "weak" and p.get("state") != "absent":
                    v = pv if pv in ("holds", "not_holds", "unclear") else "holds"   # a labelled, usable observation is a readable one; the card gave no verdict field for stage parts
                    if pv is None:
                        viol.append({"code": "FIELD_REPAIRED_HARNESS", "detail": f"{u['id']} {partkey(p)}: stage part without verdict, treated as readable observation"})
                else:
                    v = pv if pv in V else "unclear"
                    if lab is None and p.get("state") == "usable" and pv == "not_holds":
                        v = "not_holds"                          # visible but fits no stage
                if v in ("holds", "not_holds") and not ev:
                    viol.append({"code": "EVIDENCE_INSUFFICIENT", "detail": f"{u['id']} {partkey(p)}: downgraded to unclear"})
                    v = "unclear"
                parts.append({"key": partkey(p), "shots": p.get("shots") or [], "verdict": v, "state_label": lab, "evidence": ev, "observed": p.get("observed", ""), "checks": []})
                continue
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
                    r = "dimension_not_visible" if r is None else "unspecified"
                checks.append({"dimension": d, "verdict": v, "reason": r if v == "unclear" else None, "observed": c.get("observed", "")})
            parts.append({"key": partkey(p), "shots": p.get("shots") or [], "state": p.get("state"), "evidence": ev, "observed": p.get("observed", ""), "checks": checks})
        out.append({"proposition_id": u["id"], "parts": parts, "judge_verdict": f.get("verdict"), "note": f.get("note", "")})
    return out, viol


def _stage_checks(u: dict, parts: list[dict]):
    n = len(u["stages"])
    first = lambda p: (min(p["shots"]) if p["shots"] else 10 ** 6)
    ps = sorted(parts, key=first)
    obs = [p for p in ps if p["verdict"] == "holds" and p["state_label"] is not None and 0 <= p["state_label"] < n]
    bad = [p for p in ps if p["verdict"] == "not_holds"]
    unreadable = "state_unreadable"
    start = [{"shot": "first_observation", "verdict": ("holds" if obs[0]["state_label"] == 0 else "not_holds"), "gate": True, "evidence": obs[0]["evidence"]}] if obs else [{"shot": "first_observation", "verdict": "unclear", "gate": True, "reason": unreadable}]
    end = [{"shot": "last_observation", "verdict": ("holds" if obs[-1]["state_label"] == n - 1 else "not_holds"), "gate": True, "evidence": obs[-1]["evidence"]}] if obs else [{"shot": "last_observation", "verdict": "unclear", "gate": True, "reason": unreadable}]
    order = []
    for a, b in zip(obs, obs[1:]):
        order.append({"shot": f"{a['key']}>{b['key']}", "verdict": "holds" if b["state_label"] >= a["state_label"] else "not_holds", "gate": True, "evidence": b["evidence"] + a["evidence"]})
    for p in bad:
        order.append({"shot": f"{p['key']} (fits no stage)", "verdict": "not_holds", "gate": True, "evidence": p["evidence"]})
    if not order:
        order = [{"shot": "no_pair", "verdict": "unclear", "gate": True, "reason": unreadable}]
    return [{"dim": "start_state_shown", "parts": start, "min_parts": 1}, {"dim": "end_state_shown", "parts": end, "min_parts": 1}, {"dim": "order_forward", "parts": order, "min_parts": 1}]


def score_units(findings: list[dict], units: list[dict]) -> list[dict]:
    """f1_score input. Fidelity gates: a shot where place_match (for that place) / prop_look (for that prop) has a not_holds check is excluded from the consistency units of that entity."""
    fm = {f["proposition_id"]: f for f in findings}
    gate_bad = set()
    for u in units:
        if u["unit"] in ("place_match", "prop_look"):
            for p in fm.get(u["id"], {}).get("parts", []):
                if any(c["verdict"] == "not_holds" for c in p["checks"]):
                    gate_bad.add((u["entity"], p["key"]))
    su = []
    for u in units:
        parts_all = fm.get(u["id"], {}).get("parts", [])
        if u["part_basis"] == "stages":
            checks = _stage_checks(u, parts_all)
        else:
            gated = u["unit"] in ("place_anchor_consistency", "prop_place", "prop_count")
            checks = []
            for d in u["checks"]:
                parts = []
                for p in parts_all:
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
    res = {"schema": "uvah.f2_eval_output/0.1", "run_id": run_id, "f2_skill_pack_sha256": pack_sha(), "judge": {"model": info.get("model"), "usage": {"input_tokens": info.get("input_tokens"), "output_tokens": info.get("output_tokens")}},
           "findings": findings, "violations": viol, "cost": {"tokens": info.get("tokens")}, "rc": info.get("rc")}
    (out / "f2_eval_output.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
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


def reassemble(run_id: str, units: list[dict]):
    """No model call: re-validate an already finished run from its saved sandbox output (harness fix). The previous result file is kept as f2_eval_output.orig.json."""
    sb = SB_ROOT / run_id
    out = RES / run_id
    op = out / "f2_eval_output.json"
    old = json.loads(op.read_text(encoding="utf-8"))
    if not (out / "f2_eval_output.orig.json").exists():
        (out / "f2_eval_output.orig.json").write_text(op.read_text(encoding="utf-8"), encoding="utf-8")
    findings, viol = validate(sb, units)
    old["findings"], old["violations"], old["reassembled_by_harness"] = findings, viol, "state-stage parsing fixed after the first assembly; judge output unchanged, no new model call"
    op.write_text(json.dumps(old, indent=1, ensure_ascii=False), encoding="utf-8")
    return old
