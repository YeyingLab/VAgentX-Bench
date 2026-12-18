"""Read-only recovery of finished DashScope tasks (Wan 2.6): `python -m uvah_backend_wan26.recover --out DIR --task-id ID [--task-id ID ...]`
or `--window START END` (Beijing time YYYYMMDDhhmmss) to list the tasks of the key in that window first (no download).

For each task id: GET /api/v1/tasks/<id> (no new task, no charge), and when it SUCCEEDED the result (video or image) is downloaded into DIR
as `<task_id>.raw.mp4` / `<task_id>.png`, plus `<task_id>.json` with status, model and times. Result URLs are usually valid for 24 h.
A video also gets a converted copy `<task_id>.mp4` (1280x704, 24 fps, same conversion as the adapter). Nothing is submitted; the key is read from
the environment (DASHSCOPE_CN_API_KEY) and never printed. Files placed in a run directory must be labelled as recovered after the fact."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from uvah_bus.common import BackendError

from .wan import TASK_PATH, WanBackend, _find_image_url


def list_tasks(be: WanBackend, start: str, end: str, page_size: int = 100) -> list:
    out, page = [], 1
    while True:
        j = be._request("GET", f"/api/v1/tasks?start_time={start}&end_time={end}&page_no={page}&page_size={page_size}", None, False, 30)
        out += j.get("data") or []
        if len(out) >= int(j.get("total") or 0) or not j.get("data"):
            return sorted(out, key=lambda d: d.get("gmt_create", 0))
        page += 1


def recover_one(be: WanBackend, task_id: str, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    j = be._request("GET", TASK_PATH + task_id, None, False, 30)
    o = j.get("output") or {}
    info = dict(task_id=task_id, status=o.get("task_status"), submit_time=o.get("submit_time"), end_time=o.get("end_time"),
                request_id=j.get("request_id"), retrieved_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                note="recovered after the fact; not part of the delivery of any run")
    if o.get("task_status") != "SUCCEEDED":
        info["result"] = "not available (task not SUCCEEDED)"
    elif o.get("video_url"):
        raw = out_dir / f"{task_id}.raw.mp4"
        be._download(o["video_url"], raw, 300)
        conv = out_dir / f"{task_id}.mp4"
        try:
            be._normalize(raw, conv, bool((j.get("usage") or {}).get("audio", True)))
        except BackendError as e:
            info["convert_error"] = e.message
        info.update(result="video", files=[raw.name] + ([conv.name] if conv.exists() else []), usage=j.get("usage"))
    else:
        url = _find_image_url(o)
        if url:
            png = out_dir / f"{task_id}.png"
            be._download(url, png, 120)
            info.update(result="image", files=[png.name])
        else:
            info["result"] = "SUCCEEDED but no result URL found"
    (out_dir / f"{task_id}.json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
    return info


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m uvah_backend_wan26.recover", description=__doc__.split("\n")[0])
    ap.add_argument("--out", help="directory for recovered files")
    ap.add_argument("--task-id", action="append", default=[])
    ap.add_argument("--window", nargs=2, metavar=("START", "END"), help="list tasks of the key in this Beijing-time window (YYYYMMDDhhmmss)")
    ap.add_argument("--region", default="cn")
    a = ap.parse_args(argv)
    be = WanBackend(region=a.region)
    if be.check_ready():
        print(be.check_ready(), file=sys.stderr)
        return 2
    if a.window:
        for d in list_tasks(be, *a.window):
            print(json.dumps(dict(task_id=d["task_id"], model=d.get("model_name"), status=d.get("status"), created_ms=d.get("gmt_create"),
                                  start_ms=d.get("start_time"), end_ms=d.get("end_time"))))
    if a.task_id:
        if not a.out:
            print("--out is required with --task-id", file=sys.stderr)
            return 2
        for t in a.task_id:
            print(json.dumps(recover_one(be, t, Path(a.out)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
