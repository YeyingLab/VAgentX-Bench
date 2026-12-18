"""LLM shim core: runs `claude -p` as a text-only, single-turn, tool-less question answerer.

Verified flags (claude 2.1.295): -p, --tools "", --no-session-persistence, --setting-sources "",
--disable-slash-commands, --strict-mcp-config, --system-prompt, --output-format json|stream-json,
--input-format stream-json (needed for image blocks; requires --output-format stream-json), --json-schema, --model.
"""
from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from uvah_bus.common import SHARED_RUNTIME, uvah_root   # noqa: E402  (UVAH_ROOT / UVAH_SHARED_RUNTIME aware)
SLOT_DIR = SHARED_RUNTIME / "shim_slots"
MAX_SLOTS = int(os.environ.get("UVAH_SHIM_SLOTS", "3"))
RUNS_ROOT = Path(os.environ.get("UVAH_RUNS_ROOT") or (uvah_root() / "runs"))
DEFAULT_TIMEOUT_S = 300
DEFAULT_MODEL = os.environ.get("UVAH_SHIM_MODEL", "sonnet")   # pinned so every condition uses the same model
MAX_IMAGES = 10
MAX_IMAGE_BYTES = 5 * 1024 * 1024
IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}

DEFAULT_SYSTEM = ("You answer one self-contained request in a single turn. You have no tools and no files. "
                  "Reply with the answer only, without preamble.")
JSON_SYSTEM_SUFFIX = (" The reply must be a single JSON value and nothing else: no markdown fences, no commentary.")

_RATE_RE = re.compile(r"rate.?limit|usage limit|limit reached|too many requests|overloaded|\b429\b|\b529\b", re.I)


@dataclass
class LLMResult:
    ok: bool = False
    text: str = ""
    json: object = None
    usage: dict = field(default_factory=lambda: {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0})
    usage_available: bool = False
    latency_s: float = 0.0
    queue_s: float = 0.0
    attempts: int = 0
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    call_id: str = ""
    model: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- slots (cross-process, at most MAX_SLOTS)
from uvah_bus.osutil import pid_alive as _pid_alive, kill_tree as _kill_tree_proc   # noqa: E402


class SlotLock:
    """Pool of MAX_SLOTS lock files. Waiting callers queue (poll); stale slots (dead owner or too old) are reclaimed."""

    def __init__(self, timeout_s: float = 3600.0):
        self.timeout_s = timeout_s
        self.path: Optional[Path] = None

    def _try(self, k: int) -> bool:
        p = SLOT_DIR / f"slot{k}.lock"
        try:
            fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_RDWR)
        except (FileExistsError, PermissionError):
            try:
                owner = json.loads(p.read_text(encoding="utf-8") or "{}")
                stale = (not _pid_alive(int(owner.get("pid", 0)))) or (time.time() - float(owner.get("t", 0)) > DEFAULT_TIMEOUT_S + 600)
                if stale:
                    p.unlink()
            except (OSError, ValueError):
                pass
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps({"pid": os.getpid(), "t": time.time()}))
        self.path = p
        return True

    def acquire(self) -> float:
        SLOT_DIR.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        order = list(range(MAX_SLOTS))
        while True:
            random.shuffle(order)
            for k in order:
                if self._try(k):
                    return time.time() - t0
            if time.time() - t0 > self.timeout_s:
                raise TimeoutError("shim slot wait exceeded")
            time.sleep(0.2 + random.random() * 0.3)

    def release(self):
        if self.path is not None:
            try:
                self.path.unlink()
            except OSError:
                pass
            self.path = None


def slots_in_use() -> int:
    if not SLOT_DIR.exists():
        return 0
    n = 0
    for p in SLOT_DIR.glob("slot*.lock"):
        try:
            owner = json.loads(p.read_text(encoding="utf-8") or "{}")
            if _pid_alive(int(owner.get("pid", 0))):
                n += 1
        except (OSError, ValueError):
            pass
    return n


# ---------------------------------------------------------------- helpers
def _window() -> str:
    return os.environ.get("UVAH_WINDOW", "main")


def _usage_log_path() -> Path:
    d = os.environ.get("UVAH_RUN_DIR")
    base = Path(d) if d else RUNS_ROOT / _window()
    base.mkdir(parents=True, exist_ok=True)
    return base / "llm_usage.jsonl"


_log_lock = threading.Lock()


