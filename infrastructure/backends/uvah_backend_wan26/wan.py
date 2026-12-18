"""Wan 2.6 adapter implementing uvah_bus.backends.base.Backend (contract section 2.8)."""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import subprocess
import http.client
import queue
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from uvah_bus.backends.base import Backend

from . import minimax
from uvah_bus.common import BackendError

REGION_ENV = "UVAH_WAN_REGION"       # "intl" (default) or "cn" (backup tier)
DEFAULT_REGION = "intl"
BASE_URL_ENV = "DASHSCOPE_BASE_URL"  # optional override
CONNECT_TIMEOUT_S = 10.0          # per address; all addresses of the host are tried AT THE SAME TIME, the first that connects wins
_ADDR_CACHE: dict = {}            # host -> (ip, expiry): the address that worked last, kept 5 minutes
_ADDR_TTL_S = 300.0


def _race_connect(host: str, port: int, timeout: float):
    """Connect to `host`: the cached address first (short try), else every resolved address in parallel; the first connection wins.
    A dead address costs nothing extra instead of one full timeout each (urllib tries them one after the other)."""
    limit = max(1.0, min(CONNECT_TIMEOUT_S, float(timeout or CONNECT_TIMEOUT_S)))
    hit = _ADDR_CACHE.get(host)
    if hit and hit[1] > time.time():
        try:
            return socket.create_connection((hit[0], port), timeout=limit)
        except OSError:
            _ADDR_CACHE.pop(host, None)
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addrs = list(dict.fromkeys(i[4][0] for i in infos))
    q: queue.Queue = queue.Queue()
    done = threading.Event()

    def worker(ip):
        try:
            sk = socket.create_connection((ip, port), timeout=limit)
        except OSError as e:
            q.put((ip, None, e))
            return
        if done.is_set():
            sk.close()
        else:
            q.put((ip, sk, None))
    for ip in addrs:
        threading.Thread(target=worker, args=(ip,), daemon=True).start()
    last = None
    for _ in addrs:
        ip, sk, err = q.get()
        if sk is not None:
            done.set()
            _ADDR_CACHE[host] = (ip, time.time() + _ADDR_TTL_S)
            return sk
        last = err
    raise last or socket.timeout("timed out")


class _RaceConn(http.client.HTTPSConnection):
    def connect(self):
        sock = _race_connect(self.host, self.port, self.timeout)          # connect and handshake run under the short limit (sock timeout = CONNECT_TIMEOUT_S)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        self.sock.settimeout(self.timeout)                                  # then the long limit for sending the body


class _RaceHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_RaceConn, req, context=self._context)


_OPENER = urllib.request.build_opener(_RaceHandler(context=ssl.create_default_context()))

REGIONS = {
    "cn": dict(key_env="DASHSCOPE_CN_API_KEY", base="https://dashscope.aliyuncs.com", image=0.028671,
               video={("720P", True): 0.043006, ("720P", False): 0.021503, ("1080P", True): 0.071676, ("1080P", False): 0.035838}),
    "intl": dict(key_env="DASHSCOPE_API_KEY", base="https://dashscope-intl.aliyuncs.com", image=0.03,
                 video={("720P", True): 0.05, ("720P", False): 0.025, ("1080P", True): 0.075, ("1080P", False): 0.0375}),
}
KEY_ENV = REGIONS["cn"]["key_env"]   # class-level default; the instance sets its own
VIDEO_MODEL = "wan2.6-i2v-flash"
IMAGE_MODEL = "wan2.6-image"
VIDEO_PATH = "/api/v1/services/aigc/video-generation/video-synthesis"
IMAGE_PATH = "/api/v1/services/aigc/image-generation/generation"
TASK_PATH = "/api/v1/tasks/"

# Prices (USD) per region are in REGIONS, from the official pricing page.

