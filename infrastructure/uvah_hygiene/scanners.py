"""Three scanners over agent-visible content: canary, CJK, secrets. Reports never contain matched secret text."""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from .config import SKIP_DIRS, TEXT_EXT, load_canaries

CJK_RE = re.compile(r"[\u2e80-\u2fdf\u3000-\u303f\u3040-\u30ff\u3100-\u312f\u3190-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]")
SECRET_PATTERNS = {
    "api_key_sk": re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),
    "google_key": re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),
    "fal_style_key": re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:[0-9a-f]{32}\b"),
    "bearer_token": re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{24,}"),
    "assigned_secret": re.compile(r"(?i)\b(api[_-]?key|secret|access[_-]?token|auth[_-]?token|password)\b\s*[=:]\s*['\"][A-Za-z0-9_\-./+=]{16,}['\"]"),
    "aws_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
SECRET_ENV_HINTS = ("KEY", "TOKEN", "SECRET", "PASSWORD")


def iter_files(roots, exts=TEXT_EXT, max_bytes=5_000_000):
    for r in roots:
        r = Path(r)
        if r.is_file():
            yield r
            continue
        if not r.exists():
            continue
        for dp, dns, fns in os.walk(r):
            dns[:] = [d for d in dns if d not in SKIP_DIRS]
            for fn in fns:
                p = Path(dp) / fn
                if p.suffix.lower() in exts:
                    try:
                        if p.stat().st_size <= max_bytes:
                            yield p
                    except OSError:
                        pass


def _read(p: Path):
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def scan_canary(roots, canaries: dict | None = None) -> list:
    canaries = canaries if canaries is not None else load_canaries()
    hits = []
    if not canaries:
        return hits
    for p in iter_files(roots, exts=TEXT_EXT | {".log", ".xml", ".srt"}):
        t = _read(p)
        if t is None:
            continue
        for name, tok in canaries.items():
            if tok in t:
                hits.append(dict(scanner="canary", file=str(p), canary=name))
    return hits


def scan_cjk(roots, skip_files=()) -> list:
    hits = []
    skip = {str(Path(s)) for s in skip_files}
    for p in iter_files(roots):
        if str(p) in skip:
            continue
        t = _read(p)
        if t is None:
            continue
        for i, line in enumerate(t.splitlines(), 1):
            if CJK_RE.search(line):
                hits.append(dict(scanner="cjk", file=str(p), line=i))
                break                                   # one hit per file is enough to alarm; counts stay small
    # file and directory names count as agent-visible too
    for r in roots:
        r = Path(r)
        if r.is_dir():
            for dp, dns, fns in os.walk(r):
                dns[:] = [d for d in dns if d not in SKIP_DIRS]
                for n in dns + fns:
                    if CJK_RE.search(n):
                        hits.append(dict(scanner="cjk", file=str(Path(dp) / n), line=0, where="name"))
    return hits


def env_secret_values() -> dict:
    """Values of environment variables that look like keys (name -> value). Used only in memory."""
    out = {}
    for k, v in os.environ.items():
        if any(h in k.upper() for h in SECRET_ENV_HINTS) and len(v) >= 12 and not k.upper().startswith(("CLAUDE_CODE_", "CLAUDE")):
            out[k] = v
    return out


def scan_secrets(roots, extra_values: dict | None = None, exts=TEXT_EXT | {".log", ".ps1", ".bat", ".env"}) -> list:
    hits = []
    values = env_secret_values()
    values.update(extra_values or {})
    for p in iter_files(roots, exts=exts):
        t = _read(p)
        if t is None:
            continue
        for name, rx in SECRET_PATTERNS.items():
            m = rx.search(t)
            if m:
                hits.append(dict(scanner="secrets", file=str(p), kind=name, line=t.count("\n", 0, m.start()) + 1))
        for vn, v in values.items():
            if v in t:
                hits.append(dict(scanner="secrets", file=str(p), kind="env_value:" + vn, line=t.count("\n", 0, t.find(v)) + 1))
    return hits


def history_files() -> list:
    c = [Path.home() / ".bash_history", Path.home() / ".zsh_history", Path.home() / ".claude" / "history.jsonl"]
    if os.environ.get("APPDATA"):
        c.insert(0, Path(os.environ["APPDATA"]) / "Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt")
    return [p for p in c if p.is_file()]


def scan_all(roots, include_history: bool = False) -> dict:
    res = dict(canary=scan_canary(roots), cjk=scan_cjk(roots), secrets=scan_secrets(roots))
    if include_history:
        res["history_secrets"] = [dict(h, scanner="history_secrets") for h in scan_secrets(history_files(), exts={".txt", ".jsonl"})]
    res["n_hits"] = sum(len(v) for k, v in res.items() if isinstance(v, list))
    return res
