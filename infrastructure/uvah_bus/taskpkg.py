"""Task-package loader for the GENERATION side (`generation_pkg`): format check first, SHA-256 check against MANIFEST.json, then the tasks.

  generation_pkg/
    MANIFEST.json        {"version": ..., "files": {"<relative path>": "<sha256>", ...}}
    README.md, tasks_index.json
    tasks/<id>/brief.natural.md, brief.structured.md (most tasks), constraints.yaml, deliverables.yaml, inputs/ (when the task has reference images)

Rules enforced here (any breach raises PackageError and nothing is returned):
  * the package is read-only to this code; it never writes inside it;
  * a folder or file that looks like evaluation material (an evaluation-only folder, an evaluation package, sealed items, judge material) anywhere under the
    package root aborts the load at once (EvalMaterialFound) before a single file is hashed or read;
  * every file listed in MANIFEST.json must exist and match its SHA-256; a file that exists but is not listed is an error as well;
  * file names in the manifest must stay inside the package (no absolute paths, no `..`)."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

EVAL_NAME = re.compile(r"(?i)^(eval_" r"only|eval_" r"pkg|evaluation.*|eval_" r"ws|sealed.*|judge.*|rubric.*|gold.*|providers\.evaluation\.ya?ml)$")


class PackageError(Exception):
    pass


class EvalMaterialFound(PackageError):
    """Evaluation-side material is present under the generation package. Stop and report; do not continue."""


@dataclass
class Task:
    id: str
    title: str
    index: dict
    brief_natural: Optional[str]
    brief_structured: Optional[str]
    constraints_text: str
    deliverables_text: str
    inputs: list = field(default_factory=list)       # absolute Paths of reference images (tasks/<id>/inputs/*)

    def brief(self, kind: str) -> str:
        """`natural` or `structured` brief text; a task without that arm raises PackageError (it is N/A for that arm)."""
        t = self.brief_natural if kind in ("nat", "natural") else self.brief_structured
        if t is None:
            raise PackageError(f"task {self.id} has no {kind} brief")
        return t


@dataclass
class Package:
    root: Path
    version: str
    manifest_sha256: str
    index: dict
    tasks: dict

    def task(self, task_id: str) -> Task:
        if task_id not in self.tasks:
            raise PackageError(f"task {task_id} is not in the package")
        return self.tasks[task_id]


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _scan_for_eval(root: Path):
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        for part in rel.parts:
            if EVAL_NAME.match(part):
                raise EvalMaterialFound(f"evaluation-side material under the generation package: {rel.as_posix()}")


def verify_package(root) -> dict:
    """Check the whole package. Returns {version, manifest_sha256, files}. Raises PackageError / EvalMaterialFound."""
    root = Path(root)
    if not root.is_dir():
        raise PackageError(f"package folder not found: {root.name}")
    _scan_for_eval(root)                                           # before anything is hashed or read
    mp = root / "MANIFEST.json"
    if not mp.is_file():
        raise PackageError("MANIFEST.json is missing")
    mraw = mp.read_bytes()
    try:
        man = json.loads(mraw.decode("utf-8"))
    except ValueError:
        raise PackageError("MANIFEST.json is not valid JSON") from None
    files = man.get("files")
    if not isinstance(files, dict) or not files:
        raise PackageError("MANIFEST.json has no file list")
    rootr = root.resolve()
    for rel, want in files.items():
        parts = Path(rel).parts
        if Path(rel).is_absolute() or ".." in parts or any(EVAL_NAME.match(x) for x in parts):
            raise (EvalMaterialFound if any(EVAL_NAME.match(x) for x in parts) else PackageError)(f"unsafe or evaluation-side path in the manifest: {rel}")
        f = (root / rel)
        try:
            f.resolve().relative_to(rootr)
        except ValueError:
            raise PackageError(f"manifest path leaves the package: {rel}") from None
        if not f.is_file():
            raise PackageError(f"listed file is missing: {rel}")
        if _sha(f) != want:
            raise PackageError(f"SHA-256 mismatch: {rel}")
    listed = {Path(r).as_posix() for r in files}
    for f in root.rglob("*"):
        if f.is_file():
            r = f.relative_to(root).as_posix()
            if r != "MANIFEST.json" and r not in listed:
                raise PackageError(f"file is not listed in the manifest: {r}")
    return dict(version=man.get("version"), manifest_sha256=hashlib.sha256(mraw).hexdigest(), files=len(files))


def load_package(root) -> Package:
    """Verify, then load. The only way to get task text: nothing is readable before verification passes."""
    root = Path(root)
    info = verify_package(root)
    idx = json.loads((root / "tasks_index.json").read_text(encoding="utf-8"))
    tasks = {}
    for t in idx.get("tasks", []):
        tid = t["id"]
        d = root / "tasks" / tid
        rd = lambda n: (d / n).read_text(encoding="utf-8") if (d / n).is_file() else None
        inputs = sorted((d / "inputs").glob("*")) if (d / "inputs").is_dir() else []
        tasks[tid] = Task(id=tid, title=t.get("title", ""), index=t, brief_natural=rd("brief.natural.md"), brief_structured=rd("brief.structured.md"),
                          constraints_text=rd("constraints.yaml") or "", deliverables_text=rd("deliverables.yaml") or "",
                          inputs=[p.resolve() for p in inputs if p.is_file()])
    return Package(root=root.resolve(), version=info["version"], manifest_sha256=info["manifest_sha256"], index=idx, tasks=tasks)
