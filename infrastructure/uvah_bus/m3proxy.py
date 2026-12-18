"""Local M3 forwarder with one fixed setting for every system (thinking off, reasoning blocks stripped, per-caller usage log).

Callers use base URL http://127.0.0.1:<port>/v1 and a placeholder token. The real key exists only in this process (env MINIMAX_API_KEY);
the upstream is https://api.minimaxi.com/v1. Forwarded: POST /v1/chat/completions and POST /v1/responses (GET /v1/models too). Everything else: 404.

What it changes (and nothing else):
  * request: `"thinking": {"type": "disabled"}` is set (an existing `thinking` field is replaced);
  * response: a LEADING `<think>...</think>` block in the answer text is removed (and the whitespace right after it); the fields
    `reasoning_content` / `reasoning_details` and Responses output items of type `reasoning` are removed. A `<think>` that does not open the
    answer (a legitimate mention inside the text) is left alone; an opening `<think>` that never closes is left alone and logged as `think_unclosed`.
  A response that needs no change is passed on byte for byte. No JSON repair, no retry, no schema, no prompt change.
Log (one JSON line per call, bodies never stored): t, caller (header X-Caller), model, path, stream, status, input/output tokens, stripped, think_unclosed.
Run:  python -m uvah_bus.m3proxy serve [--port 18765] [--usage FILE]     |     python -m uvah_bus.m3proxy usage [--usage FILE] [--since ISO]"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_UPSTREAM = "https://api.minimaxi.com/v1"
from .common import uvah_root

DEFAULT_USAGE = uvah_root() / "runs" / "m3_proxy" / "usage.jsonl"
POST_PATHS = ("/v1/chat/completions", "/v1/responses")
GET_PATHS = ("/v1/models",)
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade", "host",
       "content-length", "authorization", "x-api-key", "accept-encoding", "x-caller"}
OPEN, CLOSE = "<think>", "</think>"
REASONING_KEYS = ("reasoning_content", "reasoning_details", "reasoning")


def strip_leading_think(text: str):
    """Returns (text, stripped, unclosed). Only a block at the very start (after whitespace) is removed."""
    s = text.lstrip()
    if not s.startswith(OPEN):
        return text, False, False
    j = s.find(CLOSE)
    if j < 0:
        return text, False, True
    return s[j + len(CLOSE):].lstrip(), True, False


class StreamStripper:
    """Streaming version of strip_leading_think for one text channel: feed(delta) -> text to emit."""

    def __init__(self):
        self.state, self.buf, self.stripped, self.unclosed = "start", "", False, False

    def feed(self, d: str) -> str:
        if self.state == "pass":
            return d
        self.buf += d
        if self.state == "start":
            s = self.buf.lstrip()
            if len(s) < len(OPEN) and OPEN.startswith(s):
                return ""                                           # could still become <think>
            if not s.startswith(OPEN):
                out, self.buf, self.state = self.buf, "", "pass"
                return out
            self.state, self.buf = "in", s[len(OPEN):]
        if self.state == "in":
            j = self.buf.find(CLOSE)
            if j < 0:
                self.buf = self.buf[-(len(CLOSE) - 1):] if len(self.buf) >= len(CLOSE) else self.buf   # keep a possible partial tag
                return ""
            self.stripped, rest, self.buf, self.state = True, self.buf[j + len(CLOSE):], "", "ws"
            self.buf = rest
        if self.state == "ws":
            r = self.buf.lstrip()
            self.buf = ""
            if r:
                self.state = "pass"
                return r
            return ""
        return ""

    def flush(self) -> str:
        """End of stream: an unclosed think block is returned unchanged (the proxy never invents or hides text silently)."""
        if self.state == "in":
            self.unclosed = True
            out = OPEN + self.buf
        elif self.state == "start":
            out = self.buf
        else:
            out = ""
        self.buf, self.state = "", "pass"
        return out


def _strip_message(m: dict, flags: dict):
    for k in REASONING_KEYS:
        if k in m:
            del m[k]
            flags["stripped"] = True
    c = m.get("content")
    if isinstance(c, str):
        new, st, un = strip_leading_think(c)
        if st:
            m["content"], flags["stripped"] = new, True
        flags["unclosed"] |= un
    elif isinstance(c, list):
        for b in c:
            if isinstance(b, dict) and isinstance(b.get("text"), str):
                new, st, un = strip_leading_think(b["text"])
                if st:
                    b["text"], flags["stripped"] = new, True
                flags["unclosed"] |= un


def strip_response(obj: dict):
    """Non-streaming body (Chat or Responses). Returns (obj, flags)."""
    flags = dict(stripped=False, unclosed=False)
    for ch in obj.get("choices") or []:
        if isinstance(ch.get("message"), dict):
            _strip_message(ch["message"], flags)
    out = obj.get("output")
    if isinstance(out, list):
        keep = []
        for it in out:
            if isinstance(it, dict) and it.get("type") == "reasoning":
                flags["stripped"] = True
                continue
            if isinstance(it, dict):
                _strip_message(it, flags)
            keep.append(it)
        obj["output"] = keep
    if isinstance(obj.get("output_text"), str):
        new, st, un = strip_leading_think(obj["output_text"])
        if st:
            obj["output_text"], flags["stripped"] = new, True
        flags["unclosed"] |= un
    return obj, flags


def usage_of(obj) -> tuple:
    u = obj.get("usage") if isinstance(obj, dict) else None
    if not isinstance(u, dict):
        return None, None
    return (u.get("prompt_tokens", u.get("input_tokens")), u.get("completion_tokens", u.get("output_tokens")))


class M3Proxy:
    def __init__(self, api_key: str, upstream: str = DEFAULT_UPSTREAM, usage_path=DEFAULT_USAGE, port: int = 0):
        u = urlsplit(upstream)
        self.host, self.base, self.scheme = u.netloc, u.path.rstrip("/"), u.scheme
        self._key = api_key
        self.usage_path = Path(usage_path)
        self._lock = threading.Lock()
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _reply(self, status, body=b"", ctype=None, extra=()):
                self.send_response(status)
                if ctype:
                    self.send_header("Content-Type", ctype)
                for k, v in extra:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _fwd(self):
                path = self.path.split("?")[0]
                allowed = POST_PATHS if self.command == "POST" else GET_PATHS
                if path not in allowed:
                    return self._reply(404)
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                caller = self.headers.get("X-Caller") or "unknown"
                model, stream = None, False
                if self.command == "POST":
                    try:
                        req = json.loads(body.decode("utf-8"))
                        model, stream = req.get("model"), bool(req.get("stream"))
                        req["thinking"] = {"type": "disabled"}
                        body = json.dumps(req, ensure_ascii=False).encode("utf-8")
                    except (ValueError, AttributeError):
                        return self._reply(400, b'{"error":"request body is not a JSON object"}', "application/json")
                hdr = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
                hdr["Authorization"] = "Bearer " + outer._key
                hdr["Content-Length"] = str(len(body))
                hdr["Accept-Encoding"] = "identity"
                rec = dict(caller=caller, model=model, path=path, stream=stream, status=None, input_tokens=None, output_tokens=None,
                           stripped=False, think_unclosed=False)
                try:
                    cls = http.client.HTTPSConnection if outer.scheme == "https" else http.client.HTTPConnection
                    conn = cls(outer.host, timeout=900, **({"context": ssl.create_default_context()} if outer.scheme == "https" else {}))
                    conn.request(self.command, outer.base + path[len("/v1"):], body=body, headers=hdr)
                    r = conn.getresponse()
                except Exception:                                       # noqa: BLE001
                    rec["status"] = 502
                    outer._log(rec)
                    return self._reply(502)
                rec["status"] = r.status
                ctype = r.getheader("Content-Type") or ""
                try:
                    if "text/event-stream" in ctype:
                        self._sse(r, rec)
                    else:
                        raw = r.read()
                        out = raw
                        try:
                            obj = json.loads(raw.decode("utf-8"))
                            if isinstance(obj, dict):
                                rec["input_tokens"], rec["output_tokens"] = usage_of(obj)
                                obj, fl = strip_response(obj)
                                rec["stripped"], rec["think_unclosed"] = fl["stripped"], fl["unclosed"]
                                if fl["stripped"]:
                                    out = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                        except ValueError:
                            pass
                        outer._log(rec)                                 # logged before the reply so the caller sees its own line at once
                        rec = None
                        self._reply(r.status, out, ctype or "application/json")
                finally:
                    conn.close()
                    if rec is not None:
                        outer._log(rec)

            def _sse(self, r, rec):
                self.send_response(r.status)
                self.send_header("Content-Type", r.getheader("Content-Type"))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                strip = {}                                              # one StreamStripper per (choice index / output item)
                buf = b""

                def emit(line: str):
                    self.wfile.write(line.encode("utf-8"))
                    self.wfile.flush()

                def handle(event_lines):
                    data = [l[5:].lstrip() for l in event_lines if l.startswith("data:")]
                    if not data or data[0] == "[DONE]":
                        return "".join(l + "\n" for l in event_lines) + "\n"
                    try:
                        obj = json.loads("\n".join(data))
                    except ValueError:
                        return "".join(l + "\n" for l in event_lines) + "\n"
                    changed = False
                    inp, outp = usage_of(obj)
                    if inp is None and isinstance(obj.get("response"), dict):
                        inp, outp = usage_of(obj["response"])
                    if inp is not None:
                        rec["input_tokens"], rec["output_tokens"] = inp, outp
                    for ch in obj.get("choices") or []:                 # Chat chunks
                        d = ch.get("delta") or {}
                        for k in REASONING_KEYS:
                            if k in d:
                                del d[k]
                                changed = rec["stripped"] = True
                        if isinstance(d.get("content"), str):
                            st = strip.setdefault(("c", ch.get("index", 0)), StreamStripper())
                            new = st.feed(d["content"])
                            if new != d["content"]:
                                changed = True
                            d["content"] = new
                            rec["stripped"] |= st.stripped
                    typ = obj.get("type", "")
                    if typ.startswith("response.reasoning"):           # Responses: reasoning events are dropped whole
                        rec["stripped"] = True
                        return ""
                    if typ == "response.output_text.delta" and isinstance(obj.get("delta"), str):
                        st = strip.setdefault(("r", obj.get("item_id"), obj.get("content_index")), StreamStripper())
                        new = st.feed(obj["delta"])
                        if new != obj["delta"]:
                            obj["delta"], changed = new, True
                        rec["stripped"] |= st.stripped
                    if typ in ("response.output_item.added", "response.output_item.done") and (obj.get("item") or {}).get("type") == "reasoning":
                        rec["stripped"] = True
                        return ""
                    if isinstance(obj.get("response"), dict) and isinstance(obj["response"].get("output"), list):
                        obj["response"], fl = strip_response(obj["response"])
                        if fl["stripped"]:
                            changed = rec["stripped"] = True
                        rec["think_unclosed"] |= fl["unclosed"]
                    if not changed:
                        return "".join(l + "\n" for l in event_lines) + "\n"
                    head = [l for l in event_lines if l.startswith("event:")]
                    return "".join(l + "\n" for l in head) + "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"

                try:
                    while True:
                        chunk = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
                        if not chunk:
                            break
                        buf += chunk
                        while b"\n\n" in buf:
                            ev, buf = buf.split(b"\n\n", 1)
                            lines = ev.decode("utf-8", "replace").replace("\r", "").split("\n")
                            emit(handle(lines))
                    if buf.strip():
                        emit(buf.decode("utf-8", "replace"))
                except Exception:                                       # noqa: BLE001
                    pass
                for key, st in strip.items():                           # text still held back at the end of the stream
                    tail = st.flush()
                    rec["think_unclosed"] |= st.unclosed
                    if tail and key[0] == "c":
                        emit("data: " + json.dumps(dict(choices=[dict(index=key[1], delta=dict(content=tail))])) + "\n\n")

            do_POST = do_GET = _fwd

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"

    def _log(self, rec: dict):
        rec = dict(t=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **rec)
        with self._lock:
            self.usage_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.usage_path, "a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(rec) + "\n")

    def start(self) -> "M3Proxy":
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:                                               # noqa: BLE001
            pass


def summarize(usage_path, since: str | None = None) -> dict:
    out = {}
    p = Path(usage_path)
    for l in (p.read_text(encoding="utf-8").splitlines() if p.exists() else []):
        r = json.loads(l)
        if since and r["t"] < since:
            continue
        d = out.setdefault(r["caller"], dict(calls=0, ok=0, input_tokens=0, output_tokens=0, stripped=0, no_usage=0))
        d["calls"] += 1
        d["ok"] += 1 if r["status"] == 200 else 0
        d["stripped"] += 1 if r.get("stripped") else 0
        if r.get("input_tokens") is None:
            d["no_usage"] += 1
        d["input_tokens"] += r.get("input_tokens") or 0
        d["output_tokens"] += r.get("output_tokens") or 0
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m uvah_bus.m3proxy")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=18765)
    s.add_argument("--usage", default=str(DEFAULT_USAGE))
    s.add_argument("--upstream", default=DEFAULT_UPSTREAM)
    u = sub.add_parser("usage")
    u.add_argument("--usage", default=str(DEFAULT_USAGE))
    u.add_argument("--since")
    a = ap.parse_args(argv)
    if a.cmd == "usage":
        tot = dict(calls=0, input_tokens=0, output_tokens=0)
        for c, d in sorted(summarize(a.usage, a.since).items()):
            print(f"{c:20s} calls {d['calls']:4d} ok {d['ok']:4d} in {d['input_tokens']:8d} out {d['output_tokens']:8d} stripped {d['stripped']:3d} no_usage {d['no_usage']}")
            for k in tot:
                tot[k] += d[k]
        print(f"{'TOTAL':20s} calls {tot['calls']:4d}        in {tot['input_tokens']:8d} out {tot['output_tokens']:8d}")
        return 0
    key = os.environ.get("MINIMAX_API_KEY")
    if not key:
        print("MINIMAX_API_KEY is not set", file=sys.stderr)
        return 2
    px = M3Proxy(key, a.upstream, a.usage, a.port).start()
    print(f"m3proxy listening on {px.url}/v1  usage file {a.usage}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        px.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