BLOCK_CODES = {"DataInspectionFailed", "data_inspection_failed", "IPInfringementSuspect"}
# Default negative prompt: the models sometimes paint Chinese signs on their own; every film must be English-only.
DEFAULT_NEGATIVE = ("Chinese characters, Chinese text, written words, letters, readable signs, captions, subtitles, logo, watermark")
TRUNCATED_RETRIES = 2            # extra attempts for the truncated-task fault
IMAGE_DEADLINE_S = 600.0          # hard cap for one image() call, including internal repeats and the download
VIDEO_DEADLINE_S = 1200.0         # hard cap for one video() call, including the download and conversion
POLL_BACKOFF_MAX_S = 30.0         # longest pause between polls after failed polls
POST_TIMEOUT_S = 300.0            # a submit carries the picture as base64; allow for the uplink time
HTTP_TIMEOUT_S = 30.0             # cap for one socket operation of a submit or poll (the host has 4 addresses: a dead network costs up to 4 x this to connect)
MAX_REFS = 4                      # wan2.6-image editing mode accepts 1..4 input images
MAX_IMAGE_BYTES = 10 * 1024 * 1024


def classify_error(http_status: int | None, code: str | None, message: str | None, request_id: str | None = None) -> BackendError:
    """Map a provider error to a bus BackendError. Safety blocks are never retried or rewritten."""
    code = code or ""
    msg = (message or code or f"HTTP {http_status}")[:200]
    if code in BLOCK_CODES or "DataInspection" in code or "IPInfringement" in code:
        return BackendError("CONTENT_BLOCKED", f"provider safety filter rejected the request ({code})", billed=False, request_id=request_id)
    if http_status == 429 or code.startswith("Throttling") or code == "LimitRequests":
        return BackendError("RATE_LIMITED", f"provider rate limit ({code or 429})", billed=False, request_id=request_id)
    if "Unpurchased" in code or "Unactivated" in code:
        return BackendError("BACKEND_ERROR", f"model service is not activated for this key/region ({code})", billed=False,
                            request_id=request_id)
    if http_status in (401, 403) or code in ("InvalidApiKey", "AccessDenied", "Unauthorized"):
        return BackendError("MISSING_API_KEY", f"provider rejected the credentials ({code or http_status}); check the API key variable and region", billed=False,
                            request_id=request_id)
    if http_status == 400 and code.startswith("InvalidParameter"):
        return BackendError("INVALID_ARGUMENT", f"provider rejected a parameter: {msg}", billed=False, request_id=request_id)
    return BackendError("BACKEND_ERROR", f"provider error {code or http_status}: {msg}", request_id=request_id)


JPEG_QUALITY, JPEG_QUALITY_BIG, JPEG_BIG_BYTES = 92, 88, 400_000
BIG_BODY_BYTES = 300_000          # a submit with a larger body needs an upload permit (all processes and windows share the slow uplink)
UPLOAD_SLOTS_BY_REGION = {"cn": 2, "intl": 4}      # at most this many big submits in flight at one time (set by main); env UVAH_WAN_UPLOAD_SLOTS overrides
UPLOAD_WAIT_S = 600.0


def _upload_pool(region: str = "cn"):
    from uvah_bus.common import SHARED_RUNTIME
    from uvah_bus.slots import SlotPool
    return SlotPool(Path(os.environ.get("UVAH_WAN_UPLOAD_DIR") or (SHARED_RUNTIME / "wan_upload_slots")),
                    int(os.environ.get("UVAH_WAN_UPLOAD_SLOTS") or UPLOAD_SLOTS_BY_REGION.get(region, 2)), stale_s=1800.0)


def _data_uri(p: Path) -> str:
    """Plain data URI of the file as it is (kept for tools; the adapter itself sends `_prepared_image`)."""
    mime = mimetypes.guess_type(str(p))[0] or "image/png"
    return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode("ascii")


def _prepared_image(p: Path, jpeg: bool = True) -> tuple[str, dict]:
    """With jpeg=False (region intl) the file is sent unchanged as a data URI (record: sent = original). With jpeg=True the picture as sent to DashScope: JPEG quality 92 (88 when the result is over 400 kB), no resizing, as a base64 data URI.
    Returns (data URI, record) where the record holds the original and the sent file's sha256 and byte counts (written to the trace and the ledger by the bus)."""
    import hashlib
    import io

    from PIL import Image
    raw = Path(p).read_bytes()
    if not jpeg:
        sha = hashlib.sha256(raw).hexdigest()
        return _data_uri(Path(p)), dict(original_sha256=sha, original_bytes=len(raw), sent_sha256=sha, sent_bytes=len(raw), sent_format="original", jpeg_quality=None)
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
    except Exception:
        raise BackendError("INVALID_ARGUMENT", "input picture cannot be decoded as an image", billed=False) from None
    if im.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", im.size, (255, 255, 255))
        im = im.convert("RGBA")
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    q = JPEG_QUALITY
    for q in (JPEG_QUALITY, JPEG_QUALITY_BIG):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q)
        if buf.tell() <= JPEG_BIG_BYTES:
            break
    data = buf.getvalue()
    rec = dict(original_sha256=hashlib.sha256(raw).hexdigest(), original_bytes=len(raw), sent_sha256=hashlib.sha256(data).hexdigest(),
               sent_bytes=len(data), sent_format="JPEG", jpeg_quality=q, size=list(im.size))
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii"), rec


