"""Shared helpers: hashing, time, cross-process file lock, error codes."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

TRACE_SCHEMA = "uvah.trace/0.1"
LEDGER_SCHEMA = "uvah.ledger/0.1"
TRACE_TYPES = ("plan", "gen_image", "gen_video", "view", "check", "redo", "claim", "submit")
STATUSES = ("ok", "error", "blocked")
BUS_ERROR_CODES = ("BUDGET_EXCEEDED", "SHOT_CAP_EXCEEDED", "MISSING_FIRST_FRAME", "MISSING_API_KEY", "INVALID_ARGUMENT",
                   "FILE_NOT_FOUND", "CONTENT_BLOCKED", "RATE_LIMITED", "BACKEND_TIMEOUT", "BACKEND_ERROR",
                   "OUTPUT_INVALID", "RETRY_LIMIT", "INTERNAL_ERROR",
                   "UNSUPPORTED_SIZE", "REFERENCES_NOT_SUPPORTED", "GENERATION_CAP_EXCEEDED", "UNSUPPORTED_DURATION", "VIDEO_QUEUE_TIMEOUT", "PROVIDER_TIMEOUT", "PROVIDER_ERROR", "DISK_LOW", "OUTPUT_EXISTS",
                   "MISSING_REFERENCES")
SHIM_ERROR_CODES = ("LLM_RATE_LIMITED", "LLM_TIMEOUT", "LLM_UNAVAILABLE", "LLM_JSON_INVALID", "LLM_IMAGE_UNSUPPORTED",
                    "LLM_TOOLS_UNSUPPORTED", "LLM_INVALID_ARGUMENT", "LLM_INTERNAL_ERROR", "LLM_OUTPUT_TRUNCATED")
ALL_ERROR_CODES = BUS_ERROR_CODES + SHIM_ERROR_CODES

HARD_TASK_CAP_USD = 1400.0      # hard upper bound for any single task cap

def uvah_root() -> Path:
    """Root of the experiment tree: the absolute path in `UVAH_ROOT`. There is no default; a missing value is an error."""
    value = os.environ.get("UVAH_ROOT", "").strip()
    if not value or not os.path.isabs(value) or Path(value).parent == Path(value):
        sys.stderr.write("Blocked: UVAH_ROOT must be set to an absolute workspace folder (not a drive or filesystem root).\n")
        raise SystemExit(2)          # exit code 2 makes a pre-tool-use hook block the call
    return Path(value)


def _default_runtime() -> Path:
    return uvah_root() / "shared" / "runtime"


uvah_root()                          # checked at import, also when UVAH_SHARED_RUNTIME is set
SHARED_RUNTIME = Path(os.environ.get("UVAH_SHARED_RUNTIME") or _default_runtime())
COST_UNITS = ("usd", "gpu_second")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_str(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def now() -> tuple[str, float]:
    t = time.time()
    dt = datetime.fromtimestamp(t, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z", round(t, 3)


def new_call_id() -> str:
    return uuid.uuid4().hex[:12]


def money(x: float) -> float:
    return round(float(x), 6)


def canon(o) -> str:
    return json.dumps(o, sort_keys=True, ensure_ascii=True, default=str)


def rel(path: Path, base: Path) -> str:
    return Path(os.path.relpath(path, base)).as_posix()


class FileLock:
    """Cross-process mutex. On POSIX (Linux servers) it is an `fcntl.flock` on a persistent lock file: the kernel drops the lock when
    the holder dies, so there is nothing to clean up. Elsewhere (Windows development machines) it is an O_EXCL lock file; stale lock
    files are removed, and a lock file that is being deleted raises PermissionError on open, which is treated as busy and retried.
    Either way, the same lock object type guards trace.jsonl and ledger.jsonl together (one critical section per store)."""

    def __init__(self, path, timeout: float = 60.0, stale: float = 20.0):
        self.path, self.timeout, self.stale = str(path), timeout, stale
        self._fd = None
        self._tlock = threading.Lock()      # threads of one process share this object; flock then orders the processes

    def _enter_posix(self):
        import fcntl
        t0 = time.time()
        if not self._tlock.acquire(timeout=self.timeout):
            raise TimeoutError(f"timed out waiting for lock {os.path.basename(self.path)}")
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o644)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fd = fd
                return self
            except OSError:
                if time.time() - t0 > self.timeout:
                    os.close(fd)
                    self._tlock.release()
                    raise TimeoutError(f"timed out waiting for lock {os.path.basename(self.path)}")
                time.sleep(0.01)

    def __enter__(self):
        if os.name != "nt":
            return self._enter_posix()
        t0 = time.time()
        while True:
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR))
                return self
            except (FileExistsError, PermissionError):
                try:
                    if time.time() - os.path.getmtime(self.path) > self.stale:
                        os.remove(self.path)
                        continue
                except OSError:
                    pass
                if time.time() - t0 > self.timeout:
                    raise TimeoutError(f"timed out waiting for lock {os.path.basename(self.path)}")
                time.sleep(0.01)

    def __exit__(self, *a):
        if self._fd is not None:
            import fcntl
            fd, self._fd = self._fd, None
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
                self._tlock.release()
            return
        try:
            os.remove(self.path)
        except OSError:
            pass


class BackendError(Exception):
    """Raised by a backend adapter. `code` is a bus error code; `billed` says whether the provider charged."""

    def __init__(self, code: str, message: str = "", billed: bool | None = None, request_id: str | None = None):
        assert code in BUS_ERROR_CODES, code
        super().__init__(message)
        self.code, self.message, self.request_id = code, message[:300], request_id
        self.billed = {"CONTENT_BLOCKED": False, "RATE_LIMITED": False, "MISSING_API_KEY": False, "INVALID_ARGUMENT": False,
                       "FILE_NOT_FOUND": False, "INTERNAL_ERROR": False,
                       "UNSUPPORTED_SIZE": False, "REFERENCES_NOT_SUPPORTED": False, "GENERATION_CAP_EXCEEDED": False, "UNSUPPORTED_DURATION": False, "VIDEO_QUEUE_TIMEOUT": False, "OUTPUT_EXISTS": False, "MISSING_REFERENCES": False}.get(code, True) if billed is None else billed
