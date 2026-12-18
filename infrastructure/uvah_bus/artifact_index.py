"""`python -m uvah_bus.artifact_index <run_dir> [--reason CATEGORY=TEXT ...]`: write ARTIFACTS_INDEX.json for one run directory.

Scans the run directory and, when present, `native_artifacts/` (a system's own output copied whole). Every file gets path (relative, `/`),
byte size and SHA-256; each file is listed in exactly one category. A category with no file carries a non-empty `missing_reason`
(default text, or the one given with --reason). The index never lists itself. Read-only apart from writing the index."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

INDEX_NAME = "ARTIFACTS_INDEX.json"
CATEGORIES = ("script", "storyboard", "per_shot_generation", "keyframes_refs", "process_log", "deliverables", "audit")
LABELS = dict(script="script / story outline / character sheet", storyboard="storyboard / shot list",
              per_shot_generation="per-shot generation content (prompts, clips, trace, ledger)",
              keyframes_refs="key frames and reference images (first frames, references)",
              process_log="process record (agent conversation and tool calls, plans, checks)",
              deliverables="deliverables (final film, manifest, report)", audit="audit (AUDIT, verify-run, usage, meta)")
# first match wins; patterns are tested on the lower-case relative path (the prefix `native_artifacts/` is stripped for the test)
RULES = [
    ("deliverables", r"^(final\.mp4|shot_manifest\.json|report\.md)$"),
    ("audit", r"(^|/)(audit[^/]*\.json|verify[^/]*\.json|usage[^/]*|meta\.json)$"),
    ("per_shot_generation", r"^(prompts|clips)/|^(trace|ledger)\.jsonl$|^ledger_state\.json$|(^|/)(request|requests)[^/]*\.json$"),
    ("keyframes_refs", r"^(images|frames|keyframes|references|refs)/|(^|/)(keyframe|first_frame|character|reference)[^/]*\.(png|jpg|jpeg|webp)$"),
    ("process_log", r"^(plans|session|views|checks)/|harness_events\.jsonl$|(^|/)(events|conversation|transcript)[^/]*\.jsonl?$"),
    ("storyboard", r"storyboard|shot_?list|shotlist|shots?\.(json|md|txt|csv)$|scene_?list"),
    ("script", r"script|screenplay|story|outline|character|synopsis|treatment|logline"),
]
DEFAULT_REASON = ("no file of this category was found in the run directory or native_artifacts/ "
                  "(the system did not produce one, or its output uses names this tool does not recognise)")


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def classify(rel: str):
    probe = rel.lower()
    if probe.startswith("native_artifacts/"):
        probe = probe[len("native_artifacts/"):]
    for cat, rx in RULES:
        if re.search(rx, probe):
            return cat
    return None


def build_index(run_dir, reasons: dict | None = None) -> dict:
    root = Path(run_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"not a directory: {root}")
    reasons = reasons or {}
    cats = {c: [] for c in CATEGORIES}
    other = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name == INDEX_NAME:
            continue
        rel = p.relative_to(root).as_posix()
        row = dict(path=rel, bytes=p.stat().st_size, sha256=_sha256(p))
        cat = classify(rel)
        (cats[cat] if cat else other).append(row)
    meta = {}
    try:
        meta = json.loads((root / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    out = dict(schema="uvah.artifacts_index/0.1", run_dir=str(root),
               region=meta.get("region") or "unknown (no region field in meta.json)",
               endpoint_host=meta.get("endpoint_host"), brief_form=meta.get("brief_form"), generated_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               native_artifacts_present=(root / "native_artifacts").is_dir(), categories={})
    for c in CATEGORIES:
        files = cats[c]
        e = dict(label=LABELS[c], count=len(files), bytes=sum(f["bytes"] for f in files), files=files)
        if not files:
            e["missing_reason"] = reasons.get(c) or DEFAULT_REASON
        out["categories"][c] = e
    out["unclassified"] = dict(count=len(other), bytes=sum(f["bytes"] for f in other), files=other)
    out["total_files"] = sum(len(v) for v in cats.values()) + len(other)
    out["total_bytes"] = sum(f["bytes"] for v in cats.values() for f in v) + sum(f["bytes"] for f in other)
    return out


def write_index(run_dir, reasons: dict | None = None) -> Path:
    idx = build_index(run_dir, reasons)
    p = Path(run_dir) / INDEX_NAME
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    tmp.replace(p)
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m uvah_bus.artifact_index", description="write ARTIFACTS_INDEX.json for a run directory")
    ap.add_argument("run_dir")
    ap.add_argument("--reason", action="append", default=[], metavar="CATEGORY=TEXT", help="missing_reason for an empty category")
    a = ap.parse_args(argv)
    reasons = {}
    for r in a.reason:
        k, _, v = r.partition("=")
        if k not in CATEGORIES or not v.strip():
            print(f"bad --reason {r!r}; categories: {', '.join(CATEGORIES)}", file=sys.stderr)
            return 2
        reasons[k] = v.strip()
    p = write_index(a.run_dir, reasons)
    idx = json.loads(p.read_text(encoding="utf-8"))
    print(json.dumps(dict(index=str(p), total_files=idx["total_files"], total_bytes=idx["total_bytes"],
                          empty=[c for c, v in idx["categories"].items() if not v["count"]], unclassified=idx["unclassified"]["count"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