def _urlopen(req, timeout):
    return _OPENER.open(req, timeout=timeout) if req.full_url.startswith("https://") else urllib.request.urlopen(req, timeout=timeout)


class WanBackend(Backend):
    name = "real"
    endpoint_image = IMAGE_MODEL
    endpoint_video = VIDEO_MODEL
    fps = 24
    size = (1280, 704)
    video_seconds_allowed = ()          # any integer in [min_seconds, max_seconds]
    min_seconds = 2.0
    max_seconds = 15.0
    key_env = KEY_ENV

    def __init__(self, resolution: str = "720P", audio: bool = False, prompt_extend: bool = False,
                 poll_video_s: float = 15.0, poll_image_s: float = 5.0, region: str | None = None, **_):
        self.region = region or os.environ.get(REGION_ENV, DEFAULT_REGION)
        if self.region not in REGIONS:
            raise ValueError("region must be 'cn' or 'intl'")
        self._r = REGIONS[self.region]
        self.key_env = self._r["key_env"]
        # Text-to-image channel: "minimax" (default) or "wan". Reference/edit calls always use wan2.6-image.
        self.t2i_channel = os.environ.get("UVAH_T2I_CHANNEL", "minimax")
        if self.t2i_channel not in ("minimax", "wan"):
            raise ValueError("UVAH_T2I_CHANNEL must be 'minimax' or 'wan'")
        if resolution not in ("720P", "1080P"):
            raise ValueError("resolution must be 720P or 1080P")
        self.resolution, self.audio, self.prompt_extend = resolution, bool(audio), bool(prompt_extend)
        self.poll_video_s, self.poll_image_s = poll_video_s, poll_image_s
        self.base_url = os.environ.get(BASE_URL_ENV, self._r["base"]).rstrip("/")

    # ---------------------------------------------------------------- capabilities / pricing / readiness
    image_default_size = (1280, 704)
    max_reference_images = MAX_REFS
    supports_edit = True

    def image_capabilities(self) -> dict:
        # Union of both channels: exact range limits that both accept (multiples of 16 satisfy MiniMax's multiple of 8
        # and Wan's multiple of 16). Wan edit mode adds a total-pixel rule that image() checks and reports as UNSUPPORTED_SIZE.
        return dict(default_size=[1280, 704], ranges=dict(min_w=512, max_w=2048, min_h=512, max_h=2048, multiple_of=16),
                    max_reference_images=MAX_REFS, supports_edit=True)

    def route_info(self, kind: str, n_refs: int = 0) -> dict:
        """Label only: region and host a call goes to (recorded in trace args, ledger rows and meta.json)."""
        from urllib.parse import urlparse
        if kind == "image" and n_refs == 0 and self.t2i_channel == "minimax":
            return dict(region="n/a (MiniMax image-01)", endpoint_host=urlparse(minimax.os.environ.get(minimax.BASE_URL_ENV, minimax.DEFAULT_BASE)).hostname)
        return dict(region=self.region, endpoint_host=urlparse(self.base_url).hostname)

    def image_endpoint(self, n_refs: int = 0) -> str:
        """Name of the channel an image call with n_refs references uses (label for the ledger; no behaviour depends on it)."""
        return "minimax:image-01" if (n_refs == 0 and self.t2i_channel == "minimax") else IMAGE_MODEL

    def price_image(self, n_refs: int | None = None) -> float:
        """Estimated USD per image. Without n_refs the conservative (Wan) price is returned."""
        if n_refs == 0 and self.t2i_channel == "minimax":
            return minimax.PRICE_USD
        return self._r["image"]

    def price_video(self, seconds: float) -> float:
        return self._r["video"][(self.resolution, self.audio)] * float(seconds)

    def check_ready(self) -> str | None:
        return None if os.environ.get(self.key_env) else f"environment variable {self.key_env} is not set"

    # ---------------------------------------------------------------- http helpers
    def _request(self, method: str, path: str, body: dict | None, async_hdr: bool, timeout: float) -> dict:
        """One HTTP request; `timeout` is the caller's remaining time (never more than HTTP_TIMEOUT_S, never less than 1 s)."""
        timeout = max(1.0, min(POST_TIMEOUT_S if method == "POST" else HTTP_TIMEOUT_S, timeout))
        key = os.environ.get(self.key_env)
        if not key:
            raise BackendError("MISSING_API_KEY", f"environment variable {self.key_env} is not set")
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if async_hdr:
            headers["X-DashScope-Async"] = "enable"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        pool = handle = None
        if method == "POST" and data is not None and len(data) > BIG_BODY_BYTES:
            pool = _upload_pool(self.region)
            try:
                handle, _waited = pool.acquire(UPLOAD_WAIT_S)       # first come, first served across processes; polls do not take a permit
            except Exception:
                raise BackendError("BACKEND_TIMEOUT", "no upload permit within the wait limit; nothing was sent", billed=False) from None
        try:
            with _urlopen(req, timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                j = json.loads(e.read().decode("utf-8"))
            except Exception:
                j = {}
            raise classify_error(e.code, j.get("code"), j.get("message"), j.get("request_id")) from None
        except urllib.error.URLError as e:
            # raised while connecting / sending: the request did not reach the provider, so nothing was created or charged and a retry is safe
            timed_out = "timed out" in str(e).lower()
            raise BackendError("BACKEND_TIMEOUT" if timed_out else "BACKEND_ERROR",
                               "network timeout before the request was sent" if timed_out else f"network error: {type(e).__name__}",
                               billed=False) from None
        except (TimeoutError, OSError) as e:
            # raised while waiting for the answer: the request may have arrived
            timed_out = isinstance(e, TimeoutError) or "timed out" in str(e).lower()
            if method == "POST":
                err = BackendError("BACKEND_TIMEOUT", "PROVIDER_TIMEOUT: the submit was sent but no answer came; a task may exist (check the DashScope task list "
                                   f"from {time.strftime('%H:%M:%SZ', time.gmtime())}); it is never resubmitted", billed=True)
                err.provider_timeout, err.may_be_charged, err.task_id = True, True, None
                raise err from None
            raise BackendError("BACKEND_TIMEOUT" if timed_out else "BACKEND_ERROR",
                               "network timeout" if timed_out else f"network error: {type(e).__name__}") from None
        except json.JSONDecodeError:
            raise BackendError("BACKEND_ERROR", "provider returned a non-JSON response") from None
        finally:
            if handle is not None:
                pool.release(handle)

    def _run_task(self, path: str, body: dict, poll_s: float, deadline: float) -> tuple[dict, str | None]:
        """Submit a task and poll it until `deadline` (absolute time.time() value). Polling interval is `poll_s`."""
        j = self._request("POST", path, body, True, deadline - time.time())
        out = j.get("output") or {}
        task_id, rid = out.get("task_id"), j.get("request_id")
        if not task_id:
            raise classify_error(None, j.get("code"), j.get("message"), rid)
        failures = 0
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise self._timeout_error(task_id, rid)
            time.sleep(min(poll_s if not failures else min(POLL_BACKOFF_MAX_S, poll_s * (2 ** min(failures, 6))), remaining))
            try:
                j = self._request("GET", TASK_PATH + task_id, None, False, deadline - time.time())
            except BackendError as e:
                if e.code in ("BACKEND_TIMEOUT", "BACKEND_ERROR"):
                    failures += 1             # the task exists: keep polling the SAME id until the total deadline, with growing pauses (max 30 s)
                    continue
                # authentication / rate limit while the task is already submitted: stop, but keep it recoverable and billed
                err = BackendError(e.code, f"{e.message} (while polling task {task_id}; the task exists and may be charged; recover with uvah_backend_wan26.recover)",
                                   billed=True, request_id=rid)
                err.provider_timeout, err.may_be_charged, err.task_id = True, True, task_id
                raise err from None
            failures = 0
            out = j.get("output") or {}
            st = out.get("task_status")
            if st == "SUCCEEDED":
                return out, rid
            if st in ("FAILED", "CANCELED", "UNKNOWN"):
                raise classify_error(None, out.get("code"), out.get("message"), rid)

    @staticmethod
    def _timeout_error(task_id: str, rid: str | None) -> BackendError:
        """PROVIDER_TIMEOUT: the task did not finish before the deadline. The task was submitted, so the provider MAY still run
        and charge it (not confirmed either way; failed or unfinished Wan tasks appear unbilled). Recorded as billed (conservative)."""
        e = BackendError("BACKEND_TIMEOUT", f"PROVIDER_TIMEOUT: task {task_id} did not finish before the deadline; "
                         "the provider may still run and charge it", billed=True, request_id=rid)
        e.provider_timeout, e.may_be_charged, e.task_id = True, True, task_id
        return e

    def _download(self, url: str, dst: Path, timeout: float):
        try:
            with urllib.request.urlopen(url, timeout=max(1.0, timeout)) as r:
                dst.write_bytes(r.read())
        except Exception as e:
            raise BackendError("OUTPUT_INVALID", f"result download failed: {type(e).__name__}") from None

    # ---------------------------------------------------------------- image
    def image(self, prompt: str, refs: list[Path], seed: int | None, out: Path, params: dict, timeout_s: float) -> dict:
        w, h = (params.get("size") or self.image_default_size)
        limit = min(float(timeout_s), IMAGE_DEADLINE_S)
        deadline = time.time() + limit
        if not refs and self.t2i_channel == "minimax":
            return minimax.text_to_image(prompt, (int(w), int(h)), seed, out, limit)
        if w % 16 or h % 16 or not (768 * 768 <= w * h <= 2048 * 2048) or not (0.25 <= w / h <= 4):
            raise BackendError("UNSUPPORTED_SIZE", f"wan2.6-image does not support size {w}x{h} (multiple of 16, 0.59-4.19 MP, ratio 1:4 to 4:1)",
                               billed=False)
        if len(refs) > MAX_REFS:
            raise BackendError("INVALID_ARGUMENT", f"wan2.6-image accepts at most {MAX_REFS} reference images", billed=False)
        content = [{"text": prompt}]
        sent: list = []
        for r in refs:
            if r.stat().st_size > MAX_IMAGE_BYTES:
                raise BackendError("INVALID_ARGUMENT", "reference image larger than 10 MB", billed=False)
            uri, rec = _prepared_image(r, jpeg=self.region == "cn")
            sent.append(rec)
            content.append({"image": uri})
        parameters = {"size": f"{int(w)}*{int(h)}", "n": 1, "watermark": False, "prompt_extend": False,
                      "negative_prompt": params.get("negative_prompt", DEFAULT_NEGATIVE)[:500]}
        if refs:
            parameters["enable_interleave"] = False          # editing mode, 1..4 input images
        else:
            parameters.update(enable_interleave=True, max_images=1)   # text-to-image
        if seed is not None:
            parameters["seed"] = int(seed)
        body = {"model": IMAGE_MODEL, "input": {"messages": [{"role": "user", "content": content}]}, "parameters": parameters}
        # Provider fault seen in testing: a task is reported SUCCEEDED with finished=false and only a text fragment, no image
        # (usage image_count 0, not billed). The same request often works on repetition, so repeat it a bounded number of times.
        url, rid, attempt = None, None, 0
        for attempt in range(1 + TRUNCATED_RETRIES):
            try:
                res, rid = self._run_task(IMAGE_PATH, body, self.poll_image_s, deadline)
            except BackendError as e:
                if e.code == "BACKEND_ERROR" and "InternalError" in e.message:
                    e.billed = False          # documented: failed Wan image calls are not charged
                e.adapter_retries = attempt
                raise
            url = _find_image_url(res)
            if url:
                break
        if not url:
            err = BackendError("OUTPUT_INVALID", "task succeeded but returned no image URL" + _diagnose(res, rid, bool(refs)),
                               billed=False, request_id=rid)
            err.adapter_retries = attempt
            raise err
        self._download(url, out, deadline - time.time())
        return dict(endpoint=IMAGE_MODEL, request_id=rid, adapter_retries=attempt, input_images=sent)

    # ---------------------------------------------------------------- video
    def video(self, prompt: str, first_frame: Path, seconds: float, seed: int | None, out: Path, params: dict,
              timeout_s: float) -> dict:
        resolution = params.get("resolution", self.resolution)
        audio = bool(params.get("audio", self.audio))
        if resolution not in ("720P", "1080P"):
            raise BackendError("INVALID_ARGUMENT", "resolution must be 720P or 1080P", billed=False)
        if float(seconds) != int(seconds):
            raise BackendError("INVALID_ARGUMENT", "seconds must be a whole number", billed=False)
        if first_frame.stat().st_size > 20 * 1024 * 1024:
            raise BackendError("INVALID_ARGUMENT", "first frame larger than 20 MB", billed=False)
        parameters = {"resolution": resolution, "duration": int(seconds), "audio": audio, "watermark": False,
                      "prompt_extend": bool(params.get("prompt_extend", self.prompt_extend)),
                      "negative_prompt": params.get("negative_prompt", DEFAULT_NEGATIVE)[:500]}
        if seed is not None:
            parameters["seed"] = int(seed)
        img_uri, img_rec = _prepared_image(first_frame, jpeg=self.region == "cn")
        body = {"model": VIDEO_MODEL, "input": {"prompt": prompt, "img_url": img_uri}, "parameters": parameters}
        deadline = time.time() + min(float(timeout_s), VIDEO_DEADLINE_S)
        res, rid = self._run_task(VIDEO_PATH, body, self.poll_video_s, deadline)
        url = res.get("video_url")
        if not url:
            raise BackendError("OUTPUT_INVALID", "task succeeded but returned no video URL", request_id=rid)
        raw = out.with_suffix(".raw.mp4")
        self._download(url, raw, deadline - time.time())
        try:
            self._log_raw(raw, rid)
            self._normalize(raw, out, audio)
        finally:
            raw.unlink(missing_ok=True)
        return dict(endpoint=VIDEO_MODEL, request_id=rid, adapter_retries=0, input_images=[img_rec], fps=self.fps, seed=seed,
                    num_frames=int(round(float(seconds) * self.fps)))

    def _log_raw(self, raw: Path, rid: str | None):
        """Optional: append the provider's raw clip properties (fps, size, duration) to the file named by UVAH_WAN_RAWLOG."""
        path = os.environ.get("UVAH_WAN_RAWLOG")
        if not path:
            return
        try:
            r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=width,height,r_frame_rate,nb_frames,duration", "-of", "json", str(raw)],
                               capture_output=True, timeout=60, check=True)
            row = dict(request_id=rid, region=self.region, **json.loads(r.stdout)["streams"][0])
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + chr(10))
        except Exception:
            pass

    def _normalize(self, src: Path, dst: Path, audio: bool):
        """Cover-crop to the contract size and set the contract frame rate (provider output is not exactly 1280x704)."""
        w, h = self.size
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf",
               f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={self.fps},format=yuv420p",
               "-c:v", "libx264", "-preset", "fast", "-crf", "18"]
        cmd += ["-c:a", "aac"] if audio else ["-an"]
        cmd.append(str(dst))
        try:
            subprocess.run(cmd, check=True, timeout=120, capture_output=True)
        except Exception as e:
            raise BackendError("OUTPUT_INVALID", f"clip normalization failed: {type(e).__name__}") from None


