r"""Cross-process slot pool (lock files), used to limit how many real video tasks are in flight across all runs and windows.

Directory $UVAH_ROOT\shared\runtime\video_slots\ holds slot0.lock ... slot<N-1>.lock; a file exists while its owner holds the slot and contains
{"pid", "t"}. A slot whose owner process is dead, or older than `stale_s`, is reclaimed. Callers wait with a bounded wait."""
from __future__ import annotations

import json
import os
import random
import threading
import time
from pathlib import Path

from .common import SHARED_RUNTIME
from .osutil import pid_alive  # noqa: F401  (also imported from here by other modules)


_NS_LOCK = threading.Lock()
_LAST_NS = [0]


def _unique_ns() -> int:
    """time_ns() that never repeats inside this process (the Windows clock is coarse: two threads could get the same ticket name,
    and one ticket file would then serve both, so the second waiter would never be the oldest)."""
    with _NS_LOCK:
        ns = max(time.time_ns(), _LAST_NS[0] + 1)
        _LAST_NS[0] = ns
        return ns


class SlotTimeout(Exception):
    pass


class SlotPool:
    def __init__(self, directory, n: int, stale_s: float = 1800.0):
        self.dir, self.n, self.stale_s = Path(directory), int(n), stale_s

    def _try(self, k: int):
        p = self.dir / f"slot{k}.lock"
        try:
            fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_RDWR)
        except (FileExistsError, PermissionError):
            try:
                owner = json.loads(p.read_text(encoding="utf-8") or "{}")
                if (not pid_alive(int(owner.get("pid", 0)))) or (time.time() - float(owner.get("t", 0)) > self.stale_s):
                    p.unlink()
            except (OSError, ValueError):
                pass
            return None
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps({"pid": os.getpid(), "t": time.time()}))
        return p

    def _tickets(self):
        out = []
        for p in self.dir.glob("ticket_*"):
            try:
                _, ns, pid = p.name.split("_")
                out.append((int(ns), int(pid), p))
            except ValueError:
                continue
        out.sort()
        return out

    def _live_tickets(self):
        live = []
        for ns, pid, p in self._tickets():
            if (not pid_alive(pid)) or (time.time_ns() - ns) / 1e9 > self.stale_s:
                try:
                    p.unlink()
                except OSError:
                    pass
            else:
                live.append((ns, pid, p))
        return live

    def acquire(self, max_wait_s: float):
        """Returns (handle, waited_s). Raises SlotTimeout after max_wait_s. First come, first served: a waiter writes a ticket
        file `ticket_<unix ns>_<pid>` and only the oldest live ticket may take a free slot (tickets of dead processes are removed)."""
        self.dir.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        mine = self.dir / f"ticket_{_unique_ns():020d}_{os.getpid()}"
        mine.write_text("", encoding="utf-8")
        try:
            while True:
                live = self._live_tickets()
                if live and live[0][2] == mine:
                    for k in range(self.n):
                        p = self._try(k)
                        if p is not None:
                            return p, time.time() - t0
                if time.time() - t0 > max_wait_s:
                    raise SlotTimeout(f"no free slot after {time.time() - t0:.0f} s")
                time.sleep(0.2)
        finally:
            try:
                mine.unlink()
            except OSError:
                pass

    @staticmethod
    def release(handle):
        if handle is None:
            return
        for _ in range(50):                      # Windows: a waiter reading the file blocks the delete for a moment; a kept file leaks the slot
            try:
                Path(handle).unlink()
                return
            except FileNotFoundError:
                return
            except OSError:
                time.sleep(0.05)

    def in_use(self) -> int:
        n = 0
        if self.dir.exists():
            for p in self.dir.glob("slot*.lock"):
                try:
                    if pid_alive(int(json.loads(p.read_text(encoding="utf-8") or "{}").get("pid", 0))):
                        n += 1
                except (OSError, ValueError):
                    pass
        return n


VIDEO_SLOTS_DIR = SHARED_RUNTIME / "video_slots"
VIDEO_SLOTS_MAX = int(os.environ.get("UVAH_VIDEO_SLOTS", "8"))      # max concurrent video calls
VIDEO_SLOT_WAIT_S = float(os.environ.get("UVAH_VIDEO_SLOT_WAIT_S", "900"))


def default_video_pool() -> SlotPool:
    return SlotPool(VIDEO_SLOTS_DIR, VIDEO_SLOTS_MAX, stale_s=1800.0)
