"""Create a story directory following the layout of contract section 6 (meta.json, re-run suffixes)."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

from .common import now, uvah_root
from .store import RunContext

RUNS_ROOT = Path(os.environ.get("UVAH_RUNS_ROOT") or (uvah_root() / "runs"))


def new_story_dir(window: str, condition: str, kind: str, story: str, backend: str, budget_usd: float = 8.0,
                  brief_sha256: Optional[str] = None, fidelity: Optional[str] = None, notes: str = "",
                  runs_root: Optional[Path] = None) -> RunContext:
    """Create runs/main/<condition>.<kind>/<story>[__rNN] without overwriting an earlier run. Returns its RunContext."""
    label = f"{condition}.{kind}"
    base = (runs_root or RUNS_ROOT) / window / label
    base.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        name = story if n == 1 else f"{story}__r{n:02d}"
        d = base / name
        try:
            d.mkdir()
            break
        except FileExistsError:
            n += 1
    run_id = f"{window}.{label}.{story}.r{n:02d}"
    meta = dict(schema="uvah.meta/0.1", run_id=run_id, window=window, condition=condition, kind=kind, story=story,
                brief_sha256=brief_sha256, backend=backend, budget_usd=budget_usd, started_at=now()[0], finished_at=None,
                fidelity=fidelity, notes=notes)
    (d / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return RunContext(d.resolve(), window, label, story, run_id, backend)


def update_meta(story_dir, **kw):
    p = Path(story_dir) / "meta.json"
    m = json.loads(p.read_text(encoding="utf-8"))
    m.update(kw)
    p.write_text(json.dumps(m, indent=1), encoding="utf-8")
