"""Allow-list forward proxy for agent sessions.

The session's HTTP_PROXY / HTTPS_PROXY point here (NO_PROXY keeps 127.0.0.1 direct, so the bus server needs no proxy). Only the hosts the
Claude Code session itself needs are allowed; everything else gets 403. Clients that honour the proxy variables (curl, wget, Python
urllib/requests/httpx, Node tools) therefore cannot reach any provider API. A program that ignores proxy settings and opens raw sockets is
not stopped by this layer (the guard hook and the missing keys are the other layers). Denied hosts are logged (host name only)."""
from __future__ import annotations

import json
import select
import socket
import threading
import time
from pathlib import Path

DEFAULT_ALLOW = ("anthropic.com", "claude.ai", "claude.com")


def _allowed(host: str, suffixes) -> bool:
    host = host.lower().rstrip(".")
    return any(host == s or host.endswith("." + s) for s in suffixes)


class AllowProxy:
    def __init__(self, allow=DEFAULT_ALLOW, log_path=None, port: int = 0):
        self.allow, self.log_path = tuple(allow), Path(log_path) if log_path else None
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(64)
        self.port = self.sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.denied, self.allowed_n = [], 0
        self._stop = False

    def _log(self, host, verdict):
        if verdict == "denied":
            self.denied.append(host)
        else:
            self.allowed_n += 1
        if self.log_path:
            try:
                with open(self.log_path, "a", encoding="utf-8", newline="\n") as f:
                    f.write(json.dumps(dict(t=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), host=host, verdict=verdict)) + "\n")
            except OSError:
                pass

    def start(self) -> "AllowProxy":
        threading.Thread(target=self._serve, daemon=True).start()
        return self

    def stop(self):
        self._stop = True
        try:
            self.sock.close()
        except OSError:
            pass

    def _serve(self):
        while not self._stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(c,), daemon=True).start()

    def _handle(self, c: socket.socket):
        try:
            c.settimeout(30)
            buf = b""
            while b"\r\n\r\n" not in buf and len(buf) < 65536:
                chunk = c.recv(4096)
                if not chunk:
                    return
                buf += chunk
            line = buf.split(b"\r\n", 1)[0].decode("latin-1")
            parts = line.split()
            if len(parts) < 2:
                return
            method, target = parts[0], parts[1]
            if method.upper() == "CONNECT":
                host, _, port = target.partition(":")
                port = int(port or 443)
            else:                                                     # plain HTTP through the proxy: never allowed
                host = target.split("//", 1)[-1].split("/", 1)[0].split(":")[0]
                self._log(host, "denied")
                c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            if not _allowed(host, self.allow):
                self._log(host, "denied")
                c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            try:
                up = socket.create_connection((host, port), timeout=20)
            except OSError:
                c.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            self._log(host, "allowed")
            c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            c.settimeout(None)
            self._pipe(c, up)
        except Exception:                                             # noqa: BLE001
            pass
        finally:
            try:
                c.close()
            except OSError:
                pass

    @staticmethod
    def _pipe(a: socket.socket, b: socket.socket):
        socks = [a, b]
        try:
            while True:
                r, _, x = select.select(socks, [], socks, 600)
                if x or not r:
                    return
                for s in r:
                    d = s.recv(65536)
                    if not d:
                        return
                    (b if s is a else a).sendall(d)
        except OSError:
            return
        finally:
            try:
                b.close()
            except OSError:
                pass
