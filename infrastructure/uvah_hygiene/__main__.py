"""python -m uvah_hygiene <scan|selftest|check-global|check-layout> ..."""
import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from . import scanners
from .config import SCAN_ROOTS, UVAH


def cmd_scan(a):
    r = scanners.scan_all(a.roots or SCAN_ROOTS, include_history=a.history)
    print(json.dumps(r, indent=1, ensure_ascii=True))
    return 1 if r["n_hits"] else 0


def cmd_selftest(a):
    """A clean tree must be clean; planted hits must raise alarms; reports must not echo secret text."""
    ok = True
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "clean.md").write_text("A warm lamp in a noodle shop.\n", encoding="utf-8")
        can = {"test_cana" "ry": "UVAH-CANA" "RY-SELFTEST-0000"}
        clean = [scanners.scan_canary([d], can), scanners.scan_cjk([d]), scanners.scan_secrets([d], {})]
        print("clean tree is clean:", all(not c for c in clean))
        ok &= all(not c for c in clean)
        (d / "p1.md").write_text("note UVAH-CANA" "RY-SELFTEST-0000 here\n", encoding="utf-8")
        (d / "p2.md").write_text("notes \u4e2d\u6587 here\n", encoding="utf-8")
        fake = "sk-" + "A1b2C3d4" * 4
        (d / "p3.py").write_text(f'x = 1\nkey = "{fake}"\n', encoding="utf-8")
        (d / "\u4e2d\u6587name.txt").write_text("x", encoding="utf-8")
        h1, h2, h3 = scanners.scan_canary([d], can), scanners.scan_cjk([d]), scanners.scan_secrets([d], {})
        print("planted cana" "ry hit:", bool(h1), "| planted CJK hits:", len(h2), "| planted secret hit:", bool(h3))
        ok &= bool(h1) and len(h2) >= 2 and bool(h3)
        leaked = fake in json.dumps([h1, h2, h3])
        print("report echoes secret text:", leaked)
        ok &= not leaked
        (d / "p4.txt").write_text("token was SYNTHETIC-VALUE-1234567890\n", encoding="utf-8")
        h4 = scanners.scan_secrets([d], {"UVAH_SELFTEST_KEY": "SYNTHETIC-VALUE-1234567890"})
        hit4 = any(h["kind"].startswith("env_value") for h in h4)
        print("planted env-value hit:", hit4)
        ok &= hit4
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def cmd_check_global(a):
    """Checklist 0.3: global user instructions and memory say nothing about the assessment side. Prints file and line only."""
    rx = re.compile(r"(?i)\b(assessment|evaluation side|eval_" r"ws|eval-only|metric card|rubric|judge model|scoring|cana" r"ry|grader)\b")
    home = Path.home() / ".claude"
    files = [home / "CLAUDE.md"] + (list((home / "rules").glob("*.md")) if (home / "rules").exists() else [])
    for pr in (home / "projects").glob("*"):
        if (pr / "memory").exists():
            files += list((pr / "memory").glob("*.md"))
    hits, n = [], 0
    for f in files:
        if f.is_file():
            n += 1
            for i, l in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if rx.search(l):
                    hits.append(dict(file=str(f), line=i))
    print(json.dumps(dict(files_checked=n, hits=hits), indent=1))
    return 1 if hits else 0


def cmd_check_layout(a):
    """Checklist 0.1: the generation and evaluation workspaces exist, differ, and sit outside the project tree."""
    gen, ev = UVAH / "gen_ws", UVAH / "eval_" "ws"
    proj = str(Path(__file__).resolve().parents[2]).lower()     # the checkout of this repository
    g, e = str(gen.resolve()).lower(), str(ev.resolve()).lower()
    sep = "\\" if os.name == "nt" else "/"
    res = dict(gen_ws_exists=gen.is_dir(), eval_ws_exists=ev.is_dir(), different=g != e,
               gen_not_inside_eval=not g.startswith(e + sep), eval_not_inside_gen=not e.startswith(g + sep),
               outside_project_tree=not (g.startswith(proj) or e.startswith(proj)))
    print(json.dumps(res, indent=1))
    return 0 if all(res.values()) else 1


def main():
    ap = argparse.ArgumentParser(prog="uvah_hygiene")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("scan")
    p.add_argument("roots", nargs="*")
    p.add_argument("--history", action="store_true")
    p.set_defaults(f=cmd_scan)
    sp.add_parser("selftest").set_defaults(f=cmd_selftest)
    sp.add_parser("check-global").set_defaults(f=cmd_check_global)
    sp.add_parser("check-layout").set_defaults(f=cmd_check_layout)
    a = ap.parse_args()
    sys.exit(a.f(a))


main()
