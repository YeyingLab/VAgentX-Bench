"""OpenAI-compatible local HTTP server on top of the shim core (binds 127.0.0.1 only)."""
from __future__ import annotations

import argparse
import base64
import json
import re
import shutil
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import core

STATUS = {"LLM_RATE_LIMITED": 429, "LLM_UNAVAILABLE": 502, "LLM_TIMEOUT": 504, "LLM_INVALID_ARGUMENT": 400,
          "LLM_IMAGE_UNSUPPORTED": 400, "LLM_TOOLS_UNSUPPORTED": 400, "LLM_JSON_INVALID": 502, "LLM_INTERNAL_ERROR": 500}
MIME_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/jpg": ".jpg", "image/webp": ".webp"}


class ApiError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _image_to_file(url: str, tmp: Path) -> str:
    if url.startswith("data:"):
        m = re.match(r"data:(image/[a-z+]+);base64,(.*)$", url, re.S)
        if not m or m.group(1) not in MIME_EXT:
            raise ApiError("LLM_IMAGE_UNSUPPORTED", "unsupported data URI image")
        p = tmp / f"{uuid.uuid4().hex[:8]}{MIME_EXT[m.group(1)]}"
        p.write_bytes(base64.b64decode(m.group(2)))
        return str(p)
    if url.startswith("file://"):
        u = urlparse(url)
        path = unquote(u.path)
        if re.match(r"^/[A-Za-z]:", path):
            path = path[1:]
        return path
    raise ApiError("LLM_IMAGE_UNSUPPORTED", "remote image URLs are not supported")


def _flatten(messages: list, tmp: Path):
    """OpenAI messages -> (system, prompt, image_paths)."""
    system_parts, lines, images = [], [], []
    multi = sum(1 for m in messages if m.get("role") in ("user", "assistant")) > 1
    for m in messages:
        role, content = m.get("role"), m.get("content")
        if role in ("tool", "function") or m.get("tool_calls") or m.get("function_call"):
            raise ApiError("LLM_TOOLS_UNSUPPORTED", "tool and function calling are not supported")
        parts = []
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for part in content:
                if part.get("type") == "text":
                    parts.append(part.get("text", ""))
                elif part.get("type") == "image_url":
                    iu = part.get("image_url")
                    url = iu.get("url") if isinstance(iu, dict) else iu
                    images.append(_image_to_file(url or "", tmp))
                    parts.append(f"[image {len(images)}]")
                else:
                    raise ApiError("LLM_INVALID_ARGUMENT", f"unsupported content part type: {part.get('type')}")
        elif content is not None:
            raise ApiError("LLM_INVALID_ARGUMENT", "message content must be a string or a list of parts")
        text = "\n".join(parts)
        if role in ("system", "developer"):
            system_parts.append(text)
        elif role == "user":
            lines.append(("User: " if multi else "") + text)
        elif role == "assistant":
            lines.append("Assistant: " + text)
        else:
            raise ApiError("LLM_INVALID_ARGUMENT", f"unsupported role: {role}")
    prompt = "\n\n".join(lines)
    if multi:
        prompt += "\n\nAssistant:"
    return ("\n\n".join(system_parts) or None), prompt, images


def handle_chat(body: dict) -> dict:
    if body.get("tools") or body.get("functions") or body.get("tool_choice") not in (None, "none"):
        raise ApiError("LLM_TOOLS_UNSUPPORTED", "tool and function calling are not supported")
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        raise ApiError("LLM_INVALID_ARGUMENT", "messages must be a non-empty list")
    tmp = core.RUNS_ROOT / core._window() / "_shim_cwd" / ("http_" + uuid.uuid4().hex[:8])
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        system, prompt, images = _flatten(messages, tmp)
        rf = body.get("response_format") or {}
        schema, json_mode = None, False
        if rf.get("type") == "json_schema":
            schema = (rf.get("json_schema") or {}).get("schema")
            json_mode = schema is None
        elif rf.get("type") == "json_object":
            json_mode = True
        max_tokens = int(body.get("max_completion_tokens") or body.get("max_tokens") or 4096)
        r = core.llm(prompt, images=images, json_schema=schema, json_mode=json_mode, max_tokens=max_tokens,
                     system=system, tag="http")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not r.ok:
        raise ApiError(r.error_code or "LLM_INTERNAL_ERROR", r.error_message or "call failed")
    text = r.text if not (schema is not None or json_mode) else json.dumps(r.json)
    u = r.usage
    est = not r.usage_available
    pt = u["input"] + u["cache_read"] + u["cache_write"] if not est else max(1, len(prompt) // 4)
    ct = u["output"] if not est else max(1, len(text) // 4)
    usage = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}
    if est:
        usage["x_estimated"] = True
    return {"id": "chatcmpl-" + r.call_id, "object": "chat.completion", "created": int(time.time()),
            "model": body.get("model") or "claude",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": usage}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, status: int, obj: dict):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _error(self, code: str, message: str):
        status = STATUS.get(code, 500)
        self._send(status, {"error": {"message": message, "type": "uvah_shim_error", "code": code}})

    def do_GET(self):
        if self.path == "/health":
            self._send(200, {"ok": True, "slots_in_use": core.slots_in_use(), "slots_max": core.MAX_SLOTS})
        elif self.path in ("/v1/models", "/v1/models/"):
            self._send(200, {"object": "list", "data": [{"id": "claude", "object": "model"}]})
        else:
            self._send(404, {"error": {"message": "not found", "type": "invalid_request_error", "code": "not_found"}})

    def do_POST(self):
        if self.path.rstrip("/") != "/v1/chat/completions":
            return self._send(404, {"error": {"message": "not found", "type": "invalid_request_error", "code": "not_found"}})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            resp = handle_chat(body)
        except ApiError as e:
            return self._error(e.code, e.message)
        except ValueError:
            return self._error("LLM_INVALID_ARGUMENT", "request body is not valid JSON")
        except Exception as e:                                   # noqa: BLE001
            return self._error("LLM_INTERNAL_ERROR", f"{type(e).__name__}")
        if body.get("stream"):
            msg = resp["choices"][0]["message"]["content"]
            chunk = {"id": resp["id"], "object": "chat.completion.chunk", "created": resp["created"], "model": resp["model"],
                     "choices": [{"index": 0, "delta": {"role": "assistant", "content": msg}, "finish_reason": "stop"}]}
            data = ("data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self._send(200, resp)


def make_server(port: int = 8765) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    return srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    srv = make_server(a.port)
    print(f"uvah_shim server listening on http://127.0.0.1:{a.port}/v1", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
