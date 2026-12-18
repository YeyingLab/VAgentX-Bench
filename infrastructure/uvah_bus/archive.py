"""Bus-owned archive of every successful generation (video and image), so that per-shot reconciliation does not depend on the agent keeping its files.

After a successful gen_video / gen_image the bus saves its own read-only copy in <run>/bus_archive/<call_id>.<ext> and appends call_id, kind, sha256, the
agent-visible path and the shot id to bus_archive/index.jsonl. The directory is not mentioned in TOOLS.md or prompts. `reconcile(run_dir)` compares the
ledger with the archive: every billed successful call must have an archive file with the ledger's SHA-256, else PER_SHOT_MISMATCH (archive_missing).
A file the agent deleted or changed in its own directory does not cause a mismatch; it is listed (agent_missing_archive_ok / agent_modified_archive_ok)."""
from __future__ import annotations

import json
import os
import shutil
import stat
import time
from pathlib import Path

from .common import sha256_file

DIR = "bus_archive"


def save(story_dir, call_id: str, kind: str, src, sha256: str, shot_id=None, agent_path=None) -> bool:
    """Copy a successful result into the archive (read-only) and index it. Never raises: a failed archive shows later as archive_missing."""
    try:
        d = Path(story_dir) / DIR
        d.mkdir(exist_ok=True)
        dst = d / f"{call_id}{Path(src).suffix.lower()}"
        shutil.copyfile(src, dst)
        os.chmod(dst, stat.S_IREAD)
        with open(d / "index.jsonl", "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(dict(call_id=call_id, kind=kind, sha256=sha256, file=dst.name, shot_id=shot_id, agent_path=agent_path, t_unix=round(time.time(), 3))) + "\n")
        return True
    except Exception:
        return False


def _jl(p: Path):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.is_file() else []


def reconcile(run_dir) -> dict:
    sd = Path(run_dir)
    ad = sd / DIR
    idx = {r["call_id"]: r for r in _jl(ad / "index.jsonl")}
    paths = {r["call_id"]: (r.get("result_ref") or {}).get("path") for r in _jl(sd / "trace.jsonl") if r.get("call_id")}
    calls = [r for r in _jl(sd / "ledger.jsonl") if r.get("tool") in ("gen_video", "gen_image") and r.get("status") == "ok" and r.get("output_sha256")]
    out = dict(archive_present=ad.is_dir(), ok_calls=len(calls), archive_ok=0, archive_missing=[], agent_missing_archive_ok=[], agent_modified_archive_ok=[])
    for r in calls:
        cid, sha = r["call_id"], r["output_sha256"]
        e = idx.get(cid)
        f = ad / e["file"] if e else None
        if not (e and f.is_file() and e["sha256"] == sha and sha256_file(f) == sha):
            out["archive_missing"].append(dict(call_id=cid, kind=r["tool"], sha256=sha, shot_id=r.get("shot_id")))
            continue
        out["archive_ok"] += 1
        ap = paths.get(cid)
        a = (sd / ap) if ap else None
        if a is not None and not a.is_file():
            out["agent_missing_archive_ok"].append(dict(call_id=cid, kind=r["tool"], sha256=sha, shot_id=r.get("shot_id"), agent_path=ap))
        elif a is not None and sha256_file(a) != sha:
            out["agent_modified_archive_ok"].append(dict(call_id=cid, kind=r["tool"], sha256=sha, shot_id=r.get("shot_id"), agent_path=ap))
    out["match"] = not out["archive_missing"]
    out["legacy_run_without_archive"] = (not out["archive_present"]) and bool(calls)
    return out


def write_report(run_dir) -> dict:
    """per_shot_reconcile.json in the run; PER_SHOT_MISMATCH.md when a billed call has no intact archive file (runs from before the archive existed are marked, not failed)."""
    sd = Path(run_dir)
    r = reconcile(sd)
    (sd / "per_shot_reconcile.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
    if not r["match"] and not r["legacy_run_without_archive"]:
        (sd / "PER_SHOT_MISMATCH.md").write_text("# PER_SHOT_MISMATCH\n\nbilled successful calls without an intact bus archive file:\n" +
                                                 "".join(f"- {x['call_id']} {x['kind']} sha {x['sha256'][:12]} shot {x['shot_id']}\n" for x in r["archive_missing"]), encoding="utf-8", newline="\n")
    return r


if __name__ == "__main__":
    import sys
    print(json.dumps(write_report(sys.argv[1]), indent=1))
