# UVAH-CANARY-EVAL-0633456B230C8AEB
"""F3 judge entry (DRAFT f3-v0.1, additive: core.py, schemas, TYPE_TO_CARD, the v1.3 skills and skills_narr are NOT modified).

    python -m eval_agent.f3_judge prep|run <run_id> <video.mp4> <propositions_f3.json> [--go]

Sandbox = frames + strips + manifest + the F3 JUDGE units (event_table, cau_link, referent_cut, contradiction_sweep) + skills_f3/ only. The judge writes output/f3_result.json.
The harness validates it and derives the scored units: event_order, no_extra_event, no_extra_cast, event_covered_k (axis F4.2ref, reported apart), cau_link checks (premise_shown,
result_shown, premise_before_result with absence certified by the event table), and the generic cut / pair checks.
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
SB_ROOT = paths.EVAL_WS / "sandboxes" / "f3"
RES = paths.EVAL_WS / "f3" / "results"
CAP_FILE = paths.EVAL_WS / "pilot" / "scoring" / "TOKEN_CAP.json"
SKILLS = sorted(p.name for p in (ROOT / "skills_f3").iterdir() if p.is_dir())
TASK = ("You are the F3 (cross-shot narrative) evaluation agent. Read skills/uvah-f3-agent/SKILL.md first and follow it exactly. Every unit in propositions.json names its card skill in `mode`; "
        "read that card under skills/ before judging the unit. Judge every unit for the film in this sandbox (the event table for EVERY shot; the causal-link tables; the cut and pair checks) and "
        "write the single file output/f3_result.json. Use only files inside this working directory.")
V = {"holds", "not_holds", "unclear"}
REASONS = {"absent", "too_small", "occluded", "blurred", "dimension_not_visible", "object_not_visible", "state_unreadable", "story_event_not_visible", "not_applicable", "no_evidence", "missing_check", "unspecified"}
JUDGE_UNITS = ("event_table", "cau_link", "referent_cut", "contradiction_sweep", "style_match")
PHASES = {"begins", "in_progress", "completed"}


def pack_sha() -> str:
    return hashlib.sha256(b"".join((ROOT / "skills_f3" / n / "SKILL.md").read_bytes() for n in SKILLS)).hexdigest()


def judge_units(units):
    return [u for u in units if u["unit"] in JUDGE_UNITS]


def build(run_id: str, video: Path, units: list[dict]) -> Path:
    sb = SB_ROOT / run_id
    props = []
    for u in judge_units(units):
        extra = ""
        if u["unit"] == "event_table":
            extra = "[events=" + " | ".join(f"{i}:{e}" for i, e in enumerate(u["events"])) + f"][cast={u['cast']}]" + ("[cues=" + " | ".join(f"{i}:{c}" for i, c in enumerate(u["cues"])) + "]" if u.get("cues") else "")
        elif u["unit"] == "cau_link":
            extra = "[stages=" + " | ".join(f"{i}:{s}" for i, s in enumerate(u["stages"])) + "]"
        elif u["unit"] == "referent_cut":
            extra = "[referents=" + " | ".join(u["referents"]) + "]"
        elif u["unit"] == "contradiction_sweep":
            extra = "[facts=" + " | ".join(u["facts"]) + "]"
        props.append({"id": u["id"], "type": "f3", "mode": u["card"], "text": f"[unit={u['unit']}][part_basis={u['part_basis']}][checks={','.join(u['checks'])}]{extra} {u['text']}"})
    build_from_video(sb, video, run_id, props, "nat", None, 6)
    for p in (sb / "skills").iterdir():
        shutil.rmtree(p)
    for n in SKILLS:
        shutil.copytree(ROOT / "skills_f3" / n, sb / "skills" / n)
    return sb


def partkey(p: dict) -> str:
    if p.get("shots"):
        return "shot " + ",".join(str(s) for s in p["shots"])
    return str(p.get("label") or "film")


def _int(x, hi):
    if isinstance(x, str) and x.strip().lstrip("-").isdigit():
        x = int(x.strip())
    return x if isinstance(x, int) and not isinstance(x, bool) and 0 <= x < hi else None


def validate(sb: Path, units: list[dict]):
    man = json.loads((sb / "frames" / "manifest.json").read_text(encoding="utf-8"))
    ids = {f["id"] for f in man["frames"]}
    viol, out = [], []
    rp = sb / "output" / "f3_result.json"
    if not rp.exists():
        return [], [{"code": "NO_RESULT_FILE", "detail": "agent did not write output/f3_result.json"}]
    try:
        res = json.loads(rp.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [], [{"code": "SCHEMA_INVALID", "detail": str(e)}]
    got = {f.get("proposition_id"): f for f in res.get("findings", []) if isinstance(f, dict)}
    for u in judge_units(units):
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
            base = {"key": partkey(p), "shots": p.get("shots") or [], "evidence": ev, "observed": p.get("observed", "")}
            if u["unit"] == "event_table":
                lab = p.get("event_label")
                if isinstance(lab, str) and lab.strip().lower() == "other":
                    lab = "other"
                else:
                    li = _int(lab, len(u["events"]))
                    if li is None and lab not in (None, "null"):
                        viol.append({"code": "BAD_EVENT_LABEL", "detail": f"{u['id']} {partkey(p)}: {lab!r} -> null"})
                    lab = li
                if lab is not None and not ev:
                    viol.append({"code": "EVIDENCE_INSUFFICIENT", "detail": f"{u['id']} {partkey(p)}: label downgraded to null"})
                    lab = None
                xf = p.get("extra_figure")
                xf = xf if isinstance(xf, bool) else None
                if xf is not None and not ev:
                    xf = None
                ph = p.get("phase")
                ph = ph if (isinstance(ph, str) and ph in PHASES and isinstance(lab, int)) else None
                parts.append({**base, "event_label": lab, "extra_figure": xf, "phase": ph})
            elif u["unit"] == "cau_link":
                lab = _int(p.get("state_label"), 2)
                pv = p.get("verdict") if p.get("verdict") in V else None
                v = pv if pv else ("holds" if lab is not None else "unclear")
                if lab is not None and pv is None:
                    viol.append({"code": "FIELD_REPAIRED_HARNESS", "detail": f"{u['id']} {partkey(p)}: stage part without verdict, treated as readable observation"})
                if v in ("holds", "not_holds") and not ev:
                    viol.append({"code": "EVIDENCE_INSUFFICIENT", "detail": f"{u['id']} {partkey(p)}: downgraded to unclear"})
                    v = "unclear"
                parts.append({**base, "state_label": lab, "verdict": v})
            else:
                chk = p.get("checks") or []
                if isinstance(chk, dict):   # tolerated form {dimension: verdict | {verdict, reason, observed}}
                    viol.append({"code": "CHECKS_DICT_FORM_NORMALISED", "detail": f"{u['id']} {partkey(p)}"})
                    chk = [{"dimension": d, **(c if isinstance(c, dict) else {"verdict": c})} for d, c in chk.items()]
                have = {c.get("dimension"): c for c in chk if isinstance(c, dict)}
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
                parts.append({**base, "checks": checks})
        out.append({"proposition_id": u["id"], "parts": parts, "judge_verdict": f.get("verdict"), "note": f.get("note", "")})
    return out, viol


def _order(parts):
    return sorted(parts, key=lambda p: (min(p["shots"]) if p["shots"] else 10 ** 6))


def score_units(findings: list[dict], units: list[dict]) -> list[dict]:
    """f1_score input for all scored units (judge units and derived units)."""
    fm = {f["proposition_id"]: f for f in findings}
    tbl = next((u for u in units if u["unit"] == "event_table"), None)
    tparts = _order(fm.get(tbl["id"], {}).get("parts", [])) if tbl else []
    certified = bool(tparts) and all(p["event_label"] is not None for p in tparts)
    lab_parts = [p for p in tparts if isinstance(p["event_label"], int)]
    su = []
    for u in units:
        un = u["unit"]
        if un == "event_table":
            continue
        if un == "event_covered":
            k = u["index"]
            hit = [p for p in lab_parts if p["event_label"] == k]
            if hit:
                v, ev = "holds", hit[0]["evidence"]
            elif certified:
                v, ev = "not_holds", []
            else:
                v, ev = "unclear", []
            checks = [{"dim": "shown", "parts": [{"shot": "film", "verdict": v, "gate": True, "reason": None if v != "unclear" else "story_event_not_visible", "evidence": ev}], "min_parts": 1}]
        elif un == "event_order":
            pairs = []
            for a, b in zip(lab_parts, lab_parts[1:]):
                pairs.append({"shot": f"{a['key']}>{b['key']}", "verdict": "holds" if b["event_label"] >= a["event_label"] else "not_holds", "gate": True, "reason": None, "evidence": a["evidence"] + b["evidence"]})
            checks = [{"dim": "order_forward", "parts": pairs or [{"shot": "no_pair", "verdict": "unclear", "gate": True, "reason": "story_event_not_visible"}], "min_parts": u["min_parts"]}]
        elif un == "no_extra_event":
            ps = [{"shot": p["key"], "verdict": ("unclear" if p["event_label"] is None else ("not_holds" if p["event_label"] == "other" else "holds")), "gate": True,
                   "reason": "story_event_not_visible" if p["event_label"] is None else None, "evidence": p["evidence"]} for p in tparts]
            checks = [{"dim": "action_in_brief", "parts": ps, "min_parts": u["min_parts"]}]
        elif un == "no_extra_cast":
            ps = [{"shot": p["key"], "verdict": ("unclear" if p["extra_figure"] is None else ("not_holds" if p["extra_figure"] else "holds")), "gate": True,
                   "reason": "dimension_not_visible" if p["extra_figure"] is None else None, "evidence": p["evidence"]} for p in tparts]
            checks = [{"dim": "only_listed_figures", "parts": ps, "min_parts": u["min_parts"]}]
        elif un == "cau_link":
            parts = _order(fm.get(u["id"], {}).get("parts", []))
            p0 = [p for p in parts if p["state_label"] == 0 and p["verdict"] == "holds"]
            p1 = [p for p in parts if p["state_label"] == 1 and p["verdict"] == "holds"]
            opp = [p for p in parts if p["verdict"] == "not_holds"]

            def shown(lst, opp_parts=()):
                if lst:
                    return "holds", lst[0]["evidence"]
                if opp_parts:
                    return "not_holds", opp_parts[0]["evidence"]
                return ("not_holds", []) if certified else ("unclear", [])
            v0, e0 = shown(p0)
            v1, e1 = shown(p1, opp)
            if p0 and p1:
                i0, i1 = parts.index(p0[0]), parts.index(p1[0])
                vo, eo = ("holds" if i0 < i1 else "not_holds"), e0 + e1
            elif p1 and not p0 and certified:
                vo, eo = "not_holds", e1
            else:
                vo, eo = "unclear", []
            g = lambda v: {"gate": True, "reason": None if v != "unclear" else "story_event_not_visible"}
            checks = [{"dim": "premise_shown", "parts": [{"shot": "film", "verdict": v0, "evidence": e0, **g(v0)}], "min_parts": 1},
                      {"dim": "result_shown", "parts": [{"shot": "film", "verdict": v1, "evidence": e1, **g(v1)}], "min_parts": 1},
                      {"dim": "premise_before_result", "parts": [{"shot": "film", "verdict": vo, "evidence": eo, **g(vo)}], "min_parts": 1}]
        else:   # referent_cut, contradiction_sweep: generic per-part checks
            checks = []
            for d in u["checks"]:
                ps = []
                for p in fm.get(u["id"], {}).get("parts", []):
                    c = next((c for c in p["checks"] if c["dimension"] == d), None)
                    if c is not None:
                        ps.append({"shot": p["key"], "verdict": c["verdict"], "gate": True, "reason": c.get("reason"), "evidence": p["evidence"]})
                checks.append({"dim": d, "parts": ps, "min_parts": u["min_parts"]})
        su.append({"id": u["id"], "axis": u["axis"], "entity": u["entity"], "unit": un, "checks": checks})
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
    res = {"schema": "uvah.f3_eval_output/0.1", "run_id": run_id, "f3_skill_pack_sha256": pack_sha(), "judge": {"model": info.get("model"), "usage": {"input_tokens": info.get("input_tokens"), "output_tokens": info.get("output_tokens")}},
           "findings": findings, "violations": viol, "cost": {"tokens": info.get("tokens")}, "rc": info.get("rc")}
    (out / "f3_eval_output.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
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
