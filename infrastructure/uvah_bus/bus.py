"""The bus: gen_image / gen_video / extract_frame / view_frames / ack_view / note / concat / submit_final.

Expected failures are returned as dicts (never raised). Every call writes trace + ledger rows automatically."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional

from .backends import load_backend
from .backends.base import Backend
from . import archive, diskguard, failinject, provided
from .common import (HARD_TASK_CAP_USD, SHARED_RUNTIME, BackendError, canon, money, new_call_id, now, rel, sha256_bytes, sha256_file,
                     sha256_str)
from .osutil import ToolMissing, find_tool, tool_cmd
from .slots import SlotPool, SlotTimeout, VIDEO_SLOT_WAIT_S, default_video_pool
from .store import RunContext, RunStore, TaskLedger, TraceError

NOTE_KIND_TYPE = {"plan": "plan", "decision": "plan", "judgement": "check", "claim_done": "claim", "other": "plan"}
EXISTS_MSG = "an output file with this name already exists; choose a new file name"
PRE_SEND_REFUSALS = ("BUDGET_EXCEEDED", "SHOT_CAP_EXCEEDED", "MISSING_FIRST_FRAME", "GENERATION_CAP_EXCEEDED", "OUTPUT_EXISTS",
                     "MISSING_REFERENCES")
VIDEO_TASKS = ("t2va", "fl2va", "ref2va")
MOCK_ONLY_PARAMS = ("mock_error", "mock_error_once", "mock_delay_s", "mock_no_audio")
TRANSIENT = ("BACKEND_ERROR", "BACKEND_TIMEOUT", "RATE_LIMITED")
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
SHOT_RE = re.compile(r"(shot\d+)_v(\d+)")


def _ff(cmd: list, timeout: float = 300) -> subprocess.CompletedProcess:
    return subprocess.run(tool_cmd(cmd), capture_output=True, text=True, timeout=timeout)


def tools_missing() -> Optional[str]:
    """Message when ffmpeg or ffprobe cannot be found (UVAH_FFMPEG / UVAH_FFPROBE or PATH), else None."""
    try:
        find_tool("ffmpeg")
        find_tool("ffprobe")
    except ToolMissing as e:
        return str(e)
    return None


def probe_video(p: Path) -> dict:
    """ffprobe summary: width, height, fps, duration_s, has_audio. Raises ValueError when unplayable."""
    r = _ff(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration",
             "-of", "json", str(p)], 60)
    if r.returncode != 0:
        raise ValueError("ffprobe failed")
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v:
        raise ValueError("no video stream")
    n, _, m = (v.get("r_frame_rate") or "0/1").partition("/")
    fps = float(n) / float(m or 1) if float(m or 1) else 0.0
    dur = float((d.get("format") or {}).get("duration") or 0)
    if dur <= 0:
        raise ValueError("zero duration")
    return dict(width=v.get("width"), height=v.get("height"), fps=round(fps, 3), duration_s=dur,
                has_audio=any(s.get("codec_type") == "audio" for s in d.get("streams", [])))


class Bus:
    def __init__(self, story_dir=None, backend="mock", budget_usd: float = 8.0, per_shot_max_video_calls: int = 3,
                 per_shot_max_image_calls: int = 3, clip_seconds_default: float = 6.0, timeout_s: float = 1200.0,
                 max_retries: int = 1, retry_sleep_s: float = 5.0, retry_rate_limited: bool = True, mock_charges: bool = False, max_gen_calls: Optional[int] = None, fixed_clip_seconds="auto",
                 video_pool: Optional[SlotPool] = None, video_slot_wait_s: Optional[float] = None,
                 task_cap_usd: float = HARD_TASK_CAP_USD, use_task_ledger: bool = True, ctx: Optional[RunContext] = None,
                 mock_profile: Optional[str] = None, budget_gpu_s: Optional[float] = None, budget_image_usd: float = 0.0):
        bname = backend if isinstance(backend, str) else backend.name
        self.ctx = ctx or RunContext.from_env(story_dir, backend=bname)
        self.ctx.backend = bname
        mock_profile = mock_profile or os.environ.get("UVAH_MOCK_PROFILE") or None
        kw = dict(mock_charges=mock_charges)
        if mock_profile and backend == "mock":
            kw["profile"] = mock_profile
        self.backend: Backend = load_backend(backend, **kw) if isinstance(backend, str) else backend
        self.story_dir = self.ctx.story_dir
        diskguard.check_start(self.story_dir)                    # refuses to start on a nearly full drive ("Not starting: ...")
        self.store = RunStore(self.ctx)
        # Cost unit of the active backend (v0.17). In "gpu_second" mode the caps are GPU seconds, supplied by the user (never defaulted here).
        self.cost_unit = getattr(self.backend, "cost_unit", "usd")
        if self.cost_unit == "gpu_second":
            if budget_gpu_s is None and os.environ.get("UVAH_BUDGET_GPU_S"):
                budget_gpu_s = float(os.environ["UVAH_BUDGET_GPU_S"])
            if budget_gpu_s is None:
                raise ValueError("this backend is accounted in GPU seconds: give budget_gpu_s (or set UVAH_BUDGET_GPU_S); "
                                 "the number is chosen by the user, there is no default")
            usd_cap_for_images, budget_usd = float(budget_image_usd), float(budget_gpu_s)
            use_task_ledger = False                      # the USD ledger is for paid APIs only
        else:
            usd_cap_for_images = budget_usd
        self.budget_usd, self.task_cap = budget_usd, task_cap_usd       # `budget_usd` holds the cap in the backend's own unit
        self.budget_image = usd_cap_for_images           # image calls are priced in USD (monthly plan = 0 per call); in GPU mode their cap is separate
        self.cap_video, self.cap_image = per_shot_max_video_calls, per_shot_max_image_calls
        self.max_gen_calls = max_gen_calls
        self.video_slot_wait_s = VIDEO_SLOT_WAIT_S if video_slot_wait_s is None else video_slot_wait_s
        # real video tasks in flight across ALL runs and windows are limited by a lock-file slot pool (mock calls are not limited)
        if video_pool is None and bname == "real":
            mc = getattr(self.backend, "max_concurrency", None)          # H3 services: as many tasks in flight as the config allows
            video_pool = SlotPool(SHARED_RUNTIME / "video_slots_h3", int(mc), stale_s=7200.0) if mc else default_video_pool()
        self.video_pool = video_pool
        if fixed_clip_seconds == "auto":                    # fixed rule for first-frame backends: 6 s; variable-length backends declare None
            fixed_clip_seconds = self.backend.video_capabilities().get("fixed_seconds")
        self.fixed_clip_seconds = fixed_clip_seconds        # None = any length the backend allows
        self._actor = os.environ.get("UVAH_ACTOR") or "bus:caller"        # session runners set e.g. s1:agent
        self.clip_seconds_default, self.timeout_s = clip_seconds_default, timeout_s
        self._note_region_in_meta()
        self.max_retries, self.retry_sleep_s = max_retries, retry_sleep_s
        self.retry_rate_limited = retry_rate_limited      # False: a rate limit stops the call at once and is reported (Wan five-system trial)
        self.task_ledger = TaskLedger() if use_task_ledger else None
        for sub in ("images", "clips", "frames", "views", "prompts", "plans"):
            (self.story_dir / sub).mkdir(exist_ok=True)
        provided.register_from_env(self.store, self.ctx)         # T3 only (env UVAH_PROVIDED_CLIPS_DIR): provided input clips by SHA-256

    @classmethod
    def from_env(cls, **kw) -> "Bus":
        ctx = RunContext.from_env()
        cond = ctx.condition.split(".")[0]
        budget = float(os.environ.get("UVAH_BUDGET_USD") or (12.0 if cond == "F" else 8.0))
        mg = os.environ.get("UVAH_MAX_GEN_CALLS")
        if mg and "max_gen_calls" not in kw:
            kw["max_gen_calls"] = int(mg)
        return cls(ctx=ctx, backend=ctx.backend, budget_usd=budget, **kw)

    # ------------------------------------------------------------------ helpers
    def _p(self, path) -> Path:
        p = Path(path)
        if not p.is_absolute() and p.parts[:1] == ("film",):          # session folders link the story dir as ./film
            p = Path(*p.parts[1:]) if len(p.parts) > 1 else Path(".")
        return p if p.is_absolute() else self.story_dir / p

    def _rel(self, p: Path) -> str:
        return rel(p, self.story_dir)

    def _result(self, call_id, row, ok, extra=None, msg=None, out: Optional[Path] = None) -> dict:
        r = dict(ok=ok, status=row["status"], error_code=row["error_code"], error_message=msg if not ok else None,
                 call_id=call_id, seq=row["seq"], cost_usd=row["cost_usd"], cum_cost_usd=row.get("_cum", self.store.snapshot()["cum_usd"]),
                 output_path=self._rel(out) if (out and ok) else None, latency_s=row["latency_s"])
        r.update(extra or {})
        return r

    def _ledger(self, tool, endpoint, units=None, prompt_sha=None, out_sha=None, request_id=None, **more) -> dict:
        d = dict(tool=tool, endpoint=endpoint, units=units or {}, prompt_sha256=prompt_sha, output_sha256=out_sha,
                 request_id=request_id)
        d.update(more)
        return d

    def _fail(self, type_, actor, stage, shot_id, call_id, code, msg, args, tool, endpoint, units, prompt_sha, t0,
              cost=0.0, extra_events=(), request_id=None, led=None, gpu_s=None) -> dict:
        status = "blocked" if code in PRE_SEND_REFUSALS else "error"
        ev = dict(type=type_, actor=actor, stage=stage, shot_id=shot_id, args=args, status=status, error_code=code,
                  cost_usd=cost, latency_s=time.time() - t0, call_id=call_id, backend=self.ctx.backend, note=msg[:300],
                  ledger=self._ledger(tool, endpoint, units, prompt_sha, None, request_id, **(led or {})))
        if gpu_s is not None:
            ev["gpu_seconds"] = gpu_s
        row = self.store.emit(list(extra_events) + [ev])[-1]
        return self._result(call_id, row, False, msg=msg[:300])

    def _save_prompt(self, seq: int, call_id: str, prompt: str):
        (self.story_dir / "prompts" / f"{seq:04d}_{call_id}.txt").write_text(prompt, encoding="utf-8", newline="\n")

    def _run_backend(self, fn, *args):
        """Bounded retry for transient errors. Returns (meta, None) or (None, BackendError)."""
        last = None
        for attempt in range(self.max_retries + 1):
            try:
                return fn(*args), None
            except BackendError as e:
                if e.code == "BACKEND_TIMEOUT" and getattr(e, "provider_timeout", False):
                    # the task was submitted and the provider may still run (and charge) it: never retried, kept as billed
                    e = BackendError("PROVIDER_TIMEOUT", e.message, billed=True, request_id=getattr(e, "task_id", None) or e.request_id)
                last = e
                if e.code not in TRANSIENT or attempt >= self.max_retries or (e.code == "RATE_LIMITED" and not self.retry_rate_limited):
                    break
                time.sleep(self.retry_sleep_s * (2 ** attempt))
        if last.code in TRANSIENT and self.max_retries > 0 and last.code != "RATE_LIMITED":
            det = getattr(last, "provider_detail", None)       # log only: the provider's own error text survives the retry-limit wrapper
            last = BackendError("RETRY_LIMIT", f"retry limit reached after {last.code}" + (f" | {det}" if det else ""), billed=last.billed, request_id=last.request_id)
        return None, last

    # ------------------------------------------------------------------ gen_image
    def image_capabilities(self) -> dict:
        """What gen_image supports on the active backend: default_size, sizes or ranges, max_reference_images, supports_edit."""
        return self.backend.image_capabilities()

    @staticmethod
    def _parse_size(size):
        if size is None:
            return None
        if isinstance(size, dict) and set(size) >= {"width", "height"}:
            w, h = size["width"], size["height"]
        elif isinstance(size, (list, tuple)) and len(size) == 2:
            w, h = size
        else:
            raise ValueError("size must be {\"width\": int, \"height\": int}")
        if not (isinstance(w, int) and isinstance(h, int) and not isinstance(w, bool) and w > 0 and h > 0):
            raise ValueError("size values must be positive integers")
        return (w, h)

    @staticmethod
    def _size_supported(caps: dict, wh) -> bool:
        if "sizes" in caps:
            return list(wh) in [list(x) for x in caps["sizes"]]
        r = caps.get("ranges") or {}
        m = r.get("multiple_of", 1)
        return (r["min_w"] <= wh[0] <= r["max_w"] and r["min_h"] <= wh[1] <= r["max_h"] and wh[0] % m == 0 and wh[1] % m == 0)

    def _price_image(self, n_refs: int) -> float:
        try:
            return self.backend.price_image(n_refs)
        except TypeError:                       # older adapter without the n_refs argument
            return self.backend.price_image()

    def gen_image(self, prompt: str, reference_images: Optional[list] = None, shot_id: Optional[str] = None,
                  out: Optional[str] = None, seed: Optional[int] = None, actor: Optional[str] = None,
                  stage: Optional[str] = None, params: Optional[dict] = None, redo_reason: Optional[str] = None,
                  size=None, _infra: Optional[dict] = None) -> dict:
        t0, call_id = time.time(), new_call_id()
        actor = actor or self._actor
        refs = [str(r) for r in (reference_images or [])]
        ep = self.backend.endpoint_image
        if hasattr(self.backend, "image_endpoint"):          # label only: the channel this call will really use (failure rows carry it)
            ep = self.backend.image_endpoint(len(refs))
        caps = self.backend.image_capabilities()
        prompt_s = prompt if isinstance(prompt, str) else ""
        base_args = dict(prompt_sha256=sha256_str(prompt_s), prompt_chars=len(prompt_s), n_refs=len(refs), ref_sha256=[],
                         seed=seed, endpoint=ep, size=list(caps["default_size"]))
        if _infra:
            base_args["infra_retry"] = True
        led = dict(infra_retry=True) if _infra else None
        route = self.backend.route_info("image", len(refs)) if hasattr(self.backend, "route_info") else None
        if route:                                                  # label only: region and host of this call
            base_args.update(route)
            led = dict(led or {}, **route)
        units = {"images": 1, "width": base_args["size"][0], "height": base_args["size"][1], "n_refs": len(refs)}
        fail = lambda code, msg, **kw: self._fail("gen_image", actor, stage, shot_id, call_id, code, msg, base_args, "gen_image",
                                                  ep, units, base_args["prompt_sha256"], t0, led=led, **kw)
        if not prompt_s.strip():
            return fail("INVALID_ARGUMENT", "prompt must be a non-empty string")
        try:
            wh = self._parse_size(size) or tuple(caps["default_size"])
        except ValueError as e:
            return fail("INVALID_ARGUMENT", str(e))
        base_args["size"] = list(wh)
        units.update(width=wh[0], height=wh[1])
        if not self._size_supported(caps, wh):
            return fail("UNSUPPORTED_SIZE", f"size {wh[0]}x{wh[1]} is not supported by this backend; see image_capabilities()")
        if refs and not caps.get("supports_edit", True):
            return fail("REFERENCES_NOT_SUPPORTED", "this backend does not support reference images")
        if len(refs) > caps.get("max_reference_images", 10):
            return fail("INVALID_ARGUMENT", f"at most {caps.get('max_reference_images', 10)} reference images are allowed")
        if seed is not None and not isinstance(seed, int):
            return fail("INVALID_ARGUMENT", "seed must be an integer or null")
        ref_paths = [self._p(r) for r in refs]
        for rp in ref_paths:
            if not rp.is_file():
                return fail("FILE_NOT_FOUND", f"reference image not found: {rp.name}")
        base_args["ref_sha256"] = [sha256_file(rp) for rp in ref_paths]
        if out and self._p(out).exists():
            return fail("OUTPUT_EXISTS", EXISTS_MSG)
        msg = self.backend.check_ready_image() if hasattr(self.backend, "check_ready_image") else self.backend.check_ready()
        if msg:
            return fail("MISSING_API_KEY", msg)
        msg = diskguard.low_during_run(self.story_dir)
        if msg:
            return fail("DISK_LOW", msg)
        est = money(self._price_image(len(refs)))
        key = ("img:" + shot_id) if shot_id else ""
        prev = self.store.last(key) if (key and not _infra) else None
        err, k, _ = self.store.reserve(est, self.budget_image, "" if _infra else key, self.cap_image, self.task_cap, self.task_ledger, self.max_gen_calls, not _infra)
        if err:
            return fail(err, {"BUDGET_EXCEEDED": "budget would be exceeded; nothing was sent",
                              "SHOT_CAP_EXCEEDED": f"per-shot image call cap ({self.cap_image}) reached; nothing was sent",
                              "GENERATION_CAP_EXCEEDED": f"run-wide generation cap ({self.max_gen_calls}) reached; nothing was sent"}[err])
        if _infra:
            k = _infra["k"]
        dst = self._p(out) if out else self.story_dir / "images" / (f"{shot_id}_i{k}.png" if shot_id else f"{call_id}.png")
        extra = self._redo_event(prev, "gen_image", actor, stage, shot_id, redo_reason, (params or {}))
        meta, berr = self._run_backend(self.backend.image, prompt_s, ref_paths, seed, dst, dict(params or {}, size=list(wh)), self.timeout_s)
        if meta is not None:
            try:
                self._normalize_image(dst, wh)
            except Exception:
                meta, berr = None, BackendError("OUTPUT_INVALID", "generated image could not be decoded", billed=True)
        if berr is not None:
            actual = est if berr.billed else 0.0
            self.store.settle(est, actual, self.task_ledger)
            dst.unlink(missing_ok=True)
            if key:
                self.store.set_last(key, call_id, "error")
            res = fail(berr.code, berr.message or berr.code, cost=actual, extra_events=extra, request_id=berr.request_id)
            if berr.code == "OUTPUT_INVALID" and not _infra and not getattr(berr, "no_infra_retry", False):      # infrastructure retry: provider said success but gave no output
                again = self.gen_image(prompt, reference_images, shot_id, out, seed, actor, stage, params, redo_reason, size, _infra=dict(k=k))
                return res if again["error_code"] == "BUDGET_EXCEEDED" else again
            return res
        osha = sha256_file(dst)
        archive.save(self.story_dir, call_id, "image", dst, osha, shot_id, self._rel(dst))
        ev = dict(type="gen_image", actor=actor, stage=stage, shot_id=shot_id,
                  args=dict(base_args, final_size=list(wh), **({"input_images": meta["input_images"]} if meta.get("input_images") else {})),
                  result_ref=dict(path=self._rel(dst), sha256=osha, kind="image"), cost_usd=est, latency_s=time.time() - t0,
                  call_id=call_id, backend=self.ctx.backend,
                  ledger=self._ledger("gen_image", meta.get("endpoint", ep), units, base_args["prompt_sha256"], osha,
                                      meta.get("request_id"), **dict(led or {}, **({"adapter_retries": meta["adapter_retries"]} if meta.get("adapter_retries") else {}),
                                                                     **({"input_images": meta["input_images"]} if meta.get("input_images") else {}))))
        row = self.store.emit(extra + [ev])[-1]
        self._save_prompt(row["seq"], call_id, prompt_s)
        if key:
            self.store.set_last(key, call_id, "ok")
        return self._result(call_id, row, True, dict(size=list(wh), output_sha256=osha, infra_retry=bool(_infra)), out=dst)

    def _normalize_image(self, p: Path, size=None):
        from PIL import Image
        im = Image.open(p)
        im.load()
        w, h = size or self.backend.size
        if im.size == (w, h) and p.suffix.lower() == ".png":
            return
        im = im.convert("RGB")
        s = max(w / im.width, h / im.height)
        im2 = im.resize((max(w, round(im.width * s)), max(h, round(im.height * s))), Image.LANCZOS)
        l, t = (im2.width - w) // 2, (im2.height - h) // 2
        im2.crop((l, t, l + w, t + h)).save(p, format="PNG")

    def _redo_event(self, prev, kind, actor, stage, shot_id, redo_reason, params) -> list:
        if not prev:
            return []
        reason = redo_reason or params.get("redo_reason") or ("error" if prev["status"] == "error" else "other")
        if reason not in ("check_failed", "quality", "error", "other"):
            reason = "other"
        return [dict(type="redo", actor=actor, stage=stage, shot_id=shot_id, args=dict(reason=reason, prev_call_id=prev["call_id"]),
                     call_id=None, backend="none", latency_s=0.0)]

    # ------------------------------------------------------------------ gen_video
    def gen_video(self, prompt: str, first_frame: Optional[str] = None, seconds: Optional[float] = None,
                  seed: Optional[int] = None, shot_id: Optional[str] = None, params: Optional[dict] = None,
                  actor: Optional[str] = None, stage: Optional[str] = None, task: Optional[str] = None,
                  references: Optional[list] = None, _infra: Optional[dict] = None) -> dict:
        t0, call_id = time.time(), new_call_id()
        actor = actor or self._actor
        params = dict(params or {})
        seconds = float(seconds if seconds is not None else self.clip_seconds_default)
        ep = self.backend.endpoint_video
        b = self.backend
        caps = b.video_capabilities()
        unit = self.cost_unit
        multi_task = len(caps.get("tasks") or []) > 1          # only multi-task backends see `task` and `references`
        task = task or "fl2va"
        prompt_s = prompt if isinstance(prompt, str) else ""
        base_args = dict(prompt_sha256=sha256_str(prompt_s), prompt_chars=len(prompt_s), first_frame_sha256=None, seconds=seconds,
                         seed=seed, endpoint=ep, fps=self.backend.fps,
                         params={k: v for k, v in params.items() if k not in MOCK_ONLY_PARAMS})
        if multi_task or task != "fl2va":
            base_args["task"] = task
        if unit != "usd":
            base_args["cost_unit"] = unit
        if _infra:
            base_args["infra_retry"] = True
        led = dict(infra_retry=True) if _infra else None
        route = self.backend.route_info("video") if hasattr(self.backend, "route_info") else None
        if route:
            base_args.update(route)
            led = dict(led or {}, **route)
        fail = lambda code, msg, **kw: self._fail("gen_video", actor, stage, shot_id, call_id, code, msg, base_args, "gen_video",
                                                  ep, {"seconds": seconds}, base_args["prompt_sha256"], t0, led=led, **kw)
        inj = failinject.decide(self.story_dir, shot_id, base_args["prompt_sha256"], seconds, seed)        # counts every video call
        if not prompt_s.strip():
            return fail("INVALID_ARGUMENT", "prompt must be a non-empty string")
        if task not in VIDEO_TASKS or task not in (caps.get("tasks") or []):
            return fail("INVALID_ARGUMENT", f"task '{task}' is not supported by this backend (supported: {', '.join(caps.get('tasks') or [])})")
        ff, refs = None, []
        if task == "fl2va":
            if not first_frame:
                return fail("MISSING_FIRST_FRAME", "gen_video needs a first frame; create one with gen_image first")
            if references:
                return fail("INVALID_ARGUMENT", "task fl2va takes a first frame, not reference images")
            ff = self._p(first_frame)
            if not ff.is_file():
                return fail("FILE_NOT_FOUND", f"first frame not found: {ff.name}")
            base_args["first_frame_sha256"] = sha256_file(ff)
        elif task == "t2va":
            if first_frame or references:
                return fail("INVALID_ARGUMENT", "task t2va takes neither a first frame nor reference images")
        else:                                                                    # ref2va
            if first_frame:
                return fail("INVALID_ARGUMENT", "task ref2va takes reference images, not a first frame")
            if not references:
                return fail("MISSING_REFERENCES", "task ref2va needs at least one reference image")
            if len(references) > int(caps.get("max_reference_images") or 0):
                return fail("REFERENCES_NOT_SUPPORTED", f"this backend takes at most {caps.get('max_reference_images')} reference images")
            refs = [self._p(r) for r in references]
            for r in refs:
                if not r.is_file():
                    return fail("FILE_NOT_FOUND", f"reference image not found: {r.name}")
            base_args["references_sha256"] = [sha256_file(r) for r in refs]
        if self.fixed_clip_seconds is not None and abs(seconds - self.fixed_clip_seconds) > 1e-9:
            return fail("UNSUPPORTED_DURATION", f"this run supports {self.fixed_clip_seconds:g}-second clips")
        ok_sec = (seconds in b.video_seconds_allowed) if b.video_seconds_allowed else (b.min_seconds <= seconds <= b.max_seconds)
        if ok_sec and caps.get("integer_seconds") and seconds != int(seconds):
            ok_sec = False
        if not ok_sec:
            rng = f"{b.min_seconds:g} to {b.max_seconds:g} s" + (", whole seconds" if caps.get("integer_seconds") else "")
            return fail("INVALID_ARGUMENT", f"seconds={seconds:g} is not supported by the backend ({rng})")
        if seed is not None and not isinstance(seed, int):
            return fail("INVALID_ARGUMENT", "seed must be an integer or null")
        msg = b.check_ready_video() if hasattr(b, "check_ready_video") else b.check_ready()    # only the video role matters for a video call
        if msg:
            return fail("MISSING_API_KEY", msg)
        msg = tools_missing()
        if msg:
            return fail("INTERNAL_ERROR", msg)
        msg = diskguard.low_during_run(self.story_dir)
        if msg:
            return fail("DISK_LOW", msg)
        if inj:
            if inj[1]:
                time.sleep(failinject.hang_seconds(self.timeout_s))
            return fail(inj[0], inj[2])
        est = money(b.price_video(seconds))
        bparams = dict(params)                                  # what the backend sees (Paths allowed); `params` is what is logged
        if multi_task:
            bparams["task"], bparams["references"] = task, refs
        key = ("vid:" + shot_id) if shot_id else ""
        prev = self.store.last(key) if (key and not _infra) else None
        slot, queue_s = None, 0.0
        if self.video_pool is not None:                       # wait for a free video slot (bounded); nothing is reserved while waiting
            try:
                slot, queue_s = self.video_pool.acquire(self.video_slot_wait_s)
            except SlotTimeout:
                return fail("VIDEO_QUEUE_TIMEOUT", f"all {self.video_pool.n} video slots stayed busy for {self.video_slot_wait_s:g} s; nothing was sent")
            base_args["queue_s"] = round(queue_s, 2)
            led = dict(led or {}, queue_s=round(queue_s, 2))
        err, k, _ = self.store.reserve(est, self.budget_usd, "" if _infra else key, self.cap_video, self.task_cap, self.task_ledger, self.max_gen_calls, not _infra, unit)
        if err:
            SlotPool.release(slot)
            return fail(err, {"BUDGET_EXCEEDED": "budget would be exceeded; nothing was sent",
                              "SHOT_CAP_EXCEEDED": f"per-shot video call cap ({self.cap_video}) reached; nothing was sent",
                              "GENERATION_CAP_EXCEEDED": f"run-wide generation cap ({self.max_gen_calls}) reached; nothing was sent"}[err])
        if _infra:
            k = _infra["k"]
        dst = self.story_dir / "clips" / (f"{shot_id}_v{k}.mp4" if shot_id else f"{call_id}.mp4")
        extra = self._redo_event(prev, "gen_video", actor, stage, shot_id, None, params)
        try:
            meta, berr = self._run_backend(b.video, prompt_s, ff, seconds, seed, dst, bparams, self.timeout_s)
        finally:
            SlotPool.release(slot)
        info = None
        if meta is not None:
            try:
                if not dst.is_file() or dst.stat().st_size == 0:
                    raise ValueError("empty file")
                info = probe_video(dst)
            except Exception:
                meta, berr = None, BackendError("OUTPUT_INVALID", "generated clip is missing, empty or unplayable", billed=True)
            if meta is not None and caps.get("has_audio") and not info["has_audio"]:
                # the backend promises sound; a silent clip is a failed call (billed: the work was done), never silently accepted
                meta, berr = None, BackendError("OUTPUT_INVALID", "generated clip has no audio stream although this backend produces audio", billed=True)
                berr.no_infra_retry = True               # the work was done and the result is wrong: an automatic second run would just double the cost
        if berr is not None:
            actual = est if berr.billed else 0.0
            self.store.settle(est, actual, self.task_ledger, unit)
            dst.unlink(missing_ok=True)
            if key:
                self.store.set_last(key, call_id, "error")
            res = fail(berr.code, berr.message or berr.code, **self._charge(actual), extra_events=extra, request_id=berr.request_id)
            if berr.code == "OUTPUT_INVALID" and not _infra and not getattr(berr, "no_infra_retry", False):      # infrastructure retry: provider said success but gave no output
                again = self.gen_video(prompt, first_frame, seconds, seed, shot_id, params, actor, stage, task, references, _infra=dict(k=k))
                return res if again["error_code"] == "BUDGET_EXCEEDED" else again
            return res
        failinject.silent_bad(self.story_dir, dst)          # T2 v2 only: a billed, "successful" call may hand out a black or watermarked clip
        osha = sha256_file(dst)
        archive.save(self.story_dir, call_id, "video", dst, osha, shot_id, self._rel(dst))
        nf = meta.get("num_frames") or int(round(info["duration_s"] * info["fps"]))
        actual = est
        if unit == "gpu_second":                           # measured GPU seconds replace the estimate; the difference goes back to the pool
            actual = money(float(meta.get("gpu_seconds", est)))
            self.store.settle(est, actual, None, unit)
        out_args = dict(base_args, num_frames=nf, fps=info["fps"], has_audio=info["has_audio"])
        if meta.get("task"):
            out_args["task"] = meta["task"]
        if meta.get("input_images"):
            out_args["input_images"] = meta["input_images"]          # original and sent (transcoded) picture: sha256 and bytes
        if seed is None and meta.get("seed") is not None:
            out_args["seed"] = meta["seed"]                # the backend chose the seed: it is recorded so the clip can be reproduced
        ev = dict(type="gen_video", actor=actor, stage=stage, shot_id=shot_id, args=out_args,
                  result_ref=dict(path=self._rel(dst), sha256=osha, kind="video"), latency_s=time.time() - t0,
                  call_id=call_id, backend=self.ctx.backend, **self._ev_charge(actual),
                  ledger=self._ledger("gen_video", meta.get("endpoint", ep), {"seconds": seconds}, base_args["prompt_sha256"],
                                      osha, meta.get("request_id"), **dict(led or {}, **({"input_images": meta["input_images"]} if meta.get("input_images") else {}))))
        row = self.store.emit(extra + [ev])[-1]
        self._save_prompt(row["seq"], call_id, prompt_s)
        if key:
            self.store.set_last(key, call_id, "ok")
        return self._result(call_id, row, True, dict(seed=out_args["seed"], seconds=seconds, num_frames=nf, fps=info["fps"],
                                                     output_sha256=osha, size=[info["width"], info["height"]], has_audio=info["has_audio"],
                                                     task=task, cost_unit=unit, gpu_seconds=(actual if unit == "gpu_second" else None),
                                                     infra_retry=bool(_infra)), out=dst)

    def _ev_charge(self, amount: float) -> dict:
        c = self._charge(amount)
        return dict(cost_usd=c["cost"], **({"gpu_seconds": c["gpu_s"]} if "gpu_s" in c else {}))

    def _charge(self, amount: float) -> dict:
        """Event fields for an amount in the backend's unit: dollars go to cost_usd, GPU seconds to gpu_seconds (cost_usd stays 0)."""
        if self.cost_unit == "gpu_second":
            return dict(cost=0.0, gpu_s=amount)
        return dict(cost=amount)

    # ------------------------------------------------------------------ frames and views
    def _view_fail(self, mode, actor, shot_id, call_id, code, msg, t0, src_sha=None):
        return self._fail("view", actor, None, shot_id, call_id, code, msg, dict(mode=mode, source_sha256=src_sha), "other",
                          "bus", {}, None, t0)

    def _next_frame_index(self, stem: str) -> int:
        return len(list((self.story_dir / "frames").glob(f"{stem}_f*.png")))

    @staticmethod
    def _grab(v: Path, t: float, out: Path):
        out.parent.mkdir(parents=True, exist_ok=True)
        r = _ff(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(v), "-frames:v", "1", str(out)], 120)
        if r.returncode != 0 or not out.is_file():
            raise ValueError("frame extraction failed")

    def extract_frame(self, video: str, frac: float = 0.5, t_seconds: Optional[float] = None, out: Optional[str] = None,
                      shot_id: Optional[str] = None, actor: Optional[str] = None) -> dict:
        t0, call_id, actor = time.time(), new_call_id(), actor or self._actor
        v = self._p(video)
        if not v.is_file():
            return self._view_fail("frame", actor, shot_id, call_id, "FILE_NOT_FOUND", f"video not found: {v.name}", t0)
        try:
            info = probe_video(v)
        except Exception:
            return self._view_fail("frame", actor, shot_id, call_id, "OUTPUT_INVALID", "video is unplayable", t0, sha256_file(v))
        dur = info["duration_s"]
        t = t_seconds if t_seconds is not None else min(max(float(frac), 0.0), 1.0) * dur
        t = min(max(t, 0.0), max(dur - 0.05, 0.0))
        m = SHOT_RE.search(v.stem)
        shot_id = shot_id or (m.group(1) if m else None)
        o = self._p(out) if out else self.story_dir / "frames" / f"{v.stem}_f{self._next_frame_index(v.stem):02d}.png"
        if out and o.exists():
            return self._view_fail("frame", actor, shot_id, call_id, "OUTPUT_EXISTS", EXISTS_MSG, t0, sha256_file(v))
        try:
            self._grab(v, t, o)
        except Exception:
            return self._view_fail("frame", actor, shot_id, call_id, "BACKEND_ERROR", "frame extraction failed", t0, sha256_file(v))
        osha = sha256_file(o)
        ev = dict(type="view", actor=actor, shot_id=shot_id, args=dict(mode="frame", source_sha256=sha256_file(v), t_seconds=round(t, 3),
                  n_frames=1), result_ref=dict(path=self._rel(o), sha256=osha, kind="image"), latency_s=time.time() - t0,
                  call_id=call_id, backend="none", ledger=self._ledger("other", "bus", {}, None, osha))
        row = self.store.emit([ev])[0]
        return self._result(call_id, row, True, dict(t_seconds=round(t, 3), output_sha256=osha), out=o)

    def view_frames(self, sources, n: int = 8, cols: int = 4, width: int = 480, shot_id: Optional[str] = None,
                    actor: Optional[str] = None) -> dict:
        from PIL import Image, ImageDraw, ImageFont
        t0, call_id, actor = time.time(), new_call_id(), actor or self._actor
        srcs = [sources] if isinstance(sources, (str, Path)) else list(sources)
        paths = [self._p(s) for s in srcs]
        if not paths or any(not p.is_file() for p in paths):
            return self._view_fail("sheet", actor, shot_id, call_id, "FILE_NOT_FOUND", "a source file was not found", t0)
        if not 1 <= n <= 24:
            return self._view_fail("sheet", actor, shot_id, call_id, "INVALID_ARGUMENT", "n must be between 1 and 24", t0)
        tmp = Path(tempfile.mkdtemp(prefix="busview_"))
        try:
            frames, times = [], []
            if len(paths) == 1 and paths[0].suffix.lower() in VIDEO_EXT:
                v = paths[0]
                dur = probe_video(v)["duration_s"]
                m = SHOT_RE.search(v.stem)
                shot_id = shot_id or (m.group(1) if m else None)
                base = self._next_frame_index(v.stem)
                for i in range(n):
                    t = min((i + 0.5) / n * dur, max(dur - 0.05, 0.0))
                    fp = self.story_dir / "frames" / f"{v.stem}_f{base + i:02d}.png"
                    self._grab(v, t, fp)
                    frames.append(fp)
                    times.append(round(t, 3))
                src_sha = sha256_file(v)
            else:
                frames = paths
                src_sha = sha256_str("".join(sha256_file(p) for p in paths))
            ims = []
            for p in frames:
                im = Image.open(p).convert("RGB")
                ims.append(im.resize((width, max(1, int(im.height * width / im.width)))))
            hh = max(i.height for i in ims)
            cols = max(1, min(cols, len(ims)))
            rows = -(-len(ims) // cols)
            sheet = Image.new("RGB", (cols * width, rows * hh + 28), (255, 255, 255))
            d = ImageDraw.Draw(sheet)
            for i, im in enumerate(ims):
                sheet.paste(im, ((i % cols) * width, (i // cols) * hh))
            code = new_call_id()[:6].upper()
            d.text((6, rows * hh + 8), f"bus view {call_id}   code {code}", fill=(0, 0, 0), font=ImageFont.load_default())
            o = self.story_dir / "views" / f"{call_id}.png"
            sheet.save(o)
        except Exception:
            return self._view_fail("sheet", actor, shot_id, call_id, "BACKEND_ERROR", "could not build the contact sheet", t0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        osha = sha256_file(o)
        self.store.put_view(call_id, dict(code_sha256=sha256_str(code), shot_id=shot_id, sheet_sha256=osha, t_unix=time.time()))
        args = dict(mode="sheet", source_sha256=src_sha, n_frames=len(ims))
        if times:
            args["frame_times"] = times
        ev = dict(type="view", actor=actor, shot_id=shot_id, args=args, result_ref=dict(path=self._rel(o), sha256=osha, kind="contact_sheet"),
                  latency_s=time.time() - t0, call_id=call_id, backend="none", ledger=self._ledger("other", "bus", {}, None, osha))
        row = self.store.emit([ev])[0]
        return self._result(call_id, row, True, dict(n_frames=len(ims), frame_times=times,
                            ack_hint=f"Read the sheet image, then call ack with the 6-character code printed in its footer (call_id={call_id})."), out=o)

    def ack_view(self, call_id: str, code: str, actor: Optional[str] = None) -> dict:
        t0, new_id, actor = time.time(), new_call_id(), actor or self._actor
        info = self.store.snapshot()["views"].get(call_id)
        if info is None:
            return self._view_fail("ack", actor, None, new_id, "INVALID_ARGUMENT", "no contact sheet with that call_id", t0)
        match = sha256_str(str(code).strip().upper()) == info["code_sha256"]
        ev = dict(type="view", actor=actor, shot_id=info.get("shot_id"),
                  args=dict(mode="ack", source_sha256=info["sheet_sha256"], ack_match=bool(match), ref_call_id=call_id),
                  latency_s=0.0, call_id=new_id, backend="none", ledger=self._ledger("other", "bus"))
        row = self.store.emit([ev])[0]
        return self._result(new_id, row, True, dict(match=bool(match)))

    # ------------------------------------------------------------------ notes, concat, submit
    def note(self, kind: str, data: Optional[dict] = None, text: Optional[str] = None, shot_id: Optional[str] = None,
             actor: Optional[str] = None, stage: Optional[str] = None) -> dict:
        t0, call_id, actor = time.time(), new_call_id(), actor or self._actor
        data = data or {}
        if kind not in NOTE_KIND_TYPE:
            return self._fail("plan", actor, stage, shot_id, call_id, "INVALID_ARGUMENT", f"kind must be one of {sorted(NOTE_KIND_TYPE)}",
                              dict(kind="other", n_shots=None, text_sha256=None, text_chars=0), "other", "bus", {}, None, t0)
        typ = NOTE_KIND_TYPE[kind]
        body = text if text is not None else canon(data)
        if typ == "plan":
            ns = data.get("n_shots")
            args = dict(kind=kind if kind in ("plan", "decision") else "other", n_shots=ns if isinstance(ns, int) else None,
                        text_sha256=sha256_str(body), text_chars=len(body), data=data)
        elif typ == "check":
            verdict = data.get("verdict", "unknown")
            args = dict(verdict=verdict, target_shot=data.get("shot") or data.get("target_shot") or shot_id)
            if "criterion" in data:
                args["criterion"] = data["criterion"]
            extra = {k: v for k, v in data.items() if k not in ("verdict", "shot", "target_shot", "criterion")}
            if extra:
                args["data"] = extra
            shot_id = shot_id or args["target_shot"]
        else:
            shots = data.get("shots") or ([shot_id] if shot_id else ["all"])
            cstatus = data.get("status", "done")
            if cstatus not in ("done", "delivered_degraded"):
                return self._fail("claim", actor, stage, shot_id, call_id, "INVALID_ARGUMENT",
                                  "claim status must be 'done' or 'delivered_degraded'", dict(shots=[str(shot_id or "unknown")]), "other", "bus", {}, None, t0)
            args = dict(shots=shots, status=cstatus)
        if len(json.dumps(args, ensure_ascii=True)) > 2000:
            return self._fail(typ, actor, stage, shot_id, call_id, "INVALID_ARGUMENT",
                              "data too long: trace args must serialize to at most 2000 characters",
                              dict(self._min_args(typ)), "other", "bus", {}, None, t0)
        ev = dict(type=typ, actor=actor, stage=stage, shot_id=shot_id, args=args, latency_s=0.0, call_id=call_id, backend="none",
                  ledger=self._ledger("other", "bus"))
        try:
            row = self.store.emit([ev])[0]
        except TraceError as e:
            return self._fail(typ, actor, stage, shot_id, call_id, "INVALID_ARGUMENT", str(e), dict(self._min_args(typ)),
                              "other", "bus", {}, None, t0)
        return self._result(call_id, row, True)

    @staticmethod
    def _min_args(typ: str) -> dict:
        return dict(plan=dict(kind="other", n_shots=None, text_sha256=None, text_chars=0), check=dict(verdict="unknown", target_shot=None),
                    claim=dict(shots=["unknown"])).get(typ, {})

    def concat(self, clips: list, out: str = "final.mp4", actor: Optional[str] = None) -> dict:
        """ffmpeg concat (re-encode to the common format). Cost 0. Ledger row only, no trace row."""
        t0, call_id = time.time(), new_call_id()
        paths = [self._p(c) for c in clips]
        dst = self._p(out)

        def fail(code, msg):
            lrow = dict(schema="uvah.ledger/0.1", seq=None, call_id=call_id, tool="other", endpoint="bus.concat", status="error",
                        error_code=code, cost_usd=0.0, units={}, run_id=self.ctx.run_id, condition=self.ctx.condition, story=self.ctx.story,
                        backend="none", shot_id=None, latency_s=round(time.time() - t0, 3), prompt_sha256=None, output_sha256=None, request_id=None)
            self.store.ledger_only(lrow)
            return dict(ok=False, status="error", error_code=code, error_message=msg, call_id=call_id, seq=None, cost_usd=0.0,
                        cum_cost_usd=self.store.snapshot()["cum_usd"], output_path=None, latency_s=lrow["latency_s"])
        if not paths:
            return fail("INVALID_ARGUMENT", "no clips given")
        if dst.exists():
            return fail("OUTPUT_EXISTS", EXISTS_MSG)
        for p in paths:
            if not p.is_file():
                return fail("FILE_NOT_FOUND", f"clip not found: {p.name}")
        try:
            infos = [probe_video(p) for p in paths]
        except Exception:
            return fail("OUTPUT_INVALID", "a clip is unplayable")
        audio = all(i["has_audio"] for i in infos)
        if self.backend.video_capabilities().get("has_audio") and not audio:         # v0.17 audio backends: never drop sound silently
            return fail("OUTPUT_INVALID", "this backend produces audio but at least one clip has none; concat was refused")
        msg = tools_missing()
        if msg:
            return fail("INTERNAL_ERROR", msg)
        w, h = self.backend.size
        tmp = Path(tempfile.mkdtemp(prefix="busconcat_"))
        try:
            lst = tmp / "list.txt"
            lst.write_text("".join("file '" + p.resolve().as_posix().replace("'", "'\\''") + "'\n" for p in paths), encoding="utf-8")
            dst.parent.mkdir(parents=True, exist_ok=True)
            cmd = ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                   "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={self.backend.fps},format=yuv420p",
                   "-c:v", "libx264", "-crf", "20", "-preset", "veryfast"] + (["-c:a", "aac"] if audio else ["-an"]) + [str(dst)]
            r = _ff(cmd, 900)
            if r.returncode != 0 or not dst.is_file():
                return fail("BACKEND_ERROR", "ffmpeg concat failed")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if audio:                                     # the written film must really carry the sound: check, never assume
            try:
                kept = probe_video(dst)["has_audio"]
            except Exception:
                kept = False
            if not kept:
                dst.unlink(missing_ok=True)
                return fail("OUTPUT_INVALID", "the concatenated film has no audio stream although every input clip has one; it was removed")
        osha = sha256_file(dst)
        lrow = dict(schema="uvah.ledger/0.1", seq=None, call_id=call_id, tool="other", endpoint="bus.concat", status="ok", error_code=None,
                    cost_usd=0.0, units={"clips": len(paths)}, run_id=self.ctx.run_id, condition=self.ctx.condition, story=self.ctx.story,
                    backend="none", shot_id=None, latency_s=round(time.time() - t0, 3), prompt_sha256=None, output_sha256=osha,
                    request_id=None, inputs_sha256=[sha256_file(p) for p in paths])
        self.store.ledger_only(lrow)
        return dict(ok=True, status="ok", error_code=None, error_message=None, call_id=call_id, seq=None, cost_usd=0.0,
                    cum_cost_usd=self.store.snapshot()["cum_usd"], output_path=self._rel(dst), latency_s=lrow["latency_s"],
                    output_sha256=osha, duration_s=round(probe_video(dst)["duration_s"], 3))

    def submit_final(self, path: str = "final.mp4", n_shots: Optional[int] = None, actor: Optional[str] = None) -> dict:
        t0, call_id, actor = time.time(), new_call_id(), actor or self._actor
        p = self._p(path)
        args0 = dict(final_path=self._rel(p), final_sha256=None, n_shots=n_shots)
        fail = lambda code, msg: self._fail("submit", actor, None, None, call_id, code, msg, args0, "other", "bus", {}, None, t0)
        if not p.is_file():
            return fail("FILE_NOT_FOUND", "final film not found")
        if any(json.loads(l)["type"] == "submit" and json.loads(l)["status"] == "ok" for l in self._trace_lines()):
            return fail("INVALID_ARGUMENT", "a film was already submitted in this run")
        try:
            info = probe_video(p)
        except Exception:
            return fail("OUTPUT_INVALID", "final film is unplayable")
        sha = sha256_file(p)
        if n_shots is None:
            rows = [json.loads(l) for l in self._ledger_lines()]
            n_shots = len({r["shot_id"] for r in rows if r.get("shot_id") and r["tool"] == "gen_video" and r["status"] == "ok"})
        ev = dict(type="submit", actor=actor, args=dict(final_path=self._rel(p), final_sha256=sha, n_shots=n_shots,
                  duration_s=round(info["duration_s"], 3)), result_ref=dict(path=self._rel(p), sha256=sha, kind="video"),
                  latency_s=time.time() - t0, call_id=call_id, backend="none", ledger=self._ledger("other", "bus", {}, None, sha))
        row = self.store.emit([ev])[0]
        self.finish_meta()
        return self._result(call_id, row, True, dict(output_sha256=sha, duration_s=round(info["duration_s"], 3)), out=p)

    def record_llm(self, result, type: str, actor: str, args: dict, stage: Optional[str] = None, shot_id: Optional[str] = None,
                   note: Optional[str] = None) -> dict:
        """Log one shim call (LLMResult or its dict) as a trace event of the given type, with tokens and an `llm` ledger row.
        `args` must carry the type's required keys (e.g. plan: kind, n_shots, text_sha256, text_chars). Cost is 0.0 (subscription)."""
        r = result.to_dict() if hasattr(result, "to_dict") else dict(result)
        call_id = new_call_id()
        tokens = r.get("usage") or dict(input=0, output=0, cache_read=0, cache_write=0)
        if not r.get("usage_available", True):
            note = ((note + "; ") if note else "") + "tokens_unavailable"
        code = None if r.get("ok") else (r.get("error_code") or "LLM_INTERNAL_ERROR")
        ev = dict(type=type, actor=actor, stage=stage, shot_id=shot_id, args=args, status="ok" if r.get("ok") else "error",
                  error_code=code, tokens=tokens, latency_s=r.get("latency_s", 0.0), call_id=call_id, backend="none",
                  note=(note or None) and note[:300],
                  ledger=self._ledger("llm", "claude-p:" + (r.get("model") or "unknown"),
                                      {"input": tokens["input"] + tokens["cache_read"] + tokens["cache_write"], "output": tokens["output"]}))
        row = self.store.emit([ev])[0]
        return self._result(call_id, row, bool(r.get("ok")), msg=r.get("error_message"))

    def _trace_lines(self):
        return self.store.trace_path.read_text(encoding="utf-8").splitlines() if self.store.trace_path.exists() else []

    def _ledger_lines(self):
        return self.store.ledger_path.read_text(encoding="utf-8").splitlines() if self.store.ledger_path.exists() else []

    def _note_region_in_meta(self):
        """Label only: write the Wan region and host of the video role into meta.json (when the backend has several regions)."""
        mp = self.story_dir / "meta.json"
        if mp.exists() and hasattr(self.backend, "route_info"):
            try:
                m = json.loads(mp.read_text(encoding="utf-8"))
                m.update(self.backend.route_info("video"))
                mp.write_text(json.dumps(m, indent=1), encoding="utf-8")
            except (OSError, ValueError):
                pass

    def finish_meta(self):
        mp = self.story_dir / "meta.json"
        if mp.exists():
            m = json.loads(mp.read_text(encoding="utf-8"))
            m["finished_at"] = now()[0]
            m.update(self._unit_meta())
            mp.write_text(json.dumps(m, indent=1), encoding="utf-8")

    def _unit_meta(self) -> dict:
        """Facts for meta.json (v0.17): cost unit, GPU seconds, seeds and tasks of the video calls, video role capabilities."""
        s = self.store.snapshot()
        seeds, tasks = [], {}
        for l in self._trace_lines():
            r = json.loads(l)
            if r["type"] == "gen_video" and r["status"] == "ok":
                seeds.append(dict(shot_id=r.get("shot_id"), seed=r["args"].get("seed"), task=r["args"].get("task", "fl2va")))
                tasks[r["args"].get("task", "fl2va")] = tasks.get(r["args"].get("task", "fl2va"), 0) + 1
        d = dict(cost_unit=self.cost_unit, video_seeds=seeds, video_tasks_used=tasks, video_capabilities=self.backend.video_capabilities())
        if hasattr(self.backend, "provenance"):          # role tiers, endpoints, pinned SGLang commit, checkpoint hashes (H3 backends)
            d["backend_provenance"] = self.backend.provenance()
        if self.cost_unit == "gpu_second":
            d.update(gpu_seconds=s.get("cum_gpu_s", 0.0), gpu_second_cap=self.budget_usd)
        return d

    def video_capabilities(self) -> dict:
        """What gen_video supports on the active backend (v0.17): tasks, seconds range, audio, reference images, short edge, cost unit."""
        return self.backend.video_capabilities()

    def ledger(self) -> dict:
        s = self.store.snapshot()
        d = dict(run_id=self.ctx.run_id, cum_usd=s["cum_usd"], reserved_usd=s["reserved_usd"], n_calls=s["n_calls"], seq=s["seq"],
                 per_shot=s["per_shot"], gen_calls=s.get("gen_calls", 0), max_gen_calls=self.max_gen_calls, budget_usd=self.budget_usd,
                 remaining_usd=money(self.budget_usd - s["reserved_usd"]), cost_unit=self.cost_unit)
        if self.cost_unit == "gpu_second":
            d.update(budget_usd=self.budget_image, remaining_usd=money(self.budget_image - s["reserved_usd"]), budget_gpu_s=self.budget_usd,
                     reserved_gpu_s=s.get("reserved_gpu_s", 0.0), cum_gpu_s=s.get("cum_gpu_s", 0.0),
                     remaining_gpu_s=money(self.budget_usd - s.get("reserved_gpu_s", 0.0)))
        return d
