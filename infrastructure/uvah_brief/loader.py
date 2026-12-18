"""Brief loader (contract section 5). Strict: structural problems raise BriefError."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from uvah_bus.common import uvah_root

BRIEF_ROOT = Path(os.environ.get("UVAH_BRIEFS") or (uvah_root() / "shared" / "briefs"))
STORY_STEMS = {"st1": "S1_The_Noodle_Shop_in_the_Rain", "st2": "S2_The_Library_Card",
               "st3": "S3_The_Last_Basket_of_Apples", "st4": "S4_The_Little_Station_in_the_Snow"}
KIND_DIR = {"str": "structured", "nat": "natural"}
REQUIRED_SECTIONS = ("Story", "Characters", "Places", "Visual style", "Entities that must appear", "Forbidden", "Delivery")
CJK = re.compile(r"[\u2e80-\u2fdf\u3000-\u303f\u3040-\u30ff\u3100-\u312f\u3190-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]")


class BriefError(ValueError):
    pass


@dataclass
class Brief:
    story_id: str
    kind: str
    title: str
    story: str
    request: Optional[str]
    characters: list = field(default_factory=list)
    places: list = field(default_factory=list)
    visual_style: Optional[str] = None
    entities: list = field(default_factory=list)
    shots: list = field(default_factory=list)
    forbidden: list = field(default_factory=list)
    delivery: list = field(default_factory=list)
    n_shots: Optional[int] = None
    shot_seconds: Optional[int] = None
    raw_text: str = ""
    sha256: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _bullets(text: str) -> list:
    return [re.sub(r"^[-*]\s+", "", l.strip()) for l in text.splitlines() if re.match(r"^\s*[-*]\s+", l)]


def _sections(text: str) -> dict:
    parts = re.split(r"(?m)^##\s+", text)
    out = {}
    for p in parts[1:]:
        head, _, body = p.partition("\n")
        out[head.strip()] = body.strip()
    return out


def _parse_shots(sec_name: str, body: str) -> list:
    shots = []
    for l in body.splitlines():
        l = l.strip()
        if not l.startswith("|"):
            continue
        cells = [c.strip() for c in l.strip("|").split("|")]
        if cells[0].lower() == "shot" or set(cells[0]) <= set("-: "):
            continue
        if len(cells) != 3 or not cells[0].isdigit():
            raise BriefError(f"malformed shot-plan row: {l[:80]}")
        shots.append(dict(n=int(cells[0]), place=cells[1], content=cells[2]))
    if not shots:
        raise BriefError("shot plan table is empty")
    if [s["n"] for s in shots] != list(range(1, len(shots) + 1)):
        raise BriefError("shot numbers are not consecutive from 1")
    return shots


def brief_path(story: str, kind: str, root: Path = None) -> Path:
    if story not in STORY_STEMS:
        raise BriefError(f"unknown story id {story!r}; expected one of {sorted(STORY_STEMS)}")
    if kind not in KIND_DIR:
        raise BriefError("kind must be 'str' or 'nat'")
    return (root or BRIEF_ROOT) / KIND_DIR[kind] / f"{STORY_STEMS[story]}.md"


def load_brief(story: str, kind: str, root=None) -> Brief:
    p = brief_path(story, kind, Path(root) if root else None)
    if not p.is_file():
        raise BriefError(f"brief file not found: {p.name}")
    data = p.read_bytes()
    text = data.decode("utf-8").replace("\r\n", "\n")
    if CJK.search(text):
        raise BriefError(f"{p.name}: CJK characters found; briefs must be English")
    sha = hashlib.sha256(data).hexdigest()
    m = re.match(r"#\s+(.+)\n", text)
    if not m:
        raise BriefError(f"{p.name}: missing '# Title' heading")
    title = m.group(1).strip()
    if kind == "nat":
        paras = [x.strip() for x in re.split(r"\n\s*\n", text[m.end():]) if x.strip()]
        if len(paras) < 2:
            raise BriefError(f"{p.name}: natural brief needs a story paragraph and a request")
        req_i = next((i for i, x in enumerate(paras) if re.match(r"(?i)please\b", x)), len(paras) - 1)
        story_txt = "\n\n".join(paras[:req_i])
        request = "\n\n".join(paras[req_i:])
        return Brief(story, kind, title, story_txt, request, raw_text=text, sha256=sha)
    secs = _sections(text)
    for s in REQUIRED_SECTIONS:
        if s not in secs:
            raise BriefError(f"{p.name}: missing section '## {s}'")
    plan_name = next((k for k in secs if k.startswith("Shot plan")), None)
    if plan_name is None:
        raise BriefError(f"{p.name}: missing '## Shot plan' section")
    shots = _parse_shots(plan_name, secs[plan_name])
    delivery = _bullets(secs["Delivery"])
    sm = re.search(r"about\s+(\d+)\s+seconds\s+each", plan_name + " " + " ".join(delivery))
    chars = []
    for b in _bullets(secs["Characters"]):
        name, _, desc = b.partition(":")
        chars.append(dict(name=name.strip(), description=desc.strip()))
    if not chars:
        raise BriefError(f"{p.name}: no characters listed")
    return Brief(story, kind, title, secs["Story"].strip(), None, chars, _bullets(secs["Places"]), secs["Visual style"].strip(),
                 _bullets(secs["Entities that must appear"]), shots, _bullets(secs["Forbidden"]), delivery, len(shots),
                 int(sm.group(1)) if sm else None, text, sha)


def publish_briefs(src: Path, dst: Path = None) -> dict:
    """One-way copy of the 8 brief files with a hash manifest."""
    dst = dst or BRIEF_ROOT
    manifest = {}
    for d in ("natural", "structured"):
        (dst / d).mkdir(parents=True, exist_ok=True)
        for f in sorted((Path(src) / d).glob("*.md")):
            shutil.copyfile(f, dst / d / f.name)
            manifest[f"{d}/{f.name}"] = hashlib.sha256((dst / d / f.name).read_bytes()).hexdigest()
    (dst / "MANIFEST.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest
