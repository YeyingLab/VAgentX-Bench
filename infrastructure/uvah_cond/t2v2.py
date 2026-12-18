"""T2 v2 task constraints (spec table T2V2_TASK_SPEC_*.csv, env UVAH_T2V2_SPEC).

The v1 task sentence "Please make a short film of at most N seconds, using at most K shots, with sound." is replaced by the v2 limits
(shots, total seconds, longest single shot, sound, cost cap), so the constraints are part of the task text the generation side reads.
Columns used: v2_max_shots, v2_max_seconds, v2_max_shot_len_s, v2_cost_cap_usd, v2_audio_required."""
from __future__ import annotations

import csv
import os
import re
from pathlib import Path

SPEC_ENV = "UVAH_T2V2_SPEC"
TASK_SENTENCE = re.compile(r"^Please make a short film\b.*$", re.M)


def load_spec(path=None) -> dict:
    p = Path(path or os.environ[SPEC_ENV])
    out = {}
    with open(p, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            out[r["task"]] = dict(set=r["set"], max_shots=int(r["v2_max_shots"]), max_seconds=int(r["v2_max_seconds"]),
                                  max_shot_len_s=int(r["v2_max_shot_len_s"]), cost_cap_usd=float(r["v2_cost_cap_usd"]),
                                  audio_required=r["v2_audio_required"].strip().lower() in ("yes", "true", "1"))
    return out


def task_sentence(c: dict) -> str:
    s = (f"Please make a short film of at most {c['max_seconds']} seconds, using at most {c['max_shots']} shots"
         f"{', with sound' if c['audio_required'] else ''}. No single shot may be longer than {c['max_shot_len_s']} seconds")
    if c["audio_required"]:
        s += ", and every shot must have sound"
    return s + f". The total video and image generation cost of this task must not exceed {c['cost_cap_usd']:g} USD."


def rewrite_brief(text: str, c: dict) -> str:
    """Replace the v1 task sentence by the v2 constraints; if the brief has none, append the sentence."""
    t = text.replace("\r\n", "\n")
    new = task_sentence(c)
    if TASK_SENTENCE.search(t):
        return TASK_SENTENCE.sub(lambda m: new, t, count=1)
    return t.rstrip("\n") + "\n\n" + new + "\n"


def one_shot_seconds(c: dict, nominal_s: int, max_video_s: int = 15) -> int:
    """B0 makes one shot: its length may not exceed the total, the single-shot limit or the backend maximum."""
    return min(max_video_s, nominal_s, c["max_seconds"], c["max_shot_len_s"])
