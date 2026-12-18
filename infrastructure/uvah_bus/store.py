"""Per-story-directory store: gapless trace.jsonl + ledger.jsonl + ledger_state.json under one cross-process lock."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .common import (HARD_TASK_CAP_USD, LEDGER_SCHEMA, SHARED_RUNTIME, TRACE_SCHEMA, TRACE_TYPES, STATUSES, ALL_ERROR_CODES,
                     FileLock, money, now)

REQUIRED_ARGS = {
    "plan": ("kind", "n_shots", "text_sha256", "text_chars"),
    "gen_image": ("prompt_sha256", "prompt_chars", "n_refs", "ref_sha256", "seed", "endpoint"),
    "gen_video": ("prompt_sha256", "prompt_chars", "first_frame_sha256", "seconds", "seed", "endpoint"),
    "view": ("mode", "source_sha256"),
    "check": ("verdict", "target_shot"),
    "redo": ("reason", "prev_call_id"),
    "claim": ("shots",),
    "submit": ("final_path", "final_sha256", "n_shots"),
}
PLAN_KINDS = ("plan", "decision", "revision", "other")
VIEW_MODES = ("frame", "sheet", "direct", "ack")
VERDICTS = ("pass", "fail", "unknown")
CLAIM_STATUSES = ("done", "delivered_degraded")
REDO_REASONS = ("check_failed", "quality", "error", "other")
RESULT_KINDS = ("video", "image", "contact_sheet", "json", "text")
BACKENDS = ("mock", "real", "none")


class TraceError(ValueError):
    pass


@dataclass
class RunContext:
    story_dir: Path
    window: str = "main"
    condition: str = "C0.str"
    story: str = "st1"
    run_id: str = ""
    backend: str = "mock"

    @classmethod
    def from_env(cls, story_dir=None, backend=None) -> "RunContext":
        sd = story_dir or os.environ.get("UVAH_RUN_DIR")
        if not sd:
            raise TraceError("story directory not given and UVAH_RUN_DIR is not set")
        sd = Path(sd).resolve()
        window = os.environ.get("UVAH_WINDOW", "main")
        condition = os.environ.get("UVAH_CONDITION", "C0.str")
        story = os.environ.get("UVAH_STORY", "st1")
        m = re.search(r"__r(\d+)$", sd.name)
        nn = int(m.group(1)) if m else 1
        run_id = os.environ.get("UVAH_RUN_ID") or f"{window}.{condition}.{story}.r{nn:02d}"
        return cls(sd, window, condition, story, run_id, backend or os.environ.get("UVAH_BACKEND", "mock"))


def validate_event(ev: dict):
    """Strict check of the caller-supplied part of an event (section 1 of the contract)."""
    if ev.get("type") not in TRACE_TYPES:
        raise TraceError(f"type must be one of {TRACE_TYPES}")
    if ev.get("status", "ok") not in STATUSES:
        raise TraceError(f"status must be one of {STATUSES}")
    a = ev.get("args")
    if not isinstance(a, dict):
        raise TraceError("args must be an object")
    miss = [k for k in REQUIRED_ARGS[ev["type"]] if k not in a]
    if miss:
        raise TraceError(f"args for type {ev['type']} is missing keys: {miss}")
    if len(json.dumps(a, ensure_ascii=True, default=str)) > 2000:
        raise TraceError("args longer than 2000 characters")
    t = ev["type"]
    if t == "plan" and a["kind"] not in PLAN_KINDS:
        raise TraceError(f"plan kind must be one of {PLAN_KINDS}")
    if t == "view" and a["mode"] not in VIEW_MODES:
        raise TraceError(f"view mode must be one of {VIEW_MODES}")
    if t == "check":
        if a["verdict"] not in VERDICTS:
            raise TraceError(f"check verdict must be one of {VERDICTS}")
        if not (ev.get("shot_id") or a.get("target_shot")):
            raise TraceError("check needs shot_id or args.target_shot")
    if t == "claim" and not (ev.get("shot_id") or a.get("shots")):
        raise TraceError("claim needs shot_id or args.shots")
    if t == "claim" and a.get("status", "done") not in CLAIM_STATUSES:
        raise TraceError(f"claim status must be one of {CLAIM_STATUSES}")
    if t == "redo" and a["reason"] not in REDO_REASONS:
        raise TraceError(f"redo reason must be one of {REDO_REASONS}")
    code = ev.get("error_code")
    if ev.get("status", "ok") == "ok" and code is not None:
        raise TraceError("error_code must be null when status is ok")
    if ev.get("status", "ok") != "ok" and code is None:
        raise TraceError("error_code is required when status is not ok")
    if code is not None and code not in ALL_ERROR_CODES:
        raise TraceError(f"unknown error_code {code}")
    note = ev.get("note")
    if note is not None and len(note) > 300:
        raise TraceError("note longer than 300 characters")
    rr = ev.get("result_ref")
    if rr is not None and (not isinstance(rr, dict) or rr.get("kind") not in RESULT_KINDS or not rr.get("path")):
        raise TraceError("result_ref must be {path, sha256, kind} with a valid kind")
    if ev.get("backend", "none") not in BACKENDS:
        raise TraceError(f"backend must be one of {BACKENDS}")


class RunStore:
    def __init__(self, ctx: RunContext):
        self.ctx = ctx
        d = ctx.story_dir
        d.mkdir(parents=True, exist_ok=True)
        self.trace_path = d / "trace.jsonl"
        self.ledger_path = d / "ledger.jsonl"
        self.state_path = d / "ledger_state.json"
        self.lock = FileLock(d / "ledger_state.lock")
        with self.lock:
            if not self.state_path.exists():
                self._write(dict(cum_usd=0.0, reserved_usd=0.0, n_calls=0, seq=0, per_shot={}, last_call={}, views={}))

    # ---- state
    def _read(self) -> dict:
        with open(self.state_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _write(self, d: dict):
        tmp = self.state_path.with_suffix(f".tmp{os.getpid()}")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(d, f, indent=1)
        os.replace(tmp, self.state_path)

    def snapshot(self) -> dict:
        with self.lock:
            return self._read()

    def reserve(self, est: float, budget: float, key: str, shot_cap: int, task_cap: float = HARD_TASK_CAP_USD,
                task_ledger: Optional["TaskLedger"] = None, gen_cap: Optional[int] = None,
                count_gen: bool = True, unit: str = "usd") -> tuple[Optional[str], int, float]:
        """Pre-send reservation. Returns (error_code or None, attempt_number K for this key, reserved_total).
        `unit` is the backend's cost unit: "usd" reserves in `reserved_usd` (and in the task-level USD ledger); "gpu_second" reserves in
        `reserved_gpu_s` against a per-run GPU-second cap and never touches the USD ledger (nothing is paid)."""
        fld = "reserved_usd" if unit == "usd" else "reserved_gpu_s"
        with self.lock:
            d = self._read()
            d.setdefault(fld, 0.0)
            n = d["per_shot"].get(key, 0)
            if key and n >= shot_cap:
                return "SHOT_CAP_EXCEEDED", n, d[fld]
            if count_gen and gen_cap is not None and d.get("gen_calls", 0) >= gen_cap:
                return "GENERATION_CAP_EXCEEDED", n, d[fld]
            if d[fld] + est > budget + 1e-9:
                return "BUDGET_EXCEEDED", n, d[fld]
            if unit == "usd" and est > 0 and task_ledger is not None and not task_ledger.try_add(est, task_cap):
                return "BUDGET_EXCEEDED", n, d[fld]
            d[fld] = money(d[fld] + est)
            d["n_calls"] += 1
            if count_gen:
                d["gen_calls"] = d.get("gen_calls", 0) + 1
            if key:
                d["per_shot"][key] = n + 1
            self._write(d)
            return None, n + 1, d[fld]

    def settle(self, est: float, actual: float, task_ledger: Optional["TaskLedger"] = None, unit: str = "usd"):
        """Give back the unbilled part of a reservation (for GPU seconds: the difference between the estimate and the measured time)."""
        fld = "reserved_usd" if unit == "usd" else "reserved_gpu_s"
        if est - actual > 1e-12:
            with self.lock:
                d = self._read()
                d[fld] = money(d.get(fld, 0.0) - (est - actual))
                self._write(d)
            if task_ledger is not None and unit == "usd":
                task_ledger.try_add(-(est - actual), 1e9)

    def set_last(self, key: str, call_id: str, status: str):
        with self.lock:
            d = self._read()
            d["last_call"][key] = dict(call_id=call_id, status=status)
            self._write(d)

    def last(self, key: str) -> Optional[dict]:
        return self.snapshot()["last_call"].get(key)

    def put_view(self, call_id: str, info: dict):
        with self.lock:
            d = self._read()
            d["views"][call_id] = info
            self._write(d)

    # ---- emission
    def emit(self, events: list[dict]) -> list[dict]:
        """Write trace rows (and ledger rows when an event carries `ledger`) in one critical section.
        Returns the trace rows with seq. Events are written in the given order with consecutive seq numbers."""
        for ev in events:
            ev.setdefault("status", "ok")
            ev.setdefault("error_code", None)
            validate_event(ev)
        out = []
        with self.lock:
            d = self._read()
            tf = open(self.trace_path, "a", encoding="utf-8", newline="\n")
            lf = open(self.ledger_path, "a", encoding="utf-8", newline="\n")
            try:
                for ev in events:
                    d["seq"] += 1
                    t, tu = now()
                    cost = money(ev.get("cost_usd", 0.0) or 0.0)
                    gpu_s = ev.get("gpu_seconds")
                    row = dict(schema=TRACE_SCHEMA, seq=d["seq"], t=t, t_unix=tu, run_id=self.ctx.run_id,
                               condition=self.ctx.condition, story=self.ctx.story, actor=ev.get("actor") or "unknown:agent",
                               type=ev["type"], shot_id=ev.get("shot_id"), stage=ev.get("stage"), args=ev["args"],
                               status=ev["status"], error_code=ev["error_code"], result_ref=ev.get("result_ref"),
                               cost_usd=cost, tokens=ev.get("tokens") or dict(input=0, output=0, cache_read=0, cache_write=0),
                               latency_s=round(float(ev.get("latency_s", 0.0) or 0.0), 3), call_id=ev.get("call_id"),
                               backend=ev.get("backend", "none"), note=ev.get("note"))
                    if gpu_s is not None:                        # local backends: GPU seconds, no money
                        row["cost_unit"], row["gpu_seconds"] = "gpu_second", money(gpu_s)
                    lg = ev.get("ledger")
                    if lg is not None:
                        d["cum_usd"] = money(d["cum_usd"] + cost)
                        if gpu_s is not None:
                            d["cum_gpu_s"] = money(d.get("cum_gpu_s", 0.0) + gpu_s)
                        lrow = dict(schema=LEDGER_SCHEMA, seq=d["seq"], t=t, t_unix=tu, run_id=self.ctx.run_id,
                                    condition=self.ctx.condition, story=self.ctx.story, call_id=ev["call_id"],
                                    shot_id=ev.get("shot_id"), backend=ev.get("backend", "none"), status=ev["status"],
                                    error_code=ev["error_code"], cost_usd=cost, cum_cost_usd=d["cum_usd"],
                                    latency_s=row["latency_s"], billed=cost > 0 or bool(gpu_s))
                        if gpu_s is not None:
                            lrow.update(cost_unit="gpu_second", gpu_seconds=money(gpu_s), cum_gpu_seconds=d["cum_gpu_s"])
                        lrow.update(lg)
                        lf.write(json.dumps(lrow, ensure_ascii=True) + "\n")
                        row["_cum"] = d["cum_usd"]
                    tf.write(json.dumps({k: v for k, v in row.items() if k != "_cum"}, ensure_ascii=True) + "\n")
                    out.append(row)
            finally:
                tf.close()
                lf.close()
            self._write(d)
        return out


    def ledger_only(self, lrow: dict):
        """Append a ledger row that has no trace row (seq is null). Used by concat."""
        t, tu = now()
        lrow.update(t=t, t_unix=tu)
        with self.lock:
            d = self._read()
            lrow["cum_cost_usd"] = d["cum_usd"]
            with open(self.ledger_path, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(lrow, ensure_ascii=True) + "\n")


class TaskLedger:
    """Task-level spend cap shared by all runs (kept from bus v0.2). Zero-cost mock runs never touch it."""

    def __init__(self, path=None):
        self.path = Path(path or os.environ.get("UVAH_TASK_LEDGER") or (SHARED_RUNTIME / "task_ledger.json"))
        self.lock = FileLock(self.path.with_suffix(".lock"))

    def try_add(self, est: float, cap: float) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            d = {"cum_usd": 0.0}
            if self.path.exists():
                d = json.loads(self.path.read_text(encoding="utf-8"))
            if est > 0 and d["cum_usd"] + est > cap + 1e-9:
                return False
            d["cum_usd"] = money(max(0.0, d["cum_usd"] + est))
            tmp = self.path.with_suffix(f".tmp{os.getpid()}")
            tmp.write_text(json.dumps(d), encoding="utf-8")
            os.replace(tmp, self.path)
            return True

    def total(self) -> float:
        if not self.path.exists():
            return 0.0
        return json.loads(self.path.read_text(encoding="utf-8")).get("cum_usd", 0.0)


class TraceWriter:
    """Writer API for non-bus actions (planning LLM calls etc.). Reads UVAH_* env for defaults."""

    def __init__(self, story_dir=None, ctx: Optional[RunContext] = None):
        self.ctx = ctx or RunContext.from_env(story_dir)
        self.store = RunStore(self.ctx)

    def emit(self, type: str, actor: str, shot_id=None, stage=None, args=None, status="ok", error_code=None,
             result_ref=None, cost_usd=0.0, tokens=None, latency_s=0.0, call_id=None, note=None, backend="none") -> dict:
        ev = dict(type=type, actor=actor, shot_id=shot_id, stage=stage, args=args or {}, status=status,
                  error_code=error_code, result_ref=result_ref, cost_usd=cost_usd, tokens=tokens, latency_s=latency_s,
                  call_id=call_id, backend=backend, note=note)
        return self.store.emit([ev])[0]
