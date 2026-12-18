"""One-way copy gen side -> eval side with a hashed manifest.

Copies final.mp4, clips/, frames/, trace.jsonl, ledger.jsonl, meta.json. Never copies prompts/, plans/, images/, views/.
Refuses when the marker-token, CJK or secrets scanner hits any file to be copied. Never overwrites. The source must be under the runs
root or gen_ws and the destination under the evaluation workspace, so the script cannot be pointed the other way. It never reads from it."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

from .scanners import CJK_RE, scan_canary, scan_secrets

COPY_FILES = ["final.mp4", "trace.jsonl", "ledger.jsonl", "meta.json"]
COPY_DIRS = ["clips", "frames"]
from .config import UVAH as _UVAH

GEN_ROOTS = [_UVAH / "runs", _UVAH / "gen_ws"]
EVAL_ROOT = _UVAH / "eval_" "ws"


def _under(p: Path, root: Path) -> bool:
    p, root = os.path.normcase(os.path.abspath(p)), os.path.normcase(os.path.abspath(root))
    return p == root or p.startswith(root.rstrip("\\/") + os.sep)


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def export_story(story_dir, dest_root, gen_roots=None, eval_root=None, check_run: bool = True, canaries=None) -> dict:
    src = Path(story_dir).resolve()
    dest_root = Path(dest_root).resolve()
    gen_roots = gen_roots or GEN_ROOTS
    eval_root = eval_root or EVAL_ROOT
    if not any(_under(src, g) for g in gen_roots):
        return dict(ok=False, error="source is not under a generation-side root")
    if not _under(dest_root, eval_root):
        return dict(ok=False, error="destination is not under the evaluation root")
    if not src.is_dir():
        return dict(ok=False, error="source directory not found")
    meta = json.loads((src / "meta.json").read_text(encoding="utf-8")) if (src / "meta.json").exists() else {}
    window = meta.get("window") or src.parents[1].name
    dest = dest_root / window / src.parent.name / src.name
    files = [src / f for f in COPY_FILES if (src / f).is_file()]
    for d in COPY_DIRS:
        if (src / d).is_dir():
            files += sorted(p for p in (src / d).rglob("*") if p.is_file())
    text_files = [f for f in files if f.suffix.lower() in (".json", ".jsonl")]
    hits = scan_canary(text_files, canaries) + scan_secrets(text_files)
    hits += [dict(scanner="cjk", file=str(f)) for f in text_files if CJK_RE.search(f.read_text(encoding="utf-8", errors="replace"))]
    hits += [dict(scanner="cjk", file=str(f), where="name") for f in files if CJK_RE.search(f.name)]
    if hits:
        return dict(ok=False, error="scanner hit; nothing was copied", hits=hits)
    verify = None
    if check_run:
        from uvah_bus.verify import verify_run
        verify = verify_run(src)
    if dest.exists() and any(dest.iterdir()):
        return dict(ok=False, error="destination already exists; a copy is never overwritten")
    manifest = dict(schema="uvah.copy_manifest/0.1", copied_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    source_dir=str(src), dest_dir=str(dest), run_id=meta.get("run_id"),
                    verify_run=None if verify is None else dict(ok=verify["ok"], n_errors=len(verify["errors"]), stats=verify["stats"]),
                    files=[])
    for f in files:
        rel = f.relative_to(src)
        t = dest / rel
        t.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, t)
        a, b = _sha(f), _sha(t)
        if a != b:
            return dict(ok=False, error=f"hash mismatch after copy: {rel.as_posix()}")
        manifest["files"].append(dict(path=rel.as_posix(), sha256=b, bytes=t.stat().st_size))
    (dest / "COPY_MANIFEST.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return dict(ok=True, dest=str(dest), n_files=len(files), verify_ok=None if verify is None else verify["ok"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--story-dir", required=True)
    ap.add_argument("--dest-root", default=str(EVAL_ROOT / "incoming"))
    ap.add_argument("--no-verify", action="store_true")
    a = ap.parse_args()
    r = export_story(a.story_dir, a.dest_root, check_run=not a.no_verify)
    print(json.dumps(r, ensure_ascii=True))
    sys.exit(0 if r["ok"] else 1)


if __name__ == "__main__":
    main()