def _log_usage(row: dict):
    with _log_lock:
        with open(_usage_log_path(), "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(row, ensure_ascii=True) + "\n")


def _clean_env(max_tokens: int) -> dict:
    """Environment for the child: no API keys or secrets, no API-key billing (subscription login is used)."""
    env = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if k == "CLAUDE_CODE_OAUTH_TOKEN":
            env[k] = v
            continue
        if ku.startswith("CLAUDE_CODE_") or ku in ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT"):
            continue                                    # never inherit the parent session's wiring
        if any(s in ku for s in ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")):
            continue
        env[k] = v
    env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(max_tokens)
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    env["DISABLE_TELEMETRY"] = "1"
    return env


def _kill_tree(proc: subprocess.Popen):
    try:
        _kill_tree_proc(proc)
    except Exception:
        pass


def _strip_fences(s: str) -> str:
    s = s.strip()
    m = re.match(r"^```[a-zA-Z0-9_-]*\s*\n(.*?)\n?```\s*$", s, re.S)
    if m:
        return m.group(1).strip()
    return s


def parse_json_text(s: str):
    """Parse JSON from model text: strip fences; if that fails, take the outermost {...} or [...] span."""
    t = _strip_fences(s)
    try:
        return json.loads(t)
    except ValueError:
        pass
    for o, c in (("{", "}"), ("[", "]")):
        i, j = t.find(o), t.rfind(c)
        if i != -1 and j > i:
            try:
                return json.loads(t[i:j + 1])
            except ValueError:
                continue
    raise ValueError("no JSON value found in model output")


def _validate(obj, schema: Optional[dict]) -> Optional[str]:
    if schema is None:
        return None
    import jsonschema
    try:
        jsonschema.validate(obj, schema)
        return None
    except jsonschema.ValidationError as e:
        return f"{e.message} (at {'/'.join(str(x) for x in e.absolute_path) or '<root>'})"


def _usage_from(u: dict) -> dict:
    return {"input": int(u.get("input_tokens", 0) or 0), "output": int(u.get("output_tokens", 0) or 0),
            "cache_read": int(u.get("cache_read_input_tokens", 0) or 0),
            "cache_write": int(u.get("cache_creation_input_tokens", 0) or 0)}


def _image_block(path: str) -> dict:
    p = Path(path)
    if str(path).lower().startswith(("http://", "https://")):
        raise ValueError("remote image URLs are not supported")
    if not p.is_file():
        raise ValueError(f"image not found: {p.name}")
    mime = IMAGE_MIME.get(p.suffix.lower())
    if mime is None:
        raise ValueError(f"unsupported image format: {p.suffix}")
    data = p.read_bytes()
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f"image larger than {MAX_IMAGE_BYTES} bytes: {p.name}")
    return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(data).decode()}}


