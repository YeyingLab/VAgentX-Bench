# UVAH-CANARY-EVAL-0633456B230C8AEB
"""Build the evaluation sandbox for ONE video. The sandbox contains only: the frames of this video,
the propositions to judge, a small context file, and the card skills. Nothing from the generation side.

Library use:
    build_from_video(out_dir, video_path, video_id, propositions, brief_kind, expected_shots=None, frames_per_shot=6)
    build_from_frames(out_dir, video_id, shots_frames, propositions, brief_kind, ...)
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SKILL_NAMES = ["uvah-eval-agent", "judge-identity", "judge-location", "judge-state", "judge-event"]
FRAME_W = 640
STRIP_CELL_W = 512
FRAC_6 = [0.06, 0.22, 0.38, 0.54, 0.70, 0.94]


def _run(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def probe_duration(video: Path) -> float | None:
    r = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video)])
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


def detect_cuts(video: Path, thr: float = 0.35) -> list[float]:
    r = _run(["ffmpeg", "-hide_banner", "-i", str(video), "-vf", f"select='gt(scene,{thr})',showinfo", "-an", "-f", "null", "-"], 600)
    return sorted(float(m) for m in re.findall(r"pts_time:([0-9.]+)", r.stderr))


def shot_boundaries(video: Path, duration: float, expected_n: int | None) -> tuple[list[tuple[float, float]], str]:
    cuts = [c for c in detect_cuts(video) if 0.5 < c < duration - 0.5]
    merged: list[float] = []
    for c in cuts:
        if not merged or c - merged[-1] > 1.0:
            merged.append(c)
    if expected_n is None:
        edges = [0.0] + merged + [duration]
        return list(zip(edges[:-1], edges[1:])), "scene_cut"
    if len(merged) == expected_n - 1:
        edges = [0.0] + merged + [duration]
        return list(zip(edges[:-1], edges[1:])), "scene_cut"
    step = duration / expected_n
    return [(i * step, (i + 1) * step) for i in range(expected_n)], "equal_split"


def extract_frame(video: Path, t: float, dst: Path) -> bool:
    dst.parent.mkdir(parents=True, exist_ok=True)
    r = _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video),
              "-frames:v", "1", "-vf", f"scale={FRAME_W}:-2", "-q:v", "3", str(dst)])
    return r.returncode == 0 and dst.exists() and dst.stat().st_size > 0


def _label(img: Image.Image, text: str) -> Image.Image:
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 18)
    except OSError:
        font = ImageFont.load_default()
    w = d.textlength(text, font=font)
    d.rectangle([0, 0, w + 10, 24], fill=(0, 0, 0))
    d.text((5, 2), text, fill=(255, 255, 0), font=font)
    return img


def make_strip(frames: list[tuple[str, Path]], dst: Path) -> None:
    cols = 3
    rows = (len(frames) + cols - 1) // cols
    ims = []
    for fid, p in frames:
        im = Image.open(p).convert("RGB")
        h = round(im.height * STRIP_CELL_W / im.width)
        ims.append(_label(im.resize((STRIP_CELL_W, h)), fid))
    ch = max(i.height for i in ims)
    sheet = Image.new("RGB", (cols * STRIP_CELL_W, rows * ch), (20, 20, 20))
    for i, im in enumerate(ims):
        sheet.paste(im, ((i % cols) * STRIP_CELL_W, (i // cols) * ch))
    dst.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dst, quality=85)


def _luma(p: Path) -> float:
    return float(np.asarray(Image.open(p).convert("L").resize((64, 36)), dtype=np.float32).mean())


def _diff(a: Path, b: Path) -> float:
    x = np.asarray(Image.open(a).convert("L").resize((64, 36)), dtype=np.float32)
    y = np.asarray(Image.open(b).convert("L").resize((64, 36)), dtype=np.float32)
    return float(np.abs(x - y).mean())


def build_from_frames(out_dir: Path, video_id: str, shots_frames: list[list[tuple[Path, float | None]]],
                      propositions: list[dict], brief_kind: str, expected_shots: int | None = None,
                      boundary_method: str = "given", bounds: list[tuple[float, float]] | None = None,
                      playable: bool = True, duration: float | None = None,
                      shot_ids: list[int] | None = None) -> dict:
    out = Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    (out / "frames").mkdir(parents=True)
    (out / "strips").mkdir()
    (out / "output").mkdir()
    frames_meta, strips_meta = [], []
    all_paths: list[Path] = []
    sid = shot_ids or list(range(1, len(shots_frames) + 1))
    for s, group in zip(sid, shots_frames):
        cells = []
        for k, (src, t) in enumerate(group):
            fid = f"F{s:02d}_{k:02d}"
            dst = out / "frames" / f"{fid}.jpg"
            im = Image.open(src).convert("RGB")
            if im.width != FRAME_W:
                im = im.resize((FRAME_W, round(im.height * FRAME_W / im.width)))
            im.save(dst, quality=90)
            frames_meta.append({"id": fid, "shot": s, "t_s": None if t is None else round(t, 3),
                                "path": f"frames/{fid}.jpg", "w": im.width, "h": im.height})
            cells.append((fid, dst))
            all_paths.append(dst)
        if cells:
            make_strip(cells, out / "strips" / f"shot{s:02d}.jpg")
            strips_meta.append({"shot": s, "path": f"strips/shot{s:02d}.jpg", "frame_ids": [c[0] for c in cells]})
    lumas = [_luma(p) for p in all_paths]
    all_black = bool(lumas) and max(lumas) < 8.0
    frozen = bool(all_paths) and len(all_paths) > 2 and max(_diff(all_paths[0], p) for p in all_paths[1:]) < 1.0
    n_shots = len(shots_frames)
    degenerate = (not playable) or all_black or frozen or n_shots == 0
    reliable = (brief_kind == "str") and (expected_shots is None or expected_shots == n_shots) and not degenerate
    manifest = {"video_id": video_id, "n_shots": n_shots, "frames": frames_meta, "strips": strips_meta,
                "shot_boundaries": [{"shot": sid[i], "start_s": round(a, 3), "end_s": round(b, 3)} for i, (a, b) in enumerate(bounds or [])],
                "boundary_method": boundary_method}
    (out / "frames" / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    ctx = {"video_id": video_id, "brief_kind": brief_kind, "n_shots_detected": n_shots, "hint_reliable": reliable,
           "shot_ids": sid, "degenerate": degenerate, "video_checks": {"playable": playable, "all_black": all_black, "frozen": frozen,
                                                      "duration_s": duration}}
    (out / "context.json").write_text(json.dumps(ctx, indent=1), encoding="utf-8")
    props = []
    for p in propositions:
        q = {"id": p["id"], "type": p["type"], "mode": p["mode"], "text": p["text"],
             "shots": p.get("shots") if brief_kind == "str" else None}
        if p.get("family"):
            q["family"] = p["family"]
        props.append(q)
    (out / "propositions.json").write_text(json.dumps(props, indent=1), encoding="utf-8")
    for name in SKILL_NAMES:
        shutil.copytree(ROOT / "skills" / name, out / "skills" / name)
    return ctx


def build_from_video(out_dir: Path, video_path: Path, video_id: str, propositions: list[dict], brief_kind: str,
                     expected_shots: int | None = None, frames_per_shot: int = 6,
                     bounds: list[tuple[float, float]] | None = None, shot_ids: list[int] | None = None) -> dict:
    video = Path(video_path)
    tmp = Path(out_dir).parent / f"_tmp_{video_id}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    dur = probe_duration(video)
    if not dur:
        return build_from_frames(out_dir, video_id, [], propositions, brief_kind, expected_shots, playable=False)
    if bounds:
        method = "given"
    else:
        bounds, method = shot_boundaries(video, dur, expected_shots)
    fr = FRAC_6 if frames_per_shot == 6 else [0.05 + 0.9 * i / (frames_per_shot - 1) for i in range(frames_per_shot)]
    groups = []
    for s, (a, b) in enumerate(bounds, start=1):   # s = position; the sandbox shot number comes from shot_ids
        g = []
        for k, f in enumerate(fr):
            t = a + (b - a) * f
            dst = tmp / f"s{s:02d}_{k:02d}.jpg"
            if extract_frame(video, min(t, dur - 0.05), dst):
                g.append((dst, t))
        groups.append(g)
    ctx = build_from_frames(out_dir, video_id, groups, propositions, brief_kind, expected_shots, method, bounds, True, dur, shot_ids)
    shutil.rmtree(tmp, ignore_errors=True)
    return ctx
