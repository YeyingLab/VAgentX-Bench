# UVAH-CANARY-EVAL-0633456B230C8AEB
"""Deterministic core of the evaluation harness: verdict derivation, semantic validation,
aggregation to per-family scores. No model calls here. Unclear is never turned into a pass."""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "schemas"

VERDICTS = ("holds", "not_holds", "unclear")
TYPE_TO_CARD = {"id": "M3.id_prop", "loc": "M5.loc_lar", "state": "M7.state_prop", "event": "M8.event_prop"}
CARD_FAMILY = {"M3.id_prop": "F1", "M5.loc_lar": "F2", "M7.state_prop": "F3", "M8.event_prop": "F4"}


def sha256_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((SCHEMAS / name).read_text(encoding="utf-8")))


def schema_errors(doc: Any, schema_file: str) -> list[str]:
    v = _validator(schema_file)
    return [f"{'/'.join(str(x) for x in e.absolute_path) or '<root>'}: {e.message}" for e in sorted(v.iter_errors(doc), key=str)]


# --------------------------------------------------------------------------- derivation

def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    """Wilson score interval for a proportion k/n (None when n = 0)."""
    if n <= 0:
        return None
    ph = k / n
    d = 1 + z * z / n
    c = (ph + z * z / (2 * n)) / d
    h = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / d
    return [max(0.0, c - h), min(1.0, c + h)]


def derive_verdict(mode: str, part_verdicts: list[str]) -> str:
    """Proposition verdict from part verdicts (same rules as the card skills).

    hold  : not_holds if any part not_holds; holds if holds-parts >= max(2, ceil(n/2)) (all parts when n < 2); else unclear.
    others: strict. not_holds if any part not_holds; holds only if every part holds; else unclear.
    """
    n = len(part_verdicts)
    if n == 0:
        return "unclear"
    if "not_holds" in part_verdicts:
        return "not_holds"
    h = part_verdicts.count("holds")
    if mode == "hold":
        need = n if n < 2 else max(2, math.ceil(0.5 * n))
        return "holds" if h >= need else "unclear"
    return "holds" if h == n else "unclear"


def derive_state_obs(parts: list[dict], n_stages: int) -> tuple[str, dict[str, float | None]]:
    """M7 v0.2 (modes change / irreversible): derive the verdict from a shot-by-shot observation table.

    Readable observations = parts with verdict holds and a state_label. They are ordered by shot (stable within a shot).
    not_holds : a lower stage is observed after a higher stage (reversion / wrong order), or any part is not_holds
                (object clearly visible in a state that fits no stage)
    holds     : every stage 0..n_stages-1 observed at least once, non-decreasing
    unclear   : otherwise
    """
    obs = sorted(((min(x["shots"]) if x["shots"] else 0, i, x["state_label"]) for i, x in enumerate(parts)
                  if x["verdict"] == "holds" and x.get("state_label") is not None), key=lambda t: (t[0], t[1]))
    labels = [o[2] for o in obs]
    seen = set(labels)
    reversion = any(labels[i] > labels[j] for i in range(len(labels)) for j in range(i + 1, len(labels)))
    anything_else = any(x["verdict"] == "not_holds" for x in parts)
    completion = len(seen) / n_stages if n_stages else 0.0
    ex: dict[str, float | None] = {"completion": completion, "completion_valid": completion if seen else None,
                                   "n_observations": float(len(labels))}
    if reversion or anything_else:
        return "not_holds", ex
    if n_stages and all(k in seen for k in range(n_stages)):
        return "holds", ex
    return "unclear", ex


def part_extras(card: str, mode: str, part_verdicts: list[str]) -> dict[str, float | None]:
    n = len(part_verdicts)
    h = part_verdicts.count("holds")
    valid = n - part_verdicts.count("unclear")
    out: dict[str, float | None] = {"part_pass_rate": h / n if n else 0.0}
    if card == "M7.state_prop":
        out["completion"] = h / n if n else 0.0
        out["completion_valid"] = h / valid if valid else None
    if card == "M8.event_prop":
        out["ecs"] = h / n if n else 0.0
        out["ecs_valid"] = h / valid if valid else None
    return out


# --------------------------------------------------------------------------- normalisation and hedge detection

REASONS = ["not_visible", "occluded_or_small", "ambiguous", "frames_insufficient", "conflicting_evidence", "shot_not_found"]
HEDGE = re.compile(r"not clearly|not certain|cannot be sure|can't be sure|can't tell|cannot tell|hard to tell|probably|possibly|presumably|"
                   r"likely|may be|might be|unclear|not sure|uncertain|cannot rule out|can't rule out", re.I)


