"""Platform helpers (Windows development machines and Linux servers): process checks, process-tree kill, free memory, external tools.

External programs are looked up by environment variable first (UVAH_FFMPEG, UVAH_FFPROBE), then on PATH. A missing program raises
ToolMissing with a message that names the variable to set; nothing falls back silently."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
from pathlib import Path


class ToolMissing(RuntimeError):
    pass


def find_tool(name: str) -> str:
    """Path of an external program (`ffmpeg`, `ffprobe`). Override with UVAH_<NAME> (full path)."""
    var = "UVAH_" + name.upper()
    given = os.environ.get(var)
    if given:
        if Path(given).is_file():
            return given
        raise ToolMissing(f"{var} is set to '{given}' but that file does not exist")
    found = shutil.which(name)
    if not found:
        raise ToolMissing(f"'{name}' was not found on PATH; install it or set {var} to its full path")
    return found


def tool_cmd(cmd: list) -> list:
    """Replace a bare program name in cmd[0] by the resolved path (only for the tools handled by find_tool)."""
    if cmd and cmd[0] in ("ffmpeg", "ffprobe"):
        return [find_tool(cmd[0])] + list(cmd[1:])
    return list(cmd)


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True                      # exists, owned by another user
    except OSError:
        return False
    return True


def popen_group_kwargs() -> dict:
    """Popen keyword arguments that put the child in its own process group (so the whole tree can be stopped)."""
    if os.name == "nt":
        return dict(creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    return dict(start_new_session=True)


def kill_tree(proc) -> None:
    """Stop a child process and everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except OSError:
            pass


def memory_status() -> dict:
    """{'free_gb': float, 'commit_pct': float|None}. On Linux: MemAvailable and the commit ratio from /proc/meminfo."""
    if os.name == "nt":
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong), ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        commit = 100.0 * (1 - m.ullAvailPageFile / m.ullTotalPageFile) if m.ullTotalPageFile else None
        return dict(free_gb=m.ullAvailPhys / 2**30, commit_pct=commit)
    info = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = line.partition(":")
            info[k] = int(v.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        return dict(free_gb=float("inf"), commit_pct=None)
    free = info.get("MemAvailable", info.get("MemFree", 0)) / 2**30
    lim, cur = info.get("CommitLimit"), info.get("Committed_AS")
    return dict(free_gb=free, commit_pct=(100.0 * cur / lim) if lim and cur is not None else None)
