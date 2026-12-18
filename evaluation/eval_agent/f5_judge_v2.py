# UVAH-CANARY-EVAL-0633456B230C8AEB
"""F5.1/F5.2 judge entry (DRAFT 0.2 v2 trial, additive). Label-first: the sandbox holds frames, strips and one unit per shot that lists three frames to label; it never holds the planned scale or angle.
The harness maps the labels (ECU/CU/MCU -> close-up; MS/MLS -> medium; LS/ELS -> wide) and compares with the plan's perspective text (kept outside the sandbox).
"""
from __future__ import annotations
from . import paths

import hashlib
import json
import re
import shutil
from pathlib import Path

from . import run_agent
from .prepare_sandbox import build_from_video
from .f1_judge import add_tokens, CAP_FILE

ROOT = Path(__file__).resolve().parents[1]
SB_ROOT = paths.EVAL_WS / "sandboxes" / "f58v2_f5"
RES = paths.EVAL_WS / "f58v2_results" / "f5_scratch"
SKILLS = sorted(p.name for p in (ROOT / "skills_f5_v2").iterdir() if p.is_dir())
TASK = ("You are the F5 shot-scale and camera-angle labelling agent. Read skills/uvah-f5-agent/SKILL.md first and follow it exactly, then the card judge-shot-scale-angle. "
        "For every unit in propositions.json label the listed frames and write the single file output/f5_result.json. Use only files inside this working directory.")
SCALES = {"ECU", "CU", "MCU", "MS", "MLS", "LS", "ELS", "no_subject", "unreadable"}
ANGLES = {"eye", "low", "high", "unreadable"}
MAP = {"ECU": "close-up", "CU": "close-up", "MCU": "close-up", "MS": "medium", "MLS": "medium", "LS": "wide", "ELS": "wide"}
LABEL_FRAMES = (1, 3, 5)   # frame ids are 0-based: 22 %, 54 %, 94 % of the shot with 6 frames per shot


def pack_sha() -> str:
    return hashlib.sha256(b"".join((ROOT / "skills_f5_v2" / n / "SKILL.md").read_bytes() for n in SKILLS)).hexdigest()


def expected(perspective: str):
    """(scale class, angle) from the plan text; None when the text names none."""
    t = perspective.lower()
    sc = "close-up" if ("close" in t) else "wide" if ("wide" in t or "long" in t) else "medium" if "medium" in t else None
    an = "low" if "low" in t else "high" if "high" in t else "eye" if "eye" in t else None
    return sc, an


def make_units(shot_ids: list[int]) -> list[dict]:
    return [{"id": f"shot{k}.f5", "type": "f5", "mode": "F5.scale_angle", "k": k,
             "text": f"[unit=scale_angle][part_basis=frames] Label scale and angle of the frames {', '.join(f'F{k:02d}_{i:02d}' for i in LABEL_FRAMES)} (shot {k})."} for k in shot_ids]


def build(run_id: str, video: Path, shot_ids, bounds):
    sb = SB_ROOT / run_id
    units = make_units(shot_ids)
    props = [{"id": u["id"], "type": "f5", "mode": u["mode"], "text": u["text"]} for u in units]
    build_from_video(sb, video, run_id, props, "nat", None, 6, bounds=bounds, shot_ids=shot_ids)
    for p in (sb / "skills").iterdir():
        shutil.rmtree(p)
    for n in SKILLS:
        shutil.copytree(ROOT / "skills_f5_v2" / n, sb / "skills" / n)
    return sb, units


