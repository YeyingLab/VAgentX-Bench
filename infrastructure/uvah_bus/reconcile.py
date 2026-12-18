r"""Reconcile a run that was cut off while generation calls were in flight.

A bus call reserves its estimated cost BEFORE it is sent and writes the ledger row AFTER it returns. If the process dies in between, the
reservation is in ledger_state.json (and in the task-level total) but there is no ledger row. This tool shows the gap and, once the user has
read the provider console, books the real number.

  python -m uvah_bus.reconcile --story-dir <dir>                       # show the gap, change nothing
  python -m uvah_bus.reconcile --story-dir <dir> --actual-usd 0.38     # book what the console says for the unrecorded calls

--actual-usd is the money the provider console charged for the calls that have no ledger row (console total in the time window minus
what the ledger already records for that provider). The ledger and trace stay untouched (their totals still match, so verify-run stays clean).
The booking goes to `adjustments.jsonl` in the story directory, the run's reserved total is corrected, and the task-level total
($UVAH_ROOT\shared\runtime\task_ledger.json, used for the cap) is corrected by (actual - gap)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .common import money, now
from .store import RunContext, RunStore, TaskLedger


def reconcile(story_dir, actual_usd=None, task_ledger: TaskLedger | None = None) -> dict:
    sd = Path(story_dir)
    store = RunStore(RunContext.from_env(sd))
    with store.lock:
        st = store._read()
        gap = money(st["reserved_usd"] - st["cum_usd"])
        done = st.get("adjusted_unrecorded_usd")
        rep = dict(story_dir=str(sd), recorded_cost_usd=st["cum_usd"], reserved_usd=st["reserved_usd"], unrecorded_reservations_usd=gap,
                   already_adjusted=done, calls_reserved=st["n_calls"], gen_calls=st.get("gen_calls", 0))
        if actual_usd is None:
            return dict(rep, changed=False)
        if done is not None:
            return dict(rep, changed=False, error="already adjusted; not applied twice")
        actual = money(actual_usd)
        st["reserved_usd"] = money(st["cum_usd"] + actual)
        st["adjusted_unrecorded_usd"] = actual
        store._write(st)
    tl = task_ledger or TaskLedger()
    tl.try_add(money(actual - gap), 1e9)                  # corrects the over- or under-count of the task-level total
    t, _ = now()
    with open(sd / "adjustments.jsonl", "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(dict(t=t, kind="unrecorded_in_flight_calls", reserved_gap_usd=gap, actual_usd=actual,
                                task_total_correction_usd=money(actual - gap), source="provider console read by the user")) + "\n")
    return dict(rep, changed=True, booked_actual_usd=actual, task_total_correction_usd=money(actual - gap), task_total_usd=tl.total())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--story-dir", required=True)
    ap.add_argument("--actual-usd", type=float, default=None)
    a = ap.parse_args()
    print(json.dumps(reconcile(a.story_dir, a.actual_usd), indent=1))


if __name__ == "__main__":
    main()
