r"""First-come-first-served variant of the cross-process slot pool (PROPOSAL, not wired into the bus yet).

Same slot files as `slots.SlotPool`; the difference is how waiters are ordered: every waiter first creates a ticket file
`ticket_<unix ns>_<pid>` in the pool directory and only the OLDEST live ticket may take a free slot. A ticket is removed when its owner gets a slot,
times out or fails; tickets of dead processes (or older than `stale_s`) are removed by the next waiter. Drop-in: same constructor, `acquire`,
`release`, `in_use`."""
from __future__ import annotations

import os
import threading
import time

from .slots import SlotPool, SlotTimeout, _unique_ns
from .osutil import pid_alive


class FifoSlotPool(SlotPool):
    POLL_S = 0.2

    @staticmethod
    def release(handle):
        """Like SlotPool.release but retries: on Windows a waiter that is just reading the lock file blocks the delete (sharing violation),
        and a silently kept slot file stays 'alive' as long as its owner process lives (found by the 4-process test; the bus calls
        `SlotPool.release(slot)`, so the merge must change that function too)."""
        if handle is None:
            return
        for _ in range(50):
            try:
                os.unlink(str(handle))
                return
            except FileNotFoundError:
                return
            except OSError:
                time.sleep(0.05)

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
        self.dir.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        mine = self.dir / f"ticket_{_unique_ns():020d}_{os.getpid()}"
        mine.write_text("", encoding="utf-8")
        try:
            while True:
                live = self._live_tickets()
                if live and live[0][2] == mine:                      # my turn: only the oldest ticket tries the slots
                    for k in range(self.n):
                        p = self._try(k)
                        if p is not None:
                            return p, time.time() - t0
                if time.time() - t0 > max_wait_s:
                    raise SlotTimeout(f"no free slot after {time.time() - t0:.0f} s")
                time.sleep(self.POLL_S)
        finally:
            try:
                mine.unlink()
            except OSError:
                pass
