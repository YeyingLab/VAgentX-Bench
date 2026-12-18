"""Hygiene configuration: protected paths, canaries, scan roots. All values are plain data (English only).
Roots follow UVAH_ROOT (an absolute path, e.g. /srv/uvah). Without it the import exits with code 2, so the guard hook blocks the call.
UVAH_PROTECTED may add path fragments (separated by the OS path separator) that sessions must never touch."""
import json
import os
from pathlib import Path

from uvah_bus.common import uvah_root

UVAH = uvah_root()
RUNTIME = Path(os.environ.get("UVAH_SHARED_RUNTIME") or (UVAH / "shared" / "runtime"))
ROOT_NAME = UVAH.name.lower() or "uvah"          # last folder of the root; guard fragments are written relative to it


def _p(*parts) -> str:
    return str(UVAH.joinpath(*parts))


# Path fragments (lowercase, forward slashes) that generation-side sessions must never touch.
PROTECTED_FRAGMENTS = [f"{ROOT_NAME}/eval_" "ws", "eval_" "only", "zh_" "reference"]
PROTECTED_FRAGMENTS += [x.strip().replace("\\", "/").lower() for x in os.environ.get("UVAH_PROTECTED", "").split(os.pathsep) if x.strip()]

# Roots a generation-side session may use with file tools (Read/Edit/Write/Glob/Grep).
ALLOWED_ROOTS = [_p("gen_ws"), _p("runs"), _p("shared", "briefs"), _p("shared", "TOOLS.md")]
# Extra fragments a shell command may not mention (agents run the film tools as `python -m ...`; they have no reason to name these folders).
SHELL_BLOCKED_FRAGMENTS = [f"{ROOT_NAME}/repos", f"{ROOT_NAME}/shared", f"{ROOT_NAME}/venvs", f"{ROOT_NAME}/tools", "session_settings",
                           f"{ROOT_NAME}/gen_ws/.claude"]
# Inside gen_ws a session may use only its own session folder (UVAH_SESSION_DIR when set).
GEN_WS_ROOT = _p("gen_ws")
# Inside the runs root only the run folder named by UVAH_RUN_DIR is allowed (when that variable is set).
RUNS_ROOT = _p("runs")

# Default roots for the agent-visible content scans (CJK, marker tokens, secrets).
SCAN_ROOTS = [_p("gen_ws"), _p("shared", "gen_docs"), _p("shared", "briefs"), _p("shared", "CONTRACTS.md"),
              _p("repos", "bus"), _p("runs")]
TEXT_EXT = {".md", ".txt", ".py", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".cfg", ".ini", ".ps1", ".bat", ".sh", ".html", ".csv"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "_shim_cwd"}

# Canary tokens. They are random markers meant to be planted in evaluation-side material by its owner.
# If one ever shows up on the generation side, evaluation material was read or copied.
def load_canaries() -> dict:
    p = RUNTIME / "canaries.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {}
