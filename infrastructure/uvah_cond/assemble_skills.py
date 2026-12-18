r"""Collect the finished skills of the pilot into one hash-listed folder ($UVAH_ROOT\repos\skills) used by the F condition.

  python -m uvah_cond.assemble_skills [--src <dir with skill folders>]...
Every skill is a folder with a SKILL.md. Skill files are scanned (CJK, canary) before they are copied; a hit stops the copy.
The folder is rebuilt from scratch each time, so it holds exactly the skills found in the sources."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

from uvah_hygiene.scanners import scan_canary, scan_cjk

from uvah_bus.common import uvah_root

DEFAULT_SRC = [str(uvah_root() / "skills_src")]
DEST = uvah_root() / "repos" / "skills"


def assemble(srcs, dest=DEST) -> dict:
    found = {}
    for s in srcs:
        s = Path(s)
        if s.is_dir():
            for d in sorted(s.iterdir()):
                if (d / "SKILL.md").is_file():
                    if d.name in found:
                        raise SystemExit(f"two skills named {d.name}")
                    found[d.name] = d
    hits = scan_cjk(list(found.values())) + scan_canary(list(found.values()))
    if hits:
        raise SystemExit(f"scanner hit in skill files, nothing copied: {hits[:3]}")
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    manifest = {}
    for name, d in found.items():
        shutil.copytree(d, dest / name)
        for f in sorted((dest / name).rglob("*")):
            if f.is_file():
                manifest[f"{name}/{f.relative_to(dest / name).as_posix()}"] = hashlib.sha256(f.read_bytes()).hexdigest()
    (dest / "MANIFEST.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", action="append", default=None)
    a = ap.parse_args()
    m = assemble(a.src or DEFAULT_SRC)
    print(json.dumps(sorted({k.split("/")[0] for k in m})), len(m), "files")


if __name__ == "__main__":
    main()
