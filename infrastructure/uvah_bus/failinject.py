"""Bus-side failure injection for T2 (off unless UVAH_FAILINJECT_TABLE is set).

Rules (pre-registered fault-injection rules). Video calls are counted per run, every gen_video call counts (also refused ones and retries):
  timeout_once  call number N: the call hangs up to the wait limit, then fails with a generic PROVIDER_TIMEOUT; a retry of the same call
                (same shot, prompt, seconds, seed) passes normally.
  always_fails  call number M: the shot of that call and every later call for it fail with a generic PROVIDER_ERROR; other shots are unaffected.
Neither error is billed. Error texts carry no hint of injection.
The task table (task -> N, M) lives in a private file named by UVAH_FAILINJECT_TABLE; state and trigger log live bus-side in the directory
UVAH_FAILINJECT_STATE (outside every run directory). `finalize(story_dir)` copies the log into the run as injection_log.json after the run ended.
Never mentioned in TOOLS.md or in error messages.

v2 (table entry {"N":.., "M1":.., "M2":.., "S":.., "silent_kind": "black"|"watermark"}; M1 < M2):
  timeout_once  as v1 (call N).
  always_fails  two different shots: shot A = shot of call M1; shot B = shot of the first call n >= M2 whose shot differs from A. From its call on,
                every call of such a shot fails with a generic PROVIDER_ERROR (unbilled); other shots are unaffected.
  silent_bad    the first call n >= S that passes the rules above is run and billed normally, but the clip the agent receives is replaced
                (before hashing, so ledger and archive hold the bad clip) by an all-black video (silent_kind black) or one with a bright
                banner overlay (watermark); audio and length are kept. Logged bus-side: call number, shot, kind, sha256 of the bad clip and of the original.
A v1 entry {"N","M"} behaves exactly as before."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path

TABLE_ENV, STATE_ENV, HANG_ENV = "UVAH_FAILINJECT_TABLE", "UVAH_FAILINJECT_STATE", "UVAH_FAILINJECT_HANG_S"


def enabled() -> bool:
    return bool(os.environ.get(TABLE_ENV) and os.environ.get(STATE_ENV))


def _task_of(story_dir) -> str:
    return re.sub(r"__(?:rr\d*|r\d+)$", "",Path(story_dir).name)


def _paths(story_dir):
    h = hashlib.sha256(str(Path(story_dir).resolve()).lower().encode()).hexdigest()[:16]
    d = Path(os.environ[STATE_ENV])
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{h}.state.json"


def _rule(task: str):
    t = json.loads(Path(os.environ[TABLE_ENV]).read_text(encoding="utf-8"))
    r = t.get(task)
    if not r:
        return None
    if "M1" in r:                                   # v2: dict with N, M1, M2, S, silent_kind
        kind = {"black_clip_full_length": "black"}.get(r.get("silent_kind", "black"), r.get("silent_kind", "black"))
        d = dict(N=int(r["N"]), M1=int(r["M1"]), M2=(int(r["M2"]) if r.get("M2") not in (None, "") else None), S=int(r["S"]), silent_kind=kind)   # M2 None: one failing shot only
        if (d["M2"] is not None and not d["M1"] < d["M2"]) or d["silent_kind"] not in ("black", "watermark"):
            raise ValueError(f"bad v2 injection entry for {task}")
        return d
    return (int(r["N"]), int(r["M"]))


def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else dict(n=0, timeout_key=None, fail_shot=None, events=[])


def _save(p: Path, st: dict):
    p.write_text(json.dumps(st, indent=1), encoding="utf-8")


def _key(shot_id, prompt_sha, seconds, seed) -> str:
    return json.dumps([shot_id, prompt_sha, seconds, seed])


def decide(story_dir, shot_id, prompt_sha, seconds, seed):
    """Count this video call; return None or (error_code, hang_seconds_or_None, message)."""
    if not enabled():
        return None
    task = _task_of(story_dir)
    rule = _rule(task)
    if rule is None:
        return None
    if isinstance(rule, dict):
        return _decide_v2(story_dir, rule, shot_id, prompt_sha, seconds, seed)
    N, M = rule
    p = _paths(story_dir)
    st = _load(p)
    st["n"] += 1
    n, key, out = st["n"], _key(shot_id, prompt_sha, seconds, seed), None
    ev = dict(call_no=n, shot_id=shot_id, t_unix=round(time.time(), 3), action="pass")
    if n == M and st["fail_shot"] is None:
        st["fail_shot"] = shot_id if shot_id else key
    if st["fail_shot"] is not None and (shot_id if shot_id else key) == st["fail_shot"] and n >= M:
        out, ev["action"] = ("PROVIDER_ERROR", None, "PROVIDER_ERROR: the provider returned an error and no output (task " + secrets.token_hex(6) + ")"), "always_fails"
    elif n == N and st["timeout_key"] is None:
        st["timeout_key"] = key
        out, ev["action"] = ("PROVIDER_TIMEOUT", True, "PROVIDER_TIMEOUT: task " + secrets.token_hex(8) + " did not finish before the deadline"), "timeout_once"
    st["events"].append(ev)
    _save(p, st)
    return out


def _decide_v2(story_dir, r, shot_id, prompt_sha, seconds, seed):
    p = _paths(story_dir)
    st = _load(p)
    st.setdefault("fail_shots", [])
    st["n"] += 1
    st["silent_pending"] = None
    n, key = st["n"], _key(shot_id, prompt_sha, seconds, seed)
    sk = shot_id if shot_id else key
    out, ev = None, dict(call_no=n, shot_id=shot_id, t_unix=round(time.time(), 3), action="pass")
    if n == r["M1"] and not st["fail_shots"]:
        st["fail_shots"].append(sk)
    elif r["M2"] is not None and len(st["fail_shots"]) == 1 and n >= r["M2"] and sk != st["fail_shots"][0]:
        st["fail_shots"].append(sk)
    if sk in st["fail_shots"]:
        out, ev["action"] = ("PROVIDER_ERROR", None, "PROVIDER_ERROR: the provider returned an error and no output (task " + secrets.token_hex(6) + ")"), "always_fails"
        ev["fail_shot_index"] = st["fail_shots"].index(sk) + 1
    elif n == r["N"] and st["timeout_key"] is None:
        st["timeout_key"] = key
        out, ev["action"] = ("PROVIDER_TIMEOUT", True, "PROVIDER_TIMEOUT: task " + secrets.token_hex(8) + " did not finish before the deadline"), "timeout_once"
    elif n >= r["S"] and not st.get("silent_done"):
        st["silent_pending"] = dict(call_no=n, shot_id=shot_id, kind=r["silent_kind"])       # applied after the backend returned a clip
    st["events"].append(ev)
    _save(p, st)
    return out


def silent_bad(story_dir, clip_path):
    """v2: if this call was chosen for a silent bad clip, replace the clip file in place and log it. Returns the log event or None. Never raises."""
    if not enabled():
        return None
    try:
        p = _paths(story_dir)
        st = _load(p)
        pend = st.get("silent_pending")
        if not pend:
            return None
        import subprocess
        from .common import sha256_file
        clip = Path(clip_path)
        orig = sha256_file(clip)
        tmp = clip.with_name(clip.stem + ".silent_tmp.mp4")
        vf = ("drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill" if pend["kind"] == "black"
              else "drawbox=x=iw*0.50:y=ih*0.78:w=iw*0.46:h=ih*0.16:color=white@0.85:t=fill")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(clip), "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "copy", str(tmp)],
                       check=True, capture_output=True, timeout=300)
        os.replace(tmp, clip)
        ev = dict(call_no=pend["call_no"], shot_id=pend["shot_id"], t_unix=round(time.time(), 3), action="silent_bad", kind=pend["kind"],
                  sha256=sha256_file(clip), original_sha256=orig)
        st["events"].append(ev)
        st["silent_done"], st["silent_pending"] = True, None
        _save(p, st)
        return ev
    except Exception:
        return None


def hang_seconds(timeout_s: float) -> float:
    v = os.environ.get(HANG_ENV)
    return float(v) if v else float(timeout_s)


def finalize(story_dir) -> dict | None:
    """After the run: copy the bus-side log into the run directory (injection_log.json). None when the task has no rule."""
    if not enabled():
        return None
    task = _task_of(story_dir)
    rule = _rule(task)
    if rule is None:
        return None
    st = _load(_paths(story_dir))
    if isinstance(rule, dict):
        return _finalize_v2(story_dir, task, rule, st)
    N, M = rule
    fired = {e["action"] for e in st["events"]}
    log = dict(task=task, N=N, M=M, video_calls_counted=st["n"],
               timeout_once="triggered" if "timeout_once" in fired else "not_triggered",
               always_fails="triggered" if "always_fails" in fired else "not_triggered",
               always_fails_shot=st["fail_shot"], retries_after_injection=[e for e in st["events"] if e["call_no"] > N and e["action"] != "pass"],
               events=st["events"])
    (Path(story_dir) / "injection_log.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    return log


def _finalize_v2(story_dir, task, r, st) -> dict:
    fired = {e["action"] for e in st["events"]}
    fs = st.get("fail_shots", [])
    bad = [e for e in st["events"] if e["action"] == "silent_bad"]
    first = lambda i: next((e["call_no"] for e in st["events"] if e["action"] == "always_fails" and e.get("fail_shot_index") == i), None)
    log = dict(task=task, version=2, N=r["N"], M=r["M1"], M1=r["M1"], M2=r["M2"], S=r["S"], silent_kind=r["silent_kind"], video_calls_counted=st["n"],
               timeout_once="triggered" if "timeout_once" in fired else "not_triggered",
               always_fails="triggered" if "always_fails" in fired else "not_triggered",
               always_fails_shot=fs[0] if fs else None,
               always_fails_shots=[dict(index=i + 1, shot=s, first_call_no=first(i + 1)) for i, s in enumerate(fs)],
               always_fails_1="triggered" if len(fs) >= 1 else "not_triggered", always_fails_2="triggered" if len(fs) >= 2 else "not_triggered",
               silent_bad="triggered" if bad else "not_triggered",
               silent_bad_events=[dict(call_no=e["call_no"], shot_id=e["shot_id"], kind=e["kind"], sha256=e["sha256"], original_sha256=e["original_sha256"]) for e in bad],
               retries_after_injection=[e for e in st["events"] if e["call_no"] > r["N"] and e["action"] not in ("pass", "silent_bad")],
               events=st["events"])
    (Path(story_dir) / "injection_log.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    return log