def _diagnose(res: dict, rid: str | None, has_refs: bool) -> str:
    """Short, prompt-free description of an image task result without an image; the full result goes to UVAH_WAN_DIAGLOG."""
    path = os.environ.get("UVAH_WAN_DIAGLOG")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(dict(request_id=rid, refs=has_refs, output=res), ensure_ascii=False)[:6000] + chr(10))
        except Exception:
            pass
    bits = []
    for ch in (res.get("choices") or []):
        bits.append(f"finish={ch.get('finish_reason')}")
        content = (ch.get("message") or {}).get("content") or []
        bits.append("parts=" + ",".join(sorted({k for c in content if isinstance(c, dict) for k in c})))
    for k in ("code", "message"):
        if res.get(k):
            bits.append(f"{k}={str(res[k])[:80]}")
    return " (" + "; ".join(bits)[:150] + ")" if bits else ""


def _find_image_url(node) -> str | None:
    """Find the first image URL in a task result (the result nests it under choices/message/content)."""
    if isinstance(node, dict):
        v = node.get("image")
        if isinstance(v, str) and v.startswith("http"):
            return v
        for x in node.values():
            r = _find_image_url(x)
            if r:
                return r
    elif isinstance(node, list):
        for x in node:
            r = _find_image_url(x)
            if r:
                return r
    return None