def normalise_judge_result(result: dict) -> tuple[dict, list[dict]]:
    """Repair free-text slips so one bad field does not discard the whole file. Every repair is recorded.
    Repairs never change a verdict: unknown unclear_reason -> 'ambiguous'; over-long strings are clipped."""
    viol: list[dict] = []
    res = json.loads(json.dumps(result))
    for f in res.get("findings", []):
        pid = f.get("proposition_id", "?")
        if isinstance(f.get("note"), str) and len(f["note"]) > 300:
            f["note"] = f["note"][:300]
            viol.append({"code": "FIELD_REPAIRED", "detail": f"{pid}: note clipped"})
        if "unclear_reason" in f and f["unclear_reason"] not in REASONS:
            viol.append({"code": "FIELD_REPAIRED", "detail": f"{pid}: unclear_reason '{str(f['unclear_reason'])[:40]}' -> ambiguous"})
            f["unclear_reason"] = "ambiguous"
        for i, part in enumerate(f.get("parts", [])):
            if isinstance(part.get("observed"), str) and len(part["observed"]) > 240:
                part["observed"] = part["observed"][:240]
                viol.append({"code": "FIELD_REPAIRED", "detail": f"{pid} part {i}: observed clipped"})
            if isinstance(part.get("label"), str) and len(part["label"]) > 80:
                part["label"] = part["label"][:80]
            if "unclear_reason" in part and part["unclear_reason"] not in REASONS:
                viol.append({"code": "FIELD_REPAIRED", "detail": f"{pid} part {i}: unclear_reason '{str(part['unclear_reason'])[:40]}' -> ambiguous"})
                part["unclear_reason"] = "ambiguous"
    schema = json.loads((SCHEMAS / "judge_result.schema.json").read_text(encoding="utf-8"))
    fprops = set(schema["$defs"]["finding"]["properties"])
    pprops = set(schema["$defs"]["part"]["properties"])
    for f in res.get("findings", []):
        pid = f.get("proposition_id", "?")
        for k in [k for k in f if k not in fprops]:
            viol.append({"code": "FIELD_REPAIRED", "detail": f"{pid}: unknown field '{k}' dropped"})
            del f[k]
        for i, part in enumerate(f.get("parts", [])):
            for k in [k for k in part if k not in pprops]:
                viol.append({"code": "FIELD_REPAIRED", "detail": f"{pid} part {i}: unknown field '{k}' dropped"})
                del part[k]
    return res, viol


# --------------------------------------------------------------------------- video evidence (tool-assisted verdicts)

RANGE_TOL_S = 0.5


def frames_in_range(manifest: dict, a: float, b: float, tol: float = RANGE_TOL_S) -> list[str]:
    return [f["id"] for f in manifest.get("frames", []) if f.get("t_s") is not None and a - tol <= f["t_s"] <= b + tol]


def check_video_evidence(pid: str, part: dict, manifest: dict, ctx: dict | None) -> tuple[bool, str, dict]:
    """A verdict that relies on the video tool must (1) cite logged, successful tool calls for this proposition covering the stated
    range, and (2) cite at least one frame from that range that the agent itself read (its own file or its shot strip was opened).
    ctx = {"log": {call_id: row}, "read_frames": set | None}; read_frames None means 'cannot verify reads' (non-agent judge)."""
    frames_for: dict[int, list[str]] = {}
    if ctx is None:
        return False, "no_tool_log", frames_for
    log = ctx.get("log", {})
    cited = set(part.get("evidence", []))
    corroborated = True
    for k, ve in enumerate(part["video_evidence"]):
        row = log.get(ve.get("call_id"))
        a, b = ve.get("start_s"), ve.get("end_s")
        if not row or row.get("status") != "ok" or row.get("proposition_id") != pid:
            return False, "unknown_call", frames_for
        if a is None or b is None or a < row["start_s"] - 0.5 or b > row["end_s"] + 0.5 or b <= a:
            return False, "range_outside_call", frames_for
        in_range = frames_in_range(manifest, a, b)
        frames_for[k] = in_range
        mine = [f for f in cited if f in in_range]
        read = ctx.get("read_frames")
        if read is not None:
            mine = [f for f in mine if f in read]
        if not mine:
            corroborated = False
    return (True, "ok", frames_for) if corroborated else (False, "no_frame", frames_for)


# --------------------------------------------------------------------------- semantic validation

def load_manifest(sandbox: Path) -> dict:
    return json.loads((Path(sandbox) / "frames" / "manifest.json").read_text(encoding="utf-8"))


