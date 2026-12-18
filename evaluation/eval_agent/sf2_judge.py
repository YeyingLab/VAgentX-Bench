# UVAH-CANARY-EVAL-0633456B230C8AEB
"""SF v2 judge entry (DRAFT 0.1, additive; frozen card/spec: eval_ws/freeze/FREEZE_F4_SF_V2_20261111.json). Sandbox = 2 frames per shot (25% and 75% of the shot) + strips + manifest + skills_sf2 ONLY.
No brief text and no brief class reach the sandbox. The harness derives per-shot hold = (class == brief class), unclear/unknown excluded, Score_J = holds/judged (min_parts 1), coverage = judged/shots."""
from __future__ import annotations
from . import paths

import json
import shutil
from pathlib import Path

from . import run_agent
from .prepare_sandbox import build_from_frames, extract_frame, probe_duration, shot_boundaries

ROOT = Path(__file__).resolve().parents[1]
SB_ROOT = paths.EVAL_WS / "sandboxes" / "sf2"
RES = paths.EVAL_WS / "f4_sf_v2" / "results"
CAP_FILE = paths.EVAL_WS / "pilot" / "scoring" / "TOKEN_CAP.json"
CLASSES = [c["id"] for c in json.loads((Path(__file__).resolve().parents[1] / "data" / "sf_v2_style_classes_20261111.json").read_text(encoding="utf-8"))["closed_list"]]
TASK = ("You are the SF v2 (film style class) evaluation agent. Read skills/uvah-sf2-agent/SKILL.md first and follow it exactly; the card is skills/judge-style-class/SKILL.md. "
        "For every shot of the film in this sandbox choose the one most similar class of the closed list (or unclear if unreadable) and write the single file output/sf2_result.json. Use only files inside this working directory.")
FRAC = (0.25, 0.75)
add_tokens = None   # the driver patches in the locked counter


def build(run_id: str, video: Path, bounds=None, shot_ids=None) -> Path:
    sb = SB_ROOT / run_id
    tmp = SB_ROOT / f"_tmp_{run_id}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    dur = probe_duration(video)
    props = [{"id": "SF2-film", "type": "f4", "mode": "judge-style-class", "text": "[unit=style_class][part_basis=shots][classes=closed list in skills/uvah-sf2-agent/SKILL.md] Which class of the closed list is each shot most similar to?"}]
    if not dur:
        build_from_frames(sb, run_id, [], props, "nat", None, playable=False)
    else:
        if bounds:
            method = "given"
        else:
            bounds, method = shot_boundaries(video, dur, None)
        groups = []
        for s, (a, b) in enumerate(bounds, start=1):
            g = []
            for k, f in enumerate(FRAC):
                t = a + (b - a) * f
                dst = tmp / f"s{s:02d}_{k:02d}.jpg"
                if extract_frame(video, min(t, dur - 0.05), dst):
                    g.append((dst, t))
            groups.append(g)
        build_from_frames(sb, run_id, groups, props, "nat", None, method, bounds, True, dur, shot_ids)
    shutil.rmtree(tmp, ignore_errors=True)
    for p in (sb / "skills").iterdir():
        shutil.rmtree(p)
    for n in ("uvah-sf2-agent", "judge-style-class"):
        shutil.copytree(ROOT / "skills_sf2" / n, sb / "skills" / n)
    return sb


def validate(sb: Path, brief_class: str):
    man = json.loads((sb / "frames" / "manifest.json").read_text(encoding="utf-8"))
    ids = {f["id"]: f["shot"] for f in man["frames"]}
    shots = sorted({f["shot"] for f in man["frames"]})
    viol, parts = [], []
    rp = sb / "output" / "sf2_result.json"
    if not rp.exists():
        return [], [{"code": "NO_RESULT_FILE", "detail": "agent did not write output/sf2_result.json"}], shots
    try:
        res = json.loads(rp.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [], [{"code": "SCHEMA_INVALID", "detail": str(e)}], shots
    fnd = [f for f in res.get("findings", []) if isinstance(f, dict)]
    if not fnd:
        return [], [{"code": "SCHEMA_INVALID", "detail": "no finding"}], shots
    seen = set()
    for p in fnd[0].get("parts", []) or []:
        sh = [int(s) for s in (p.get("shots") or []) if str(s).lstrip("-").isdigit()]
        if len(sh) != 1 or sh[0] not in shots or sh[0] in seen:
            viol.append({"code": "BAD_OR_DUPLICATE_SHOT", "detail": str(p.get("label"))})
            continue
        s = sh[0]
        seen.add(s)
        c, r = p.get("class"), p.get("reason")
        ev = [e for e in (p.get("evidence") or []) if ids.get(e) == s]
        if c in CLASSES and not ev:
            viol.append({"code": "EVIDENCE_INSUFFICIENT", "detail": f"shot {s}: downgraded to unclear"})
            c, r = "unclear", "no_evidence"
        elif c not in CLASSES and c != "unclear":
            viol.append({"code": "UNKNOWN_CLASS", "detail": f"shot {s}: {c!r} -> unclear"})
            c, r = "unclear", "unknown_class"
        parts.append({"shot": s, "class": c, "reason": r if c == "unclear" else None, "evidence": ev, "observed": p.get("observed", ""), "judged": c in CLASSES, "hold": c == brief_class})
    for s in shots:
        if s not in seen:
            viol.append({"code": "SHOT_MISSING", "detail": f"shot {s}"})
    return parts, viol, shots


def derive(parts, shots):
    j = [p for p in parts if p["judged"]]
    h = sum(p["hold"] for p in j)
    return {"shots": len(shots), "judged": len(j), "holds": h, "unclear": len(shots) - len(j), "Score_J": round(h / len(j), 4) if j else None, "Score_A": round(h / len(j), 4) if j else 0.0,
            "coverage": round(len(j) / len(shots), 4) if shots else None, "scorable": bool(j), "classes": {c: sum(p["class"] == c for p in parts) for c in CLASSES + ["unclear"]}}


def run_one(run_id: str, video: Path, brief_class: str, bounds=None, shot_ids=None):
    sb = build(run_id, video, bounds, shot_ids)
    out = RES / run_id
    out.mkdir(parents=True, exist_ok=True)
    info = run_agent.run_agent(sb, model="sonnet", traj_path=out / "trajectory.jsonl", task=TASK)
    parts, viol, shots = validate(sb, brief_class)
    res = {"schema": "uvah.sf2_eval_output/0.1", "run_id": run_id, "brief_class": brief_class, "judge": {"model": info.get("model"), "usage": {"input_tokens": info.get("input_tokens"), "output_tokens": info.get("output_tokens")}},
           "parts": parts, "derived": derive(parts, shots), "violations": viol, "cost": {"tokens": info.get("tokens")}, "rc": info.get("rc")}
    (out / "sf2_eval_output.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    if add_tokens:
        add_tokens(info.get("tokens"))
    return res
