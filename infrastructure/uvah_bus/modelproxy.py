"""Local model-traffic forwarder for a Claude Code session that runs on another provider's Anthropic-compatible endpoint.

The session gets ANTHROPIC_BASE_URL=http://127.0.0.1:<port> and a placeholder token. This forwarder (in the runner process) adds the real
`Authorization` header and sends the request to the provider. The real key never enters the session environment. Only the model paths
(/v1/messages, /v1/messages/count_tokens, /v1/models) are forwarded; anything else gets 404. Streaming responses are passed through
chunk by chunk. Request bodies are not stored. Only counts and status codes are logged."""
from __future__ import annotations

import http.client
import json
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ALLOWED_PATHS = ("/v1/messages", "/v1/messages/count_tokens", "/v1/models")
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade", "host",
       "content-length", "authorization", "x-api-key", "accept-encoding"}


class ModelProxy:
    def __init__(self, upstream: str, api_key: str, log_path=None, port: int = 0, token: str | None = None):
        u = urlsplit(upstream)
        self.host, self.base, self.scheme = u.netloc, u.path.rstrip("/"), u.scheme
        self._key = api_key
        self._token = token
        self.log_path = Path(log_path) if log_path else None
        self.n_requests, self.status_counts, self.bytes_out = 0, {}, 0
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _fwd(self):
                path = self.path.split("?")[0]
                if not any(path == p for p in ALLOWED_PATHS):
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if outer._token:                                        # only the session of this run may use the forwarder
                    sent = (self.headers.get("Authorization") or "") + " " + (self.headers.get("x-api-key") or "")
                    if outer._token not in sent:
                        outer._count(401)
                        self.send_response(401)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                hdr = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
                hdr["Authorization"] = "Bearer " + outer._key
                hdr["Content-Length"] = str(len(body))
                hdr["Accept-Encoding"] = "identity"
                try:
                    cls = http.client.HTTPSConnection if outer.scheme == "https" else http.client.HTTPConnection
                    conn = cls(outer.host, timeout=600, **({"context": ssl.create_default_context()} if outer.scheme == "https" else {}))
                    conn.request(self.command, outer.base + self.path, body=body, headers=hdr)
                    r = conn.getresponse()
                except Exception:                                       # noqa: BLE001
                    outer._count(502)
                    self.send_response(502)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                outer._count(r.status)
                self.send_response(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in HOP:
                        self.send_header(k, v)
                self.send_header("Connection", "close")                 # body is streamed until the upstream closes
                self.end_headers()
                self.close_connection = True
                try:
                    while True:
                        chunk = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
                        if not chunk:
                            break
                        outer.bytes_out += len(chunk)
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except Exception:                                       # noqa: BLE001
                    pass
                finally:
                    conn.close()

            do_POST = do_GET = _fwd

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"

    def _count(self, status: int):
        self.n_requests += 1
        self.status_counts[status] = self.status_counts.get(status, 0) + 1
        if self.log_path:
            try:
                with open(self.log_path, "a", encoding="utf-8", newline="\n") as f:
                    f.write(json.dumps(dict(t=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), status=status)) + "\n")
            except OSError:
                pass

    def start(self) -> "ModelProxy":
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:                                               # noqa: BLE001
            pass
