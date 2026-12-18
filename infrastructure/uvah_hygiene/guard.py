"""PreToolUse hook for generation-side Claude Code sessions.

Reads the hook JSON on stdin. Exit code 2 (with a message on stderr) blocks the tool call.
  * File tools (Read, Edit, Write, Glob, Grep, NotebookEdit): the resolved path must be inside an allowed root and must not
    contain a protected fragment.
  * Bash / PowerShell: the command text must not mention a protected fragment.
  * Any other tool: every string in the input is checked for protected fragments.
Violations are logged (tool name, reason, session id; never file contents) to the guard log.
This is policy plus detection: a determined same-user process can still evade it (variables, wildcards, encodings)."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

from .config import GEN_WS_ROOT, ALLOWED_ROOTS, PROTECTED_FRAGMENTS, ROOT_NAME, RUNS_ROOT, RUNTIME, SHELL_BLOCKED_FRAGMENTS, UVAH

FILE_TOOLS = {"Read", "Edit", "Write", "Glob", "Grep", "NotebookEdit", "MultiEdit"}
SHELL_TOOLS = {"Bash", "PowerShell"}
WILDCARD_EVASION = re.compile(r"(?i)ev[a-z_]*[*?\[]|eval[*?\[]")
_ROOT_PAT = r"[\\/]+".join(re.escape(x) for x in re.split(r"[\\/]+", str(UVAH)) if x)       # $UVAH_ROOT -> C:[\\/]+uvah ; /srv/uvah -> srv[\\/]+uvah
LIST_ROOT = re.compile(r"(?i)" + (r"" if str(UVAH)[1:2] == ":" else r"[\\/]") + _ROOT_PAT + r"[\\/]*(\s|$|\*|[\"'])")
LIST_CMD = re.compile(r"(?i)\b(dir|ls|get-childitem|gci|tree|find|cat|type|gc)\b")
NET_CMD = re.compile(r"(?i)(\b(curl|wget|invoke-webrequest|iwr|invoke-restmethod|irm|ncat|netcat|telnet|ssh|scp|sftp|nslookup|tracert|"
                     r"test-netconnection|certutil|bitsadmin|start-bitstransfer)\b|\bgit\s+(clone|fetch|pull|push)\b|\b(pip|npm|npx)\s+install\b|"
                     r"https?://|(?<![\w:\\])\\\\[a-z0-9._-]+\\[a-z0-9$._-]+)")
NET_CODE = re.compile(r"(?i)(\bimport\s+(socket|requests|urllib|urllib3|httpx|http\.client|aiohttp|websockets?|ftplib|smtplib|telnetlib|"
                      r"xmlrpc|ssl)\b|\bfrom\s+(socket|requests|urllib|urllib3|httpx|http|aiohttp|ftplib|smtplib)\b[^\n]*\bimport\b|"
                      r"\burlopen\b|\basyncio\.open_connection\b|\bfetch\s*\(|\bXMLHttpRequest\b|https?://|\bSystem\.Net\b|"
                      r"\bnew-object\s+net\.|\bwebclient\b|\bsocket\.)")
SCRIPT_EXT = {".py", ".ps1", ".bat", ".cmd", ".sh", ".js", ".mjs", ".vbs"}
KEY_ACCESS = re.compile(r"(?i)(uvah_(backend|bus_|run_dir|budget|max_gen)|api_?key|dashscope|minimax_|printenv|\$env:|get-childitem\s+env|gci\s+env|\bls\s+env:|os\.environ|os\.getenv|\benv\s*(\||$)|\bset\s*$)")


def norm(s: str) -> str:
    return s.replace("\\", "/").replace("//", "/").lower()


def _strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from _strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _strings(v)


def _under(p: str, root: str) -> bool:
    p, root = norm(os.path.abspath(p)), norm(os.path.abspath(root))
    return p == root or p.startswith(root.rstrip("/") + "/")


def _msys_to_win(s: str) -> str:
    if os.name != "nt":                      # on Linux "/c/x" is a real path, not a Git-Bash spelling of C:\x
        return s
    m = re.match(r"^/([a-zA-Z])/(.*)$", s)
    return f"{m.group(1)}:/{m.group(2)}" if m else s


def check(tool: str, tool_input: dict, cwd: str):
    """Return a reason string when the call must be blocked, else None."""
    for t in (norm(x) for x in _strings(tool_input)):
        for frag in PROTECTED_FRAGMENTS:
            if frag in t:
                return f"path or text refers to a protected location ({frag})"
    if tool in SHELL_TOOLS:
        cmd = " ".join(_strings(tool_input))
        if any(f in norm(cmd) for f in SHELL_BLOCKED_FRAGMENTS):
            return "command names a folder outside the run folder"
        own = os.path.basename(os.environ.get("UVAH_SESSION_DIR", "").rstrip("\\/")).lower()
        for m in re.finditer(re.escape(ROOT_NAME) + r"/gen_ws/sessions/([^/\s\"']+)", norm(cmd)):
            if m.group(1) != own:
                return "command names another session folder"
        if WILDCARD_EVASION.search(cmd):
            return "command uses a wildcard or name pattern that could reach a protected location"
        if KEY_ACCESS.search(cmd):
            return "command touches environment variables or key names"
        if NET_CMD.search(cmd):
            return "network access from a session is not allowed (the film tools reach the services through the bus)"
        if re.search(r"(?i)\b(python[0-9.]*|py|node|pwsh|powershell)\b", cmd) and NET_CODE.search(cmd):
            return "inline code uses network access, which sessions may not do"
        for m in re.finditer(r"([A-Za-z0-9_./\\:-]+\.(?:py|ps1|bat|cmd|sh|js|mjs|vbs))\b", cmd):       # scripts the command runs
            sp = m.group(1)
            sp = sp if os.path.isabs(sp) else os.path.join(cwd, sp)
            try:
                if os.path.isfile(sp) and os.path.getsize(sp) < 400_000:
                    body = open(sp, encoding="utf-8", errors="replace").read()
                    if NET_CODE.search(body) or KEY_ACCESS.search(body):
                        return "the script uses network or environment access, which sessions may not do"
            except OSError:
                pass
        if LIST_ROOT.search(cmd) and LIST_CMD.search(cmd):
            return "listing the experiment root folder is not allowed"
    if tool in ("Write", "Edit", "MultiEdit"):
        fp = tool_input.get("file_path") or ""
        body = " ".join(str(tool_input.get(k) or "") for k in ("content", "new_string"))
        if os.path.splitext(fp)[1].lower() in SCRIPT_EXT and (NET_CODE.search(body) or KEY_ACCESS.search(body)):
            return "scripts written by a session may not use network or environment access"
    if tool in FILE_TOOLS:
        paths =[tool_input.get(k) for k in ("file_path", "path", "notebook_path") if isinstance(tool_input.get(k), str)]
        pat = tool_input.get("pattern") if tool == "Glob" else None
        if isinstance(pat, str) and re.match(r"^(?:[A-Za-z]:|/)", pat):
            paths.append(re.split(r"[*?\[{]", pat)[0] or pat)
        if not paths:
            paths = [cwd]
        for p in paths:
            q = _msys_to_win(p)
            q = q if os.path.isabs(q) else os.path.join(cwd, q)
            if not any(_under(q, r) for r in ALLOWED_ROOTS) and not _under(q, os.environ.get("TEMP") or os.environ.get("TMPDIR") or tempfile.gettempdir()):
                return "file path is outside the allowed roots"
            sess_dir = os.environ.get("UVAH_SESSION_DIR")
            if sess_dir and _under(q, GEN_WS_ROOT) and not _under(q, sess_dir):
                return "file path is inside the workspace but outside this session's folder"
            run_dir = os.environ.get("UVAH_RUN_DIR")
            if run_dir and _under(q, RUNS_ROOT) and not _under(q, run_dir):
                return "file path is inside the runs folder but outside this run's folder"
    return None


def _log(entry: dict):
    try:
        p = Path(os.environ.get("UVAH_GUARD_LOG") or (RUNTIME / "guard_log.jsonl"))
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(entry, ensure_ascii=True) + "\n")
    except OSError:
        pass


def main() -> int:
    try:
        d = json.loads(sys.stdin.read() or "{}")
        if not isinstance(d, dict) or not d.get("tool_name"):
            raise ValueError("no tool call on stdin")
        tool = d["tool_name"]
        reason = check(tool, d.get("tool_input") or {}, d.get("cwd") or os.getcwd())
    except Exception:                       # fail closed: an unreadable request or a failing rule blocks the call
        sys.stderr.write("Blocked: the access guard could not check this call.\n")
        return 2
    if reason:
        _log(dict(t=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), tool=tool, reason=reason, session=d.get("session_id"),
                  window=os.environ.get("UVAH_WINDOW")))
        # The agent sees only a generic sentence. The detail (which rule fired, which fragment) stays in the guard log.
        public = "path is outside the run folder" if "path" in reason or "folder" in reason else "this command is not allowed in this run"
        sys.stderr.write(f"Blocked: {public}.\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