def validate(sb: Path, units: list[dict]):
    man = json.loads((sb / "frames" / "manifest.json").read_text(encoding="utf-8"))
    ids = {f["id"] for f in man["frames"]}
    rp = sb / "output" / "f5_result.json"
    if not rp.exists():
        return [], [{"code": "NO_RESULT_FILE", "detail": "agent did not write output/f5_result.json"}]
    try:
        res = json.loads(rp.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [], [{"code": "SCHEMA_INVALID", "detail": str(e)}]
    got = {f.get("proposition_id"): f for f in res.get("findings", []) if isinstance(f, dict)}
    viol, out = [], []
    for u in units:
        want = [f"F{u['k']:02d}_{i:02d}" for i in LABEL_FRAMES]
        f = got.get(u["id"])
        if f is None:
            viol.append({"code": "MISSING_FINDING", "detail": u["id"]}); out.append({"proposition_id": u["id"], "k": u["k"], "parts": []}); continue
        have = {p.get("frame"): p for p in f.get("parts", []) if isinstance(p, dict)}
        parts = []
        for fr in want:
            p = have.get(fr)
            if p is None or fr not in ids:
                viol.append({"code": "FRAME_NOT_LABELLED", "detail": f"{u['id']} {fr}"}); parts.append({"frame": fr, "scale": "unreadable", "angle": "unreadable", "observed": "", "filled": True}); continue
            sc, an = p.get("scale"), p.get("angle")
            if sc not in SCALES:
                viol.append({"code": "BAD_SCALE_LABEL", "detail": f"{u['id']} {fr}: {sc}"}); sc = "unreadable"
            if an not in ANGLES:
                viol.append({"code": "BAD_ANGLE_LABEL", "detail": f"{u['id']} {fr}: {an}"}); an = "unreadable"
            parts.append({"frame": fr, "scale": sc, "angle": an, "subject": p.get("subject", ""), "observed": p.get("observed", "")})
        out.append({"proposition_id": u["id"], "k": u["k"], "parts": parts})
    return out, viol


def compare(findings: list[dict], plan: list[dict], film_shots: set[int] | None) -> list[dict]:
    """Per planned shot: F5.1 scale and F5.2 angle checks against the plan text. Planned shots missing from the film: not_holds (programme); unmapped film: no parts."""
    byk = {f["k"]: f for f in findings}
    rows = []
    for s in plan:
        k = s["shot"]; sc_e, an_e = expected(s.get("perspective", ""))
        row = {"shot": k, "expected_scale": sc_e, "expected_angle": an_e, "scale": [], "angle": []}
        if film_shots is None:
            row["status"] = "no_shot_map"
        elif k not in film_shots:
            row["status"] = "planned_shot_missing_from_film"
        else:
            row["status"] = "judged"
            for p in byk.get(k, {}).get("parts", []):
                if sc_e is not None:
                    row["scale"].append({"frame": p["frame"], "label": p["scale"], "verdict": "unclear" if p["scale"] in ("no_subject", "unreadable") else ("holds" if MAP.get(p["scale"]) == sc_e else "not_holds"),
                                         "adjacent": MAP.get(p["scale"]) is not None and abs(["close-up", "medium", "wide"].index(MAP[p["scale"]]) - ["close-up", "medium", "wide"].index(sc_e)) == 1})
                if an_e is not None:
                    row["angle"].append({"frame": p["frame"], "label": p["angle"], "verdict": "unclear" if p["angle"] == "unreadable" else ("holds" if p["angle"] == an_e else "not_holds")})
        rows.append(row)
    return rows


def run_one(run_id: str, video: Path, plan: list[dict], go: bool, bounds, shot_ids):
    sb, units = build(run_id, video, shot_ids, bounds)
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
    rows = compare(findings, plan, set(shot_ids))
    res = {"schema": "uvah.f5_eval_output/0.1", "run_id": run_id, "f5_skill_pack_sha256": pack_sha(), "judge": {"model": info.get("model"), "usage": {"input_tokens": info.get("input_tokens"), "output_tokens": info.get("output_tokens")}},
           "findings": findings, "comparison": rows, "violations": viol, "cost": {"tokens": info.get("tokens")}, "rc": info.get("rc")}
    (out / "f5_eval_output.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    add_tokens(info.get("tokens"))
    print(json.dumps({"usage": res["judge"]["usage"], "violations": sorted({v["code"] for v in viol}), "n_findings": len(findings)}))
    return res
