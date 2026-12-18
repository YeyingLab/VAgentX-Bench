# UVAH-CANARY-EVAL-0633456B230C8AEB
"""Load the evaluation propositions for one story and brief kind (eval side only; read at run time, never copied into a repo).

Format v1.2 (`propositions_v1.2.json`): {schema_version, status, mode_definitions, rules, stories: {S1: [...]}}.
 - `text` is the format-neutral wording (used for both natural and structured briefs).
 - structured only: `structured_shots` hints, and for identity propositions an extra unit built from `anchor_text`
   (id `<id>#anchor`, reported separately in family F5; never mixed into F1).
Older flat files (v1.0, dict of lists) are still read; their `text` is used as is.
"""
from __future__ import annotations
from . import paths

import hashlib
import json
from pathlib import Path

EVAL_ONLY = paths.EVAL_WS / "eval_only"
DEFAULT_FILE = "propositions_v1.2.json"
STORY_MAP = {"st1": "S1", "st2": "S2", "st3": "S3", "st4": "S4"}
ANCHOR_FAMILY = "F5"
SUBFAMILY_FAMILY = {"loc_shot": "F2b"}   # per-shot place units: reported apart from the story-level F2 score


def load(story: str, kind: str, file: str = DEFAULT_FILE) -> tuple[list[dict], dict]:
    path = EVAL_ONLY / file
    raw = json.loads(path.read_text(encoding="utf-8"))
    stories = raw["stories"] if "stories" in raw else raw
    version = raw.get("schema_version", "1.0") if "stories" in raw else "1.0"
    items = stories[STORY_MAP.get(story, story)]
    out: list[dict] = []
    notes: dict[str, dict] = {}
    for p in items:
        sub = p.get("subfamily")
        if sub == "loc_shot" and kind != "str":
            continue                       # per-shot place units are valid for structured briefs only
        q = {"id": p["id"], "type": p["type"], "mode": p["mode"], "text": p["text"],
             "shots": p.get("structured_shots") if kind == "str" else None}
        if sub == "loc_shot":
            q["family"] = SUBFAMILY_FAMILY[sub]
        out.append(q)
        notes[p["id"]] = {k: v for k, v in (("added_in", p.get("added_in") or "1.2"), ("subfamily", sub), ("overlaps", p.get("overlaps"))) if v}
        if kind == "str" and p.get("anchor_text"):
            out.append({"id": p["id"] + "#anchor", "type": "id", "mode": "hold", "text": p["anchor_text"],
                        "shots": p.get("structured_shots"), "family": ANCHOR_FAMILY})
            notes[p["id"] + "#anchor"] = dict(notes[p["id"]])
    meta = {"propositions_version": version, "propositions_file_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "unit_notes": notes}
    return out, meta


# ---- v2 (`units`) reader, added for the proposition-validity pilot; the v1 `load` above is unchanged ----
V2_TYPES = ("id", "loc", "state", "event")      # judged types; `aud` units are routed to N/A (no_audio_path) when the film has no soundtrack


def load_v2(path, has_audio: bool, shuffle_seed: int | None = None) -> tuple[list[dict], list[dict], dict]:
    """Read a v2 propositions file ({units: [...]}) -> (judged propositions in the v1 sandbox shape, N/A rows, meta).
    Units with type `aud` on a silent film are returned as N/A (reason no_audio_path) and are not given to the judge; with sound they would
    need the audio path (not built here) and are refused. `structured_shots` is passed as `shots` only when non-empty. shuffle_seed reorders the judged units."""
    import random
    p = Path(path)
    raw = json.loads(p.read_text(encoding="utf-8"))
    if "units" not in raw:
        raise ValueError(f"{p} is not a v2 propositions file (no `units`)")
    out, na = [], []
    for u in raw["units"]:
        if u["type"] in V2_TYPES:
            out.append({"id": u["id"], "type": u["type"], "mode": u["mode"], "text": u["text"], "shots": u.get("structured_shots") or None})
        elif u["type"] == "aud":
            if has_audio:
                raise NotImplementedError("aud units on a film with sound need the audio path; not part of this adapter")
            na.append({"id": u["id"], "verdict": "na", "na_reason": "no_audio_path"})
        else:
            raise ValueError(f"unknown unit type {u['type']}")
    if shuffle_seed is not None:
        random.Random(shuffle_seed).shuffle(out)
    meta = {"propositions_version": raw.get("schema_version"), "propositions_file_sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "task_id": raw.get("task_id"),
            "n_units": len(raw["units"]), "n_judged": len(out), "n_na": len(na), "shuffle_seed": shuffle_seed}
    return out, na, meta


# ---- v3 reader for the N2/S2 exploratory batch: judge covers V2_TYPES only; everything else is routed to N/A with a reason ----
def load_v3(path, brief_kind: str = "nat", shuffle_seed: int | None = None) -> tuple[list[dict], list[dict], dict]:
    """Like load_v2, but for films that may have sound. Types the frozen judge has no skill for (aud, gate, cam) become N/A `type_not_covered_by_judge`;
    units whose `scope` is structured_only are N/A `scope_structured_only` when brief_kind is `nat`. Nothing is silently dropped."""
    import random
    p = Path(path)
    raw = json.loads(p.read_text(encoding="utf-8"))
    out, na = [], []
    for u in raw["units"]:
        if u["type"] not in V2_TYPES:
            na.append({"id": u["id"], "type": u["type"], "verdict": "na", "na_reason": "type_not_covered_by_judge"})
        elif brief_kind == "nat" and u.get("scope") == "structured_only":
            na.append({"id": u["id"], "type": u["type"], "verdict": "na", "na_reason": "scope_structured_only"})
        else:
            out.append({"id": u["id"], "type": u["type"], "mode": u["mode"], "text": u["text"], "shots": u.get("structured_shots") or None})
    if shuffle_seed is not None:
        random.Random(shuffle_seed).shuffle(out)
    meta = {"propositions_version": raw.get("schema_version"), "propositions_file_sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "task_id": raw.get("task_id"),
            "proposition_status": raw.get("status"), "n_units": len(raw["units"]), "n_judged": len(out), "n_na": len(na), "shuffle_seed": shuffle_seed}
    return out, na, meta
