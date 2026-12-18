# UVAH-CANARY-EVAL-0633456B230C8AEB
"""F7.3 physical-relation judge entry (DRAFT s1-v0.1, additive: f1/f2/f3 judges, schemas and skills are NOT modified).

Sandbox = frames (given shot bounds, shot numbers = plan shot numbers) + strips + the structured-only units + skills_f7_v2/ only. The judge writes output/f7_result.json.
Planned shots that do not exist in the film are booked by the harness as not_holds (programme part, no frame); films without a shot map (single clip) get no per-shot parts (unit missing, reason no_parts).
"""
from __future__ import annotations
from . import paths

import hashlib
import json
import shutil
import sys
from pathlib import Path

from . import run_agent
from .prepare_sandbox import build_from_video
from .f1_judge import V, REASONS, partkey, add_tokens, CAP_FILE

ROOT = Path(__file__).resolve().parents[1]
SB_ROOT = paths.EVAL_WS / "sandboxes" / "f58v2_f7"
RES = paths.EVAL_WS / "f58v2_results" / "f7_scratch"
SKILLS = sorted(p.name for p in (ROOT / "skills_f7_v2").iterdir() if p.is_dir())
TASK = ("You are the F7.3 physical-relation evaluation agent. Read skills/uvah-f7-agent/SKILL.md first and follow it exactly. Every unit in propositions.json names its card skill in `mode`; "
        "read that card under skills/ before judging the unit. Judge every unit for the film in this sandbox, every check of every part separately, and write the single file "
        "output/f7_result.json. Use only files inside this working directory.")


def pack_sha() -> str:
    return hashlib.sha256(b"".join((ROOT / "skills_f7_v2" / n / "SKILL.md").read_bytes() for n in SKILLS)).hexdigest()


def build(run_id: str, video: Path, units: list[dict], bounds=None, shot_ids=None) -> Path:
    sb = SB_ROOT / run_id
    props = [{"id": u["id"], "type": "f7", "mode": u["card"], "text": f"[entity={u['entity']}][kind={u['kind']}][unit={u['unit']}][part_basis={u['part_basis']}][checks={','.join(u['checks'])}] {u['text']}"
              + (" Items in order: " + " | ".join(f"{i + 1}:{t}" for i, t in enumerate(u["check_texts"])) if u.get("check_texts") else "")} for u in units]
    build_from_video(sb, video, run_id, props, "nat", None, 6, bounds=bounds, shot_ids=shot_ids)
    for p in (sb / "skills").iterdir():
        shutil.rmtree(p)
    for n in SKILLS:
        shutil.copytree(ROOT / "skills_f7_v2" / n, sb / "skills" / n)
    return sb


def validate(sb: Path, units: list[dict]):
    man = json.loads((sb / "frames" / "manifest.json").read_text(encoding="utf-8"))
    ids = {f["id"] for f in man["frames"]}
    viol, out = [], []
    rp = sb / "output" / "f7_result.json"
    if not rp.exists():
        return [], [{"code": "NO_RESULT_FILE", "detail": "agent did not write output/f7_result.json"}]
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
            parts.append({"key": partkey(p), "evidence": ev, "observed": p.get("observed", ""), "checks": checks})
        out.append({"proposition_id": u["id"], "parts": parts, "judge_verdict": f.get("verdict"), "note": f.get("note", "")})
    return out, viol


def score_units(findings: list[dict], units: list[dict], film_shots: set[int] | None) -> list[dict]:
    """f1_score input. film_shots = shot numbers present in the film (None: no shot map). Planned shots missing from a mapped film are booked as not_holds; unmapped films get no per-shot parts."""
    fm = {f["proposition_id"]: f for f in findings}
    su = []
    for u in units:
        planned = u.get("planned_shots") or ([int(k) for k in u.get("planned_counts", {})] if u.get("planned_counts") else None)
        checks = []
        for d in u["checks"]:
            parts = []
            if film_shots is None and planned is not None:
                checks.append({"dim": d, "parts": [], "min_parts": u["min_parts"]}); continue
            for p in fm.get(u["id"], {}).get("parts", []):
                c = next((c for c in p["checks"] if c["dimension"] == d), None)
                if c is not None:
                    parts.append({"shot": p["key"], "verdict": c["verdict"], "gate": True, "reason": c.get("reason"), "evidence": p["evidence"]})
            if planned is not None:
                have = {p["shot"] for p in parts}
                for k in planned:
                    if k not in film_shots and f"shot {k}" not in have:
                        parts.append({"shot": f"shot {k}", "verdict": "not_holds", "gate": True, "reason": None, "evidence": [], "programme": "planned_shot_missing_from_film"})
            checks.append({"dim": d, "parts": parts, "min_parts": u["min_parts"]})
        su.append({"id": u["id"], "axis": u["axis"], "entity": u["entity"], "unit": u["unit"], "checks": checks})
    return su


def run_one(run_id: str, video: Path, units: list[dict], go: bool, bounds=None, shot_ids=None):
    sb = build(run_id, video, units, bounds, shot_ids)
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
    res = {"schema": "uvah.f7_eval_output/0.1", "run_id": run_id, "f7_skill_pack_sha256": pack_sha(), "judge": {"model": info.get("model"), "usage": {"input_tokens": info.get("input_tokens"), "output_tokens": info.get("output_tokens")}},
           "findings": findings, "violations": viol, "cost": {"tokens": info.get("tokens")}, "rc": info.get("rc")}
    (out / "f7_eval_output.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    add_tokens(info.get("tokens"))
    print(json.dumps({"usage": res["judge"]["usage"], "violations": sorted({v["code"] for v in viol}), "n_findings": len(findings)}))
    return res