# ---------------------------------------------------------------- one CLI invocation
def _run_cli(prompt: str, images: list, schema: Optional[dict], max_tokens: int, system: Optional[str],
             model: Optional[str], timeout_s: float, want_json: bool, cwd: Path) -> dict:
    """Return {ok, text, structured, usage, usage_available, model, error_code, error_message, rate_info}."""
    exe = shutil.which("claude")
    if not exe:
        return dict(ok=False, error_code="LLM_UNAVAILABLE", error_message="claude CLI not found on PATH")
    sys_prompt = (system or DEFAULT_SYSTEM) + (JSON_SYSTEM_SUFFIX if want_json else "")
    cmd = [exe, "-p", "--tools", "", "--no-session-persistence", "--setting-sources", "",
           "--disable-slash-commands", "--strict-mcp-config", "--system-prompt", sys_prompt]
    model = model or DEFAULT_MODEL
    if model:
        cmd += ["--model", model]
    if schema is not None:
        cmd += ["--json-schema", json.dumps(schema)]
    if images:
        cmd += ["--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
        blocks = [_image_block(p) for p in images] + [{"type": "text", "text": prompt}]
        stdin = json.dumps({"type": "user", "message": {"role": "user", "content": blocks}}) + "\n"
    else:
        cmd += ["--output-format", "json"]
        stdin = prompt
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(cwd),
                                env=_clean_env(max_tokens), text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        return dict(ok=False, error_code="LLM_UNAVAILABLE", error_message=f"cannot start claude CLI: {type(e).__name__}")
    try:
        out, err = proc.communicate(stdin, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            proc.communicate(timeout=10)
        except Exception:
            pass
        return dict(ok=False, error_code="LLM_TIMEOUT", error_message=f"call exceeded {int(timeout_s)} s")

    result = None
    rate_info = None
    if images:
        for line in out.splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") == "result":
                result = d
            elif d.get("type") == "rate_limit_event":
                rate_info = d.get("rate_limit_info")
    else:
        try:
            result = json.loads(out)
        except ValueError:
            result = None
    if result is None:
        blob = (out + " " + err)[:400]
        if _RATE_RE.search(blob):
            return dict(ok=False, error_code="LLM_RATE_LIMITED", error_message="rate or usage limit reported by the CLI")
        return dict(ok=False, error_code="LLM_UNAVAILABLE",
                    error_message=f"CLI exited with code {proc.returncode} and no parsable result")
    text = result.get("result") or ""
    info = dict(text=text, structured=result.get("structured_output"), usage=_usage_from(result.get("usage") or {}),
                usage_available=bool(result.get("usage")), rate_info=rate_info,
                model=max((result.get("modelUsage") or {"": {}}).items(),
                         key=lambda kv: kv[1].get("outputTokens", 0) if isinstance(kv[1], dict) else 0)[0] or (model or ""))
    if result.get("is_error") and "output token maximum" in text:
        return dict(info, ok=False, error_code="LLM_OUTPUT_TRUNCATED",
                    error_message=f"reply exceeded the max_tokens limit of {max_tokens}")
    if result.get("is_error"):
        blob = f"{text} {result.get('api_error_status')} {result.get('subtype')}"
        code = "LLM_RATE_LIMITED" if (_RATE_RE.search(blob) or result.get("api_error_status") in (429, 529)) else "LLM_UNAVAILABLE"
        return dict(info, ok=False, error_code=code, error_message=re.sub(r"\s+", " ", text)[:300] or "CLI reported an error")
    return dict(info, ok=True)


# ---------------------------------------------------------------- public function
def llm(prompt: str, images: Optional[list] = None, json_schema: Optional[dict] = None, max_tokens: int = 4096,
        system: Optional[str] = None, model: Optional[str] = None, tag: Optional[str] = None, retries: int = 2,
        json_mode: bool = False, timeout_s: float = DEFAULT_TIMEOUT_S) -> LLMResult:
    """Single-turn, tool-less call. `json_mode=True` asks for JSON without a schema (used by the HTTP server)."""
    images = list(images or [])
    call_id = uuid.uuid4().hex[:12]
    res = LLMResult(call_id=call_id)
    t_start = time.time()
    prompt_sha = hashlib.sha256((prompt or "").encode("utf-8")).hexdigest()
    totals = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
    any_usage = False

    def finish() -> LLMResult:
        res.latency_s = round(time.time() - t_start, 3)
        res.queue_s = round(res.queue_s, 3)
        res.usage = totals
        res.usage_available = any_usage
        _log_usage(dict(t=time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + "Z", call_id=call_id, tag=tag, model=res.model,
                        usage=totals, usage_available=any_usage, latency_s=res.latency_s, queue_s=res.queue_s,
                        attempts=res.attempts, error_code=res.error_code, prompt_sha256=prompt_sha, n_images=len(images)))
        return res

    if not isinstance(prompt, str) or not prompt.strip():
        res.error_code, res.error_message = "LLM_INVALID_ARGUMENT", "prompt must be a non-empty string"
        return finish()
    if max_tokens < 1 or retries < 0:
        res.error_code, res.error_message = "LLM_INVALID_ARGUMENT", "max_tokens must be >= 1 and retries >= 0"
        return finish()
    if len(images) > MAX_IMAGES:
        res.error_code, res.error_message = "LLM_IMAGE_UNSUPPORTED", f"at most {MAX_IMAGES} images"
        return finish()
    for p in images:                                   # validate early so a bad image never takes a slot
        try:
            _image_block(p)
        except ValueError as e:
            res.error_code, res.error_message = "LLM_IMAGE_UNSUPPORTED", str(e)[:300]
            return finish()

    want_json = json_schema is not None or json_mode
    cur_prompt = prompt
    json_retry_used = False
    backoff = 5.0
    rate_tries = 0
    while True:
        cwd = RUNS_ROOT / _window() / "_shim_cwd" / uuid.uuid4().hex[:12]
        cwd.mkdir(parents=True, exist_ok=True)
        slot = SlotLock()
        try:
            res.queue_s += slot.acquire()
            res.attempts += 1
            r = _run_cli(cur_prompt, images, json_schema, max_tokens, system, model, timeout_s, want_json, cwd)
        except TimeoutError:
            r = dict(ok=False, error_code="LLM_TIMEOUT", error_message="timed out waiting for a shim slot")
        finally:
            slot.release()
            shutil.rmtree(cwd, ignore_errors=True)
        if r.get("usage_available"):
            any_usage = True
            for k in totals:
                totals[k] += r["usage"][k]
        res.model = r.get("model") or res.model
        if not r["ok"]:
            if r["error_code"] == "LLM_RATE_LIMITED" and rate_tries < retries:
                rate_tries += 1
                time.sleep(min(120.0, backoff) * (0.75 + 0.5 * random.random()))
                backoff *= 2
                continue
            res.error_code, res.error_message = r["error_code"], r.get("error_message")
            return finish()
        res.text = r["text"]
        if not want_json:
            res.ok = True
            return finish()
        # JSON handling
        obj, perr = None, None
        try:
            obj = r["structured"] if r.get("structured") is not None else parse_json_text(r["text"])
            if r.get("structured") is not None and not res.text:
                res.text = json.dumps(obj)
            perr = _validate(obj, json_schema)
        except ValueError as e:
            perr = str(e)
        if perr is None:
            res.json, res.ok = obj, True
            return finish()
        if not json_retry_used:
            json_retry_used = True
            cur_prompt = (prompt + "\n\nYour previous reply was rejected: " + perr[:300] +
                          "\nReply again with only the corrected JSON value.")
            continue
        res.error_code, res.error_message = "LLM_JSON_INVALID", ("JSON failed validation after retry: " + perr)[:300]
        return finish()
