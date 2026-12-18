# UVAH-CANARY-EVAL-0633456B230C8AEB
"""MCP stdio server with ONE tool, video_look(proposition_id, question, start_s, end_s), backed by MiniMax-M3 video understanding.

Returns time-stamped OBSERVATIONS, never verdicts. Guardrails (all enforced here, not by the model):
  - reads only the ONE video named in UVAH_VL_VIDEO (the tool has no path argument)
  - proposition_id must be one of UVAH_VL_PROP_IDS (separator '|'); at most UVAH_VL_MAX_PER_PROP calls per proposition and
    UVAH_VL_MAX_TOTAL calls overall; clip length at most UVAH_VL_MAX_CLIP_S seconds; question at most 600 characters;
    output at most UVAH_VL_MAX_OUT_CHARS characters
  - the API key is read from MINIMAX_API_KEY inside this process only; it is never returned, logged or put in an argument
  - every call (accepted or refused) is appended to UVAH_VL_LOG as one JSON line: time, proposition, question, range, usage, summary
Optional: UVAH_VL_MANIFEST (frames/manifest.json of the sandbox) lets the result list the frame ids that lie inside the range,
so the agent can read those frames itself. UVAH_VL_FAKE=1 answers with a canned text and no network (tests only).
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from mcp.server.fastmcp import FastMCP

VIDEO = Path(os.environ["UVAH_VL_VIDEO"]).resolve()
MANIFEST = Path(os.environ["UVAH_VL_MANIFEST"]) if os.environ.get("UVAH_VL_MANIFEST") else None
PROP_IDS = {x for x in os.environ.get("UVAH_VL_PROP_IDS", "").split("|") if x}
MAX_PER_PROP = int(os.environ.get("UVAH_VL_MAX_PER_PROP", "3"))
MAX_TOTAL = int(os.environ.get("UVAH_VL_MAX_TOTAL", str(MAX_PER_PROP * max(1, len(PROP_IDS)))))
MAX_CLIP_S = float(os.environ.get("UVAH_VL_MAX_CLIP_S", "8"))
MAX_OUT = int(os.environ.get("UVAH_VL_MAX_OUT_CHARS", "1800"))
FPS = float(os.environ.get("UVAH_VL_FPS", "2"))
LONG_SIDE = int(os.environ.get("UVAH_VL_LONG_SIDE", "640"))
LOG = Path(os.environ.get("UVAH_VL_LOG", "video_look_log.jsonl"))
BASE = os.environ.get("UVAH_VL_BASE", "https://api.minimaxi.com/v1")
MODEL = os.environ.get("UVAH_VL_MODEL", "MiniMax-M3")
FAKE = os.environ.get("UVAH_VL_FAKE") == "1"

SYSTEM = (
    "You are a video observer in a quality-assurance pipeline. You receive a short clip that covers {a:.1f}-{b:.1f} seconds of a longer film. "
    "Answer the question with OBSERVATIONS only, as short lines of the form '[t=1.5s] what is visible', where t is seconds from the START OF THE CLIP. "
    "Describe visible people, objects, positions, states and motions, and say what changes between earlier and later parts of the clip and when. "
    "Do NOT say whether any claim is true, satisfied or violated, give no verdict and no score, and do not guess about anything that is not visible: "
    "write 'not visible' instead. No speculation about story or intent. Be concise."
)

mcp = FastMCP("videolook")
_counts: dict[str, int] = {}
_total = 0


def _log(row: dict) -> None:
    row = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "component": "eval", "tool": "video_look", **row}
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def _duration() -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(VIDEO)],
                       capture_output=True, text=True, timeout=60)
    return float(r.stdout.strip())


def _frames_in_range(a: float, b: float) -> str:
    if not MANIFEST or not MANIFEST.exists():
        return ""
    try:
        m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except Exception:
        return ""
    ids = [f"{f['id']}@{f['t_s']:.1f}s" for f in m.get("frames", []) if f.get("t_s") is not None and a - 0.25 <= f["t_s"] <= b + 0.25]
    return ", ".join(ids[:24])


_RL_WORDS = ("limit", "remain", "quota", "retry-after", "balance")


def _rate_headers(h) -> dict:
    """Quota / rate-limit headers the service sends (names and values only; never the request headers)."""
    try:
        return {k.lower(): v for k, v in dict(h).items() if any(w in k.lower() for w in _RL_WORDS)}
    except Exception:
        return {}


_last: dict = {}


def _cut(a: float, b: float, dst: Path) -> None:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{a:.3f}", "-i", str(VIDEO), "-t", f"{b - a:.3f}", "-an",
                        "-vf", f"scale='min({LONG_SIDE},iw)':-2", "-c:v", "libx264", "-crf", "30", "-preset", "veryfast",
                        "-pix_fmt", "yuv420p", str(dst)], capture_output=True, text=True, timeout=180)
    if r.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
        raise RuntimeError("could not cut the clip")


def _ask(question: str, a: float, b: float, clip: Path) -> tuple[str, dict]:
    if FAKE:
        return "[t=0.5s] (fake observation) the clip shows a scene.\n[t=2.0s] nothing changes.", {"prompt_tokens": 0, "completion_tokens": 0}
    key = os.environ.get("MINIMAX_API_KEY")
    if not key:
        raise RuntimeError("tool is not configured (missing credentials)")
    data = base64.b64encode(clip.read_bytes()).decode()
    body = {"model": MODEL, "thinking": {"type": "disabled"}, "temperature": 0, "max_completion_tokens": 900,
            "messages": [{"role": "system", "content": SYSTEM.format(a=a, b=b)},
                         {"role": "user", "content": [{"type": "text", "text": question},
                                                      {"type": "video_url", "video_url": {"url": "data:video/mp4;base64," + data, "fps": FPS,
                                                                                         "detail": "default", "max_long_side_pixel": LONG_SIDE}}]}]}
    last = "unknown error"
    for attempt in range(3):
        try:
            req = urllib.request.Request(BASE + "/chat/completions", data=json.dumps(body).encode(),
                                         headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
            resp = urllib.request.urlopen(req, timeout=150)
            _last["headers"] = _rate_headers(resp.headers)
            r = json.load(resp)
            if r.get("base_resp", {}).get("status_code", 0) != 0:
                _last["warning"] = f"api status {r['base_resp'].get('status_code')}: {str(r['base_resp'].get('status_msg'))[:80]}"
                raise RuntimeError(f"api status {r['base_resp'].get('status_code')}")
            text = r["choices"][0]["message"]["content"] or ""
            return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip(), r.get("usage", {})
        except urllib.error.HTTPError as e:
            last = f"http {e.code}"
            _last["warning"] = f"http {e.code}"
            _last["headers"] = _rate_headers(e.headers)
            if e.code not in (429, 500, 502, 503, 504):
                break
        except Exception as e:
            last = type(e).__name__
        time.sleep(4 * 2 ** attempt)
    raise RuntimeError("video service failed: " + last)   # never include request details


@mcp.tool()
def video_look(proposition_id: str, question: str, start_s: float, end_s: float) -> str:
    """Look at a short time range of the film under evaluation and get time-stamped OBSERVATIONS (not verdicts).

    proposition_id: the id of the proposition you are working on (needed for the per-proposition call limit).
    question: what to look for, for example 'Where is the helmet at the start and at the end of this clip, and when does it move?'
    start_s, end_s: seconds from the start of the film; the range must be at most the maximum clip length.
    The answer lists observations with times; it never says whether a proposition holds. You decide the verdict yourself and must
    cite at least one frame that you read yourself from the same time range.
    """
    global _total
    call_id = uuid.uuid4().hex[:8]
    t0 = time.time()
    base = {"call_id": call_id, "proposition_id": proposition_id, "question": question[:600], "start_s": start_s, "end_s": end_s}

    def refuse(msg: str):
        _log({**base, "status": "refused", "reason": msg})
        raise ValueError(msg)

    if PROP_IDS and proposition_id not in PROP_IDS:
        refuse("unknown proposition_id")
    q = (question or "").strip()
    if not q or len(q) > 600:
        refuse("question must be 1-600 characters")
    if not (start_s >= 0 and end_s > start_s):
        refuse("need 0 <= start_s < end_s")
    if end_s - start_s > MAX_CLIP_S + 1e-6:
        refuse(f"range too long: at most {MAX_CLIP_S:g} seconds per call")
    if end_s - start_s < 0.5:
        refuse("range too short: at least 0.5 seconds")
    dur = _duration()
    if start_s >= dur:
        refuse(f"start_s is beyond the end of the film ({dur:.1f} s)")
    end_s = min(end_s, dur)
    if _counts.get(proposition_id, 0) >= MAX_PER_PROP:
        refuse(f"call limit reached for this proposition ({MAX_PER_PROP})")
    if _total >= MAX_TOTAL:
        refuse(f"total call limit reached ({MAX_TOTAL})")
    _counts[proposition_id] = _counts.get(proposition_id, 0) + 1
    _total += 1
    try:
        with tempfile.TemporaryDirectory() as td:
            clip = Path(td) / "clip.mp4"
            _cut(start_s, end_s, clip)
            size = clip.stat().st_size
            text, usage = _ask(q, start_s, end_s, clip)
    except Exception as e:
        _log({**base, "status": "error", "reason": str(e)[:200], "latency_s": round(time.time() - t0, 2),
              "warning": _last.get("warning"), "rate_headers": _last.get("headers") or None})
        raise ValueError("video_look failed: " + str(e)[:150])
    text = text[:MAX_OUT]
    frames = _frames_in_range(start_s, end_s)
    left = MAX_PER_PROP - _counts[proposition_id]
    _log({**base, "status": "ok", "usage": {"prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens")},
          "clip_bytes": size, "latency_s": round(time.time() - t0, 2), "rate_headers": _last.get("headers") or None,
          "warning": _last.get("warning"), "summary": text[:160].replace("\n", " ")})
    head = (f"[video_look call_id={call_id}; clip = film seconds {start_s:.1f}-{end_s:.1f}; the [t=..] stamps below are seconds from the clip start, "
            f"add {start_s:.1f} for film time]")
    tail = (f"\nframes_in_range (read at least one yourself before relying on this): {frames}" if frames else "") + \
           f"\ncalls_left_for_this_proposition: {left}"
    return head + "\n" + text + tail


if __name__ == "__main__":
    mcp.run()
