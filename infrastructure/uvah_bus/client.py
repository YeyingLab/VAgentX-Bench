"""Client side of the bus server: used by the bus CLI when UVAH_BUS_URL is set. Never uses a proxy; talks to 127.0.0.1 only."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


def call(method: str, **kwargs) -> dict:
    url = os.environ["UVAH_BUS_URL"].rstrip("/")
    if not url.startswith("http://127.0.0.1:"):
        return dict(ok=False, status="error", error_code="INVALID_ARGUMENT", error_message="bus server must be on 127.0.0.1")
    req = urllib.request.Request(url + "/call", data=json.dumps(dict(method=method, kwargs=kwargs)).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "X-Bus-Token": os.environ.get("UVAH_BUS_TOKEN", "")})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=float(os.environ.get("UVAH_BUS_CLIENT_TIMEOUT", "2400"))) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8"))
        except ValueError:
            return dict(ok=False, status="error", error_code="INTERNAL_ERROR", error_message=f"bus server answered HTTP {e.code}")
    except (urllib.error.URLError, OSError):
        return dict(ok=False, status="error", error_code="BACKEND_ERROR", error_message="bus server is not reachable")
