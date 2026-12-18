"""Workspace location and deny-list helpers. Everything here fails closed: a missing or unsafe setting raises.

VAX_WORKSPACE   required, absolute path of a folder OUTSIDE this repository; sandboxes and results are written under it.
VAX_PROTECTED   optional, extra absolute folders the judge must never read (separated by the OS path separator),
                for example your agent run folders.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class ConfigError(RuntimeError):
    pass


def _absolute(value: str, name: str) -> Path:
    p = Path(value)
    if not p.is_absolute():
        raise ConfigError(f"{name} must be an absolute path, got {value!r}")
    return p.resolve()


def _inside(p: Path, root: Path) -> bool:
    return p == root or root in p.parents


def _workspace() -> Path:
    value = os.environ.get("VAX_WORKSPACE", "").strip()
    if not value:
        raise ConfigError("VAX_WORKSPACE is not set. Set it to an absolute folder outside the repository.")
    p = _absolute(value, "VAX_WORKSPACE")
    if _inside(p, REPO) or _inside(REPO, p):
        raise ConfigError("VAX_WORKSPACE must not contain, or lie inside, the repository.")
    if p.parent == p:
        raise ConfigError("VAX_WORKSPACE must not be a drive or filesystem root.")
    return p


WORK = _workspace()
EVAL_WS = WORK / "eval_ws"
SANDBOXES = EVAL_WS / "sandboxes"


def protected() -> list:
    raw = os.environ.get("VAX_PROTECTED", "")
    return [_absolute(x.strip(), "VAX_PROTECTED") for x in raw.split(os.pathsep) if x.strip()]


def _siblings_along(top: Path, target: Path) -> list:
    """Every entry under `top` that is not on the way down to `target`."""
    out, cur = [], top
    for part in target.relative_to(top).parts:
        try:
            out += [c for c in sorted(cur.iterdir()) if os.path.normcase(c.name) != os.path.normcase(part)]
        except OSError as e:
            raise ConfigError(f"cannot list {cur} to build the deny list: {e}") from e
        cur = cur / part
    return out


def deny_list(sandbox: Path) -> list:
    """Folders and files the judge process is denied. Built at call time, so later-created siblings are included."""
    sandbox = Path(sandbox).resolve()
    if not _inside(sandbox, SANDBOXES) or sandbox == SANDBOXES:
        raise ConfigError(f"the sandbox must lie under {SANDBOXES}")
    SANDBOXES.mkdir(parents=True, exist_ok=True)
    deny = [REPO] + protected()
    deny += _siblings_along(WORK, SANDBOXES)
    home = Path.home().resolve()
    if _inside(WORK, home):
        deny += _siblings_along(home, WORK)
    else:
        deny.append(home)
    for p in deny:
        if _inside(sandbox, p):
            raise ConfigError(f"deny entry {p} contains the sandbox; move VAX_WORKSPACE or fix VAX_PROTECTED")
    return [str(p) for p in deny]
