"""Disk-space guard (refuses to start a run when the drive is nearly full).

* `check_start(run_dir)`: refuses to start a Bus when the drive of the run directory has less than UVAH_MIN_FREE_DISK_GB (default 20) free.
  Same exit as the memory guard (SystemExit, text starts with "Not starting") so waiting drivers retry.
* `low_during_run(run_dir)`: text for a DISK_LOW error when less than UVAH_RUN_MIN_FREE_DISK_GB (default 5) is free, else None.
  Checked before a generation call is sent (nothing reserved, nothing billed). A call already sent is never dropped for this reason.
* UVAH_FAKE_FREE_DISK_GB overrides the reading (tests, drills)."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

MIN_START_ENV, MIN_RUN_ENV, FAKE_ENV = "UVAH_MIN_FREE_DISK_GB", "UVAH_RUN_MIN_FREE_DISK_GB", "UVAH_FAKE_FREE_DISK_GB"


def _limit(env: str, default: float) -> float:
    try:
        return float(os.environ.get(env, default))
    except ValueError:
        return default


def free_gb(path) -> float:
    if os.environ.get(FAKE_ENV):
        return float(os.environ[FAKE_ENV])
    p = Path(path).resolve()
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free / 2 ** 30


def check_start(run_dir) -> None:
    need, free = _limit(MIN_START_ENV, 20.0), free_gb(run_dir)
    if free < need:
        raise SystemExit(f"Not starting: only {free:.1f} GB of disk is free and at least {need:g} GB is needed. "
                         "A full disk would cut the run short and corrupt files. Free some space and try again "
                         f"({MIN_START_ENV} changes the limit).")


def low_during_run(run_dir):
    need, free = _limit(MIN_RUN_ENV, 5.0), free_gb(run_dir)
    if free < need:
        return f"only {free:.1f} GB of disk is free and at least {need:g} GB is needed; nothing was sent"
    return None
