"""Local bus server: the process that holds the provider keys.

Agent sessions get no keys. They talk to this server (127.0.0.1 only) through the normal bus CLI, which switches to client mode
when UVAH_BUS_URL is set. Each server serves ONE run (one Bus, one story directory) and one random token.

Safety rules enforced here, because the caller is an agent:
  * only whitelisted bus methods can be called;
  * every file path an agent passes must stay inside the story directory (otherwise any local file could be sent to a provider as a
    reference image); prompts and data travel inline in the request;
  * the server binds 127.0.0.1 and never 0.0.0.0.
Standalone use (rare): python -m uvah_bus.server --story-dir <dir> --port 8770 --token <t>   (keys come from this process's environment)."""
from __future__ import annotations

import argparse
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

METHODS = {"gen_image", "gen_video", "extract_frame", "view_frames", "ack_view", "note", "concat", "submit_final", "ledger",
           "image_capabilities", "video_capabilities"}
PATH_KEYS = {"first_frame", "references", "video", "out", "path", "reference_images", "sources", "clips", "source"}
MAX_BODY = 8 * 1024 * 1024


def _inside(story_dir: Path, p: str) -> bool:
    if os.path.isabs(p):
        q = Path(os.path.normpath(p))
    else:
        parts = Path(p).parts
        q = Path(os.path.normpath(story_dir / (Path(*parts[1:]) if parts[:1] == ("film",) else p)))
    try:
        q.resolve().relative_to(story_dir.resolve())
        return True
    except ValueError:
        return False


def check_paths(story_dir: Path, kwargs: dict) -> str | None:
    for k, v in kwargs.items():
        if k not in PATH_KEYS or v is None:
            continue
        for p in (v if isinstance(v, list) else [v]):
            if isinstance(p, str) and not _inside(story_dir, p):
                return f"path for '{k}' must stay inside the film folder"
    return None


class BusServer:
    def __init__(self, bus, token: str | None = None, port: int = 0):
        self.bus, self.token = bus, token or secrets.token_urlsafe(24)
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                data = json.dumps(obj, ensure_ascii=True).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._send(200, {"ok": True}) if self.path == "/health" else self._send(404, {"ok": False})

            def do_POST(self):
                if self.path != "/call":
                    return self._send(404, {"ok": False})
                if not secrets.compare_digest(self.headers.get("X-Bus-Token", ""), outer.token):
                    return self._send(401, {"ok": False, "error_code": "INVALID_ARGUMENT", "error_message": "bad token"})
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > MAX_BODY:
                        raise ValueError("request too large")
                    req = json.loads(self.rfile.read(n).decode("utf-8"))
                    method, kwargs = req["method"], dict(req.get("kwargs") or {})
                except (ValueError, KeyError):
                    return self._send(400, {"ok": False, "error_code": "INVALID_ARGUMENT", "error_message": "malformed request"})
                if method not in METHODS:
                    return self._send(200, {"ok": False, "status": "error", "error_code": "INVALID_ARGUMENT", "error_message": "unknown method"})
                bad = check_paths(outer.bus.story_dir, kwargs)
                if bad:
                    return self._send(200, {"ok": False, "status": "error", "error_code": "INVALID_ARGUMENT", "error_message": bad})
                try:
                    res = getattr(outer.bus, method)(**kwargs)
                except TypeError as e:
                    res = {"ok": False, "status": "error", "error_code": "INVALID_ARGUMENT", "error_message": f"bad arguments: {str(e)[:150]}"}
                except Exception as e:                          # noqa: BLE001 - never leak details (they may contain paths or keys)
                    res = {"ok": False, "status": "error", "error_code": "INTERNAL_ERROR", "error_message": type(e).__name__}
                self._send(200, res)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = None

    def start(self) -> "BusServer":
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def main():
    from .bus import Bus
    ap = argparse.ArgumentParser()
    ap.add_argument("--story-dir", required=True)
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--token", default=None)
    a = ap.parse_args()
    os.environ["UVAH_RUN_DIR"] = a.story_dir
    srv = BusServer(Bus.from_env(), a.token, a.port)
    print(f"uvah bus server on {srv.url} (token {'given' if a.token else srv.token})", flush=True)
    srv.httpd.serve_forever()


if __name__ == "__main__":
    main()
