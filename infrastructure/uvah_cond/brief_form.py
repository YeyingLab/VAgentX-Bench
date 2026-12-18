"""Structured-brief input for B0 (STRUCT1): `UVAH_BRIEF_FORM=structured` makes the driver read brief.structured.md instead of brief.natural.md.

Rule v2 (nothing is rewritten, summarised or reordered):
  one text in priority order: Story, Visual style, shot lines "Shot n (perspective): action", Characters, Places, Entities.
  Over the limit the text is cut only at the tail, on a word boundary. The first-frame prompt is that text cut at MAX_IMAGE_PROMPT
  (image-01: 1500 characters, the adapter cuts the tail beyond that), the video prompt the same text cut at MAX_VIDEO_PROMPT
  (3500 characters). request.json records section sizes, total, limits, kept characters, whole shot lines kept
  and the sections cut. A shot plan cut short is the real limit of B0 as a single-call baseline, not a failure."""
from __future__ import annotations

import os
import re

BRIEF_FORM_ENV = "UVAH_BRIEF_FORM"
MAX_IMAGE_PROMPT = 1500
MAX_VIDEO_PROMPT = 3500          # video prompt character cap


def brief_form() -> str:
    v = (os.environ.get(BRIEF_FORM_ENV) or "natural").strip().lower()
    if v not in ("natural", "structured"):
        raise ValueError(f"{BRIEF_FORM_ENV} must be natural or structured, got {v!r}")
    return v


def brief_filename(form: str | None = None) -> str:
    return "brief.structured.md" if (form or brief_form()) == "structured" else "brief.natural.md"


def parse_structured(text: str) -> dict:
    text = text.replace("\r\n", "\n")
    parts = re.split(r"(?m)^## (.+)$", text)
    secs = {parts[i].strip(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    title = next((l[2:].strip() for l in text.split("\n") if l.startswith("# ")), "")
    plan_key = next((k for k in secs if k.startswith("Shot plan")), None)
    if not plan_key or "Story" not in secs:
        raise ValueError("structured brief needs a Story section and a Shot plan section")
    rows = []
    for line in secs[plan_key].split("\n"):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 5 and cells[0].isdigit():
            rows.append(cells[:5])
    if not rows:
        raise ValueError("no shot rows in the shot plan")
    m = re.search(r"about\s+(\d+)\s+seconds in total", secs.get("Delivery", "")) or re.search(r"about\s+(\d+)\s+seconds", secs.get("Delivery", ""))
    if not m:
        raise ValueError("no total length in the Delivery section")
    return dict(title=title, sections=secs, shots=rows, nominal_s=int(m.group(1)), audio=secs.get("Audio", ""), full=False, structured=True)


def _blocks(b: dict) -> list:
    """Priority order (rule v2): Story, Visual style, shot lines "Shot n (perspective): action", Characters, Places, Entities."""
    sec = b["sections"]
    lines = [f"Shot {n} ({persp}): {action}" for n, _setting, _chars, action, persp in b["shots"]]
    out = [("Story", "Story: " + sec["Story"]), ("Visual style", "Visual style: " + sec.get("Visual style", "")),
           ("Shot plan", "Shot plan:\n" + "\n".join(lines)),
           ("Characters", "Characters: " + sec.get("Characters", "")), ("Places", "Places: " + sec.get("Places", "")),
           ("Entities that must appear", "Entities that must appear: " + sec.get("Entities that must appear", ""))]
    return [(n, t) for n, t in out if n == "Shot plan" or sec.get(n, "").strip()]


def _cut(full: str, limit: int) -> str:
    if len(full) <= limit:
        return full
    cut = max(full.rfind(" ", 0, limit + 1), full.rfind("\n", 0, limit + 1))
    return full[:cut].rstrip()


def _record(blocks: list, full: str, text: str, limit: int, n_shots: int) -> dict:
    sizes, pos, cut_names, shot_lines_kept = {}, 0, [], 0
    for name, t in blocks:
        sizes[name] = len(t)
        end = pos + len(t)
        if end > len(text):
            cut_names.append(name)
        if name == "Shot plan":
            ln_pos = pos + len("Shot plan:\n")
            for ln in t.split("\n")[1:]:
                if ln_pos + len(ln) <= len(text):
                    shot_lines_kept += 1
                ln_pos += len(ln) + 1
        pos = end + 2
    return dict(section_chars=sizes, chars_full=len(full), limit=limit, chars_kept=len(text), shot_lines_total=n_shots,
                shot_lines_kept=shot_lines_kept, sections_cut_or_partly_cut=cut_names, removed_words=len(full.split()) - len(text.split()))


def build_structured_prompts(b: dict, suffix: str | None = None) -> dict:
    """suffix (T3): the defect list, appended verbatim after the structured text. It is never cut or reworded; the structured part is cut at the
    tail (word boundary) so that structured part + blank line + suffix fits each limit. A suffix that alone exceeds a limit sets over_limit."""
    blocks = _blocks(b)
    full = "\n\n".join(t for _, t in blocks)
    n = len(b["shots"])
    over = False
    out = {}
    for name, limit in (("first_frame", MAX_IMAGE_PROMPT), ("video", MAX_VIDEO_PROMPT)):
        room = limit - (len(suffix) + 2 if suffix else 0)
        if room <= 0:
            over, room = True, 0
        base = _cut(full, room) if room else ""
        rec = _record(blocks, full, base, room, n)
        if suffix:
            rec.update(suffix_chars=len(suffix), suffix_verbatim=True, limit_total=limit)
        out[name] = (base + "\n\n" + suffix) if suffix else base
        out[name + "_rec"] = rec
    return dict(first_frame=out["first_frame"], video=out["video"], removed_words=[], video_seconds=min(15, b["nominal_s"]), over_limit=over,
                structured=dict(first_frame=out["first_frame_rec"], video=out["video_rec"]))