def validate_judge_result(result: dict, propositions: list[dict], manifest: dict,
                          video_ctx: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Return (violations, repaired_findings).

    Violations are recorded in the evaluation output. Rules:
      - one finding per proposition, correct card for its type; missing propositions are 'missing' units
      - every cited frame id exists in the manifest
      - the agent's verdict must equal the verdict derived from its parts; the DERIVED verdict is used
      - a verdict never rises above what its parts support (unclear is never promoted)
      - evidence minimums: event 'holds' parts need >= 2 distinct frames; identity 'holds' parts after the first need >= 2
    """
    viol: list[dict] = []
    fids = {f["id"] for f in manifest.get("frames", [])}
    props = {p["id"]: p for p in propositions}
    seen: set[str] = set()
    out: list[dict] = []
    for f in result.get("findings", []):
        pid = f["proposition_id"]
        if pid not in props:
            viol.append({"code": "UNKNOWN_PROPOSITION", "detail": pid})
            continue
        if pid in seen:
            viol.append({"code": "DUPLICATE_FINDING", "detail": pid})
            continue
        seen.add(pid)
        p = props[pid]
        want_card = TYPE_TO_CARD[p["type"]]
        if f["card"] != want_card:
            viol.append({"code": "WRONG_CARD", "detail": f"{pid}: got {f['card']}, expected {want_card}"})
        bad = [e for e in f["evidence"] if e not in fids]
        for part in f["parts"]:
            bad += [e for e in part["evidence"] if e not in fids]
        if bad:
            viol.append({"code": "UNKNOWN_FRAME_ID", "detail": f"{pid}: {sorted(set(bad))}"})
        parts = [dict(x) for x in f["parts"]]
        # Parts citing non-existent frames cannot support holds / not_holds.
        for i, part in enumerate(parts):
            pbad = [e for e in part["evidence"] if e not in fids]
            need = 1
            if f["card"] == "M8.event_prop" and part["verdict"] == "holds":
                need = 2
            if f["card"] == "M3.id_prop" and part["verdict"] == "holds" and i > 0:
                need = 2
            good = [e for e in part["evidence"] if e in fids]
            if part.get("video_evidence"):
                ok, why, frames_for_ranges = check_video_evidence(pid, part, manifest, video_ctx)
                part["video_evidence"] = [{**ve, "frame_ids": frames_for_ranges.get(k, [])} for k, ve in enumerate(part["video_evidence"])]
                if not ok and part["verdict"] in ("holds", "not_holds"):
                    viol.append({"code": "VIDEO_EVIDENCE_UNCORROBORATED" if why == "no_frame" else "VIDEO_EVIDENCE_INVALID",
                                 "detail": f"{pid} part {i} ({part['label']}): {part['verdict']} -> unclear ({why})"})
                    part["verdict"] = "unclear"
                    part["observed"] = (part["observed"] + " [downgraded: video evidence not corroborated by a frame read]")[:240]
                    continue
            if part["verdict"] in ("holds", "not_holds") and not part["shots"]:
                viol.append({"code": "EVIDENCE_INSUFFICIENT", "detail": f"{pid} part {i} ({part['label']}): {part['verdict']} with no shot -> unclear"})
                part["verdict"] = "unclear"
                continue
            if part["verdict"] in ("holds", "not_holds") and HEDGE.search(part["observed"]):
                viol.append({"code": "HEDGED_EVIDENCE", "detail": f"{pid} part {i} ({part['label']}): {part['verdict']} -> unclear"})
                part["verdict"] = "unclear"
                part["observed"] = (part["observed"] + " [downgraded: hedged]")[:240]
                continue
            if part["verdict"] in ("holds", "not_holds") and (pbad or len(set(good)) < need):
                viol.append({"code": "EVIDENCE_INSUFFICIENT",
                             "detail": f"{pid} part {i} ({part['label']}): {part['verdict']} -> unclear"})
                part["verdict"] = "unclear"
                part["observed"] = (part["observed"] + " [downgraded: evidence insufficient]")[:240]
        if f.get("video_evidence") and any(x["verdict"] in ("holds", "not_holds") for x in parts):
            union = sorted({e for x in parts for e in x["evidence"]} | set(f["evidence"]))
            ok, why, _ = check_video_evidence(pid, {"evidence": union, "video_evidence": f["video_evidence"]}, manifest, video_ctx)
            if not ok:
                viol.append({"code": "VIDEO_EVIDENCE_UNCORROBORATED" if why == "no_frame" else "VIDEO_EVIDENCE_INVALID",
                             "detail": f"{pid}: finding-level video evidence not corroborated ({why}); holds/not_holds parts -> unclear"})
                for x in parts:
                    if x["verdict"] in ("holds", "not_holds"):
                        x["verdict"] = "unclear"
                        x["observed"] = (x["observed"] + " [downgraded: video evidence not corroborated]")[:240]
        extras_override = None
        if f["card"] == "M7.state_prop" and p["mode"] in ("change", "irreversible", "roundtrip") and any(x.get("state_label") is not None for x in parts):
            ns = int(f.get("n_stages") or 0)
            for i, part in enumerate(parts):
                lab = part.get("state_label")
                if part["verdict"] == "holds" and (lab is None or ns < 2 or not (0 <= lab < ns)):
                    viol.append({"code": "STATE_LABEL_INVALID", "detail": f"{pid} part {i} ({part['label']}): label {lab} with n_stages {ns} -> unclear"})
                    part["verdict"] = "unclear"
            derived, extras_override = derive_state_obs(parts, ns)
        else:
            derived = derive_verdict(p["mode"], [x["verdict"] for x in parts])
        if derived != f["verdict"]:
            viol.append({"code": "VERDICT_RECOMPUTED", "detail": f"{pid}: agent {f['verdict']} -> derived {derived}"})
        g = dict(f)
        g["parts"] = parts
        if extras_override is not None:
            g["_extras"] = extras_override
        g["verdict"] = derived
        if derived == "unclear" and not g.get("unclear_reason"):
            g["unclear_reason"] = "ambiguous"
        out.append(g)
    for pid in props:
        if pid not in seen:
            viol.append({"code": "MISSING_FINDING", "detail": pid})
    return viol, out


# --------------------------------------------------------------------------- aggregation

def aggregate(findings: list[dict], propositions: list[dict], degenerate: bool = False) -> dict[str, dict]:
    """Per-family scores from derived findings. Unclear/missing never count as pass."""
    props = {p["id"]: p for p in propositions}
    fam: dict[str, dict] = {}
    by_card: dict[str, list[dict]] = {}
    done = {f["proposition_id"]: f for f in findings}
    for p in propositions:
        card = TYPE_TO_CARD[p["type"]]
        key = (card, p.get("family") or CARD_FAMILY[card])
        by_card.setdefault(key, []).append(done.get(p["id"]) or {"proposition_id": p["id"], "card": card, "verdict": "missing", "parts": []})
    for (card, family), items in by_card.items():
        counts = {"holds": 0, "not_holds": 0, "unclear": 0, "missing": 0}
        extras_acc: dict[str, list[float]] = {}
        for it in items:
            v = it["verdict"]
            if degenerate and v != "missing":
                v = "unclear"
            counts[v] += 1
            if it["parts"]:
                ex = it.get("_extras") if (it.get("_extras") is not None and not degenerate) else part_extras(
                    card, props[it["proposition_id"]]["mode"], [x["verdict"] if not degenerate else "unclear" for x in it["parts"]])
                for k, val in ex.items():
                    if val is not None:
                        extras_acc.setdefault(k, []).append(val)
        n_units = len(items)
        n_valid = counts["holds"] + counts["not_holds"]
        f = family
        fam[f] = {
            "score": counts["holds"] / n_valid if n_valid else None,
            "score_floor": counts["holds"] / n_units if n_units else 0.0,
            "score_ceiling": (counts["holds"] + counts["unclear"] + counts["missing"]) / n_units if n_units else 0.0,
            "unclear_rate_ci": wilson(counts["unclear"] + counts["missing"], n_units),
            "ci": None,
            "disagreement": None,
            "unclear_rate": (counts["unclear"] + counts["missing"]) / n_units if n_units else 0.0,
            "n_units": n_units,
            "n_valid": n_valid,
            "counts": counts,
            "components": [{
                "card": card,
                "score": counts["holds"] / n_valid if n_valid else None,
                "weight": 1.0,
                "n_valid": n_valid,
                "extras": {k: sum(v) / len(v) for k, v in extras_acc.items()},
            }],
        }
    return fam


def to_output_findings(findings: list[dict]) -> list[dict]:
    out = []
    for f in findings:
        shots = sorted({s for p in f["parts"] for s in p["shots"]} | set(f.get("shots", [])))
        deciding = next((p for p in f["parts"] if p["verdict"] == f["verdict"] and f["verdict"] != "holds" and p["shots"]), None)
        shot = (deciding["shots"][0] if deciding else (shots[0] if shots else None))
        out.append({
            "shot": shot, "shots": shots, "card": f["card"], "proposition_id": f["proposition_id"],
            "verdict": f["verdict"], "evidence": f["evidence"], "confidence": f.get("confidence"),
            "unclear_reason": f.get("unclear_reason"), "note": f.get("note", ""), "parts": f["parts"],
        })
    return out
