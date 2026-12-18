"""MiniMax image-01 text-to-image channel (China site). Key: MINIMAX_API_KEY. Prices from the official pay-as-you-go page."""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from uvah_bus.common import BackendError

KEY_ENV = "MINIMAX_API_KEY"
BASE_URL_ENV = "MINIMAX_BASE"
DEFAULT_BASE = "https://api.minimaxi.com"
MODEL = "image-01"
PRICE_CNY = 0.025
CNY_TO_USD = 0.14336            # same conversion as the Beijing Wan prices (CNY 0.20 = USD 0.028671)
PRICE_USD = round(PRICE_CNY * CNY_TO_USD, 6)
MAX_PROMPT = 1500

# base_resp.status_code values documented by the provider
_CODE_MAP = {1002: "RATE_LIMITED", 1004: "MISSING_API_KEY", 2049: "MISSING_API_KEY", 1026: "CONTENT_BLOCKED", 2013: "INVALID_ARGUMENT"}


def text_to_image(prompt: str, size: tuple[int, int], seed: int | None, out: Path, timeout_s: float) -> dict:
    key = os.environ.get(KEY_ENV)
    if not key:
        raise BackendError("MISSING_API_KEY", f"environment variable {KEY_ENV} is not set")
    w, h = size
    if not (512 <= w <= 2048 and 512 <= h <= 2048 and w % 8 == 0 and h % 8 == 0):
        raise BackendError("INVALID_ARGUMENT", "MiniMax size must be 512-2048 per side and a multiple of 8", billed=False)
    # width/height only: aspect_ratio would take priority over them, so it is never sent.
    body = {"model": MODEL, "prompt": prompt[:MAX_PROMPT], "width": w, "height": h, "response_format": "base64", "n": 1}
    if seed is not None:
        body["seed"] = int(seed)
    req = urllib.request.Request(os.environ.get(BASE_URL_ENV, DEFAULT_BASE).rstrip("/") + "/v1/image_generation",
                                 data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=max(5.0, timeout_s)) as r:
            j = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        code = {429: "RATE_LIMITED", 401: "MISSING_API_KEY", 403: "MISSING_API_KEY"}.get(e.code, "BACKEND_ERROR")
        raise BackendError(code, f"MiniMax HTTP {e.code}") from None
    except (TimeoutError, urllib.error.URLError, OSError) as e:
        timed_out = isinstance(e, TimeoutError) or "timed out" in str(e).lower()
        raise BackendError("BACKEND_TIMEOUT" if timed_out else "BACKEND_ERROR",
                           "network timeout" if timed_out else f"network error: {type(e).__name__}") from None
    except json.JSONDecodeError:
        raise BackendError("BACKEND_ERROR", "MiniMax returned a non-JSON response") from None
    rid = j.get("id")
    base = j.get("base_resp") or {}
    sc = base.get("status_code", 0)
    if sc != 0:
        code = _CODE_MAP.get(sc, "BACKEND_ERROR")
        msg = f"MiniMax status {sc}: {str(base.get('status_msg', ''))[:100]}"
        if sc == 1026:
            msg = "provider safety filter rejected the prompt (MiniMax 1026)"
        raise BackendError(code, msg, billed=False if sc in (1002, 1004, 1008, 1026, 2013, 2049) else None, request_id=rid)
    b64 = ((j.get("data") or {}).get("image_base64") or [None])[0]
    if not b64:
        failed = int((j.get("metadata") or {}).get("failed_count", 0) or 0)
        if failed:     # provider counts images removed by its content-safety check as failed
            raise BackendError("CONTENT_BLOCKED", "provider safety filter removed the generated image (MiniMax failed_count > 0)",
                               billed=False, request_id=rid)
        raise BackendError("OUTPUT_INVALID", "MiniMax returned success but no image", request_id=rid)
    try:
        out.write_bytes(base64.b64decode(b64))
    except Exception:
        raise BackendError("OUTPUT_INVALID", "MiniMax image could not be decoded", request_id=rid) from None
    return dict(endpoint=f"minimax:{MODEL}", request_id=rid, adapter_retries=0)
