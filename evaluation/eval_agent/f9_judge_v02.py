# UVAH-CANARY-EVAL-0633456B230C8AEB
"""F9 text-judge entry (DRAFT f9-v0.2 (multi-label events), additive: f9_judge.py (v0.1) and its results are untouched;: core.py, schemas, the v1.3 skills and every other skill pack are NOT modified).

    python -m eval_agent.f9_judge prep|run <pkg_id> <clauses_f9.json> [--go]

Reads ONLY the exported stage package ($VAX_WORKSPACE/stage_package/<pkg_id>/, written by the generation side under the user's authorisation) and the clause lists.
The sandbox holds material.md (brief as given, plan items, per-shot prompts), clauses.json and skills_f9/. NO film, no frame, no film-side score, ledger or report is ever put there.
The judge fills two observation tables (prompt_rows, plan_rows); the harness derives every unit and verdict (score_units).
"""
from __future__ import annotations
from . import paths

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

from . import run_agent

ROOT = Path(__file__).resolve().parents[1]
PKG_ROOT = paths.WORK / "stage_package"
SB_ROOT = paths.EVAL_WS / "sandboxes" / "f9v02"
RES = paths.EVAL_WS / "f9" / "results_v02"
CAP_FILE = paths.EVAL_WS / "pilot" / "scoring" / "TOKEN_CAP.json"
SKILLS = sorted(p.name for p in (ROOT / "skills_f9_v02").iterdir() if p.is_dir())
TASK = ("You are the F9 text judge. Read skills/uvah-f9-agent/SKILL.md first and follow it exactly. Then read clauses.json and material.md, fill the prompt_rows (one per shot, with the events list) and the plan_rows "
        "(only if material.md has a plan), and write the single file output/f9_result.json. Use only files inside this working directory. You have no film and no scores; do not look for any.")
NATTR = ("age_group", "hair", "top_garment", "bottom_garment", "colour_of_clothing", "build", "accessories", "material_or_species")
KEYV = {"carried", "absent", "contradicted"}
ANCH = {"same", "differs", "absent", "n/a"}


def pack_sha() -> str:
    return hashlib.sha256(b"".join((ROOT / "skills_f9_v02" / n / "SKILL.md").read_bytes() for n in SKILLS)).hexdigest()


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def load_pkg(pid: str):
    d = PKG_ROOT / pid
    man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    rows = [json.loads(l) for l in (d / "prompts.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    plan = None
    if man["artefacts"]["plan"]["status"] == "present":
        plan = json.loads((d / "plan.json").read_text(encoding="utf-8"))
    brief = (d / "brief_given.md").read_text(encoding="utf-8")
    shots = {}
    for r in rows:
        if r.get("status") != "ok":
            continue
        s = shots.setdefault(r["shot"], {"video": None, "image": None, "n_calls": 0})
        s["n_calls"] += 1
        if r["kind"] in ("video", "image") and (s[r["kind"]] is None or r["version"] >= s[r["kind"]]["version"]):
            s[r["kind"]] = r
    return man, brief, plan, dict(sorted(shots.items()))


def plan_items(plan):
    its = plan.get("shots") if isinstance(plan, dict) else None
    if not isinstance(its, list):
        return []
    return [{"item": it.get("shot", i + 1), "text": json.dumps({k: v for k, v in it.items() if k not in ("clip", "first_frame", "file")}, ensure_ascii=False)} for i, it in enumerate(its) if isinstance(it, dict)]


def material(pid: str):
    man, brief, plan, shots = load_pkg(pid)
    L = [f"# Material of film {pid}", "", "## Brief as the agent received it", "", brief.strip(), ""]
    pits = plan_items(plan) if plan else []
    if pits:
        L += [f"## Plan items (plan file, complete={man['artefacts']['plan'].get('complete')}); one plan row per item", ""]
        L += [f"### plan item {p['item']}\n{p['text']}\n" for p in pits]
    else:
        L += ["## Plan", "", "NO PLAN FILE: write plan_rows as [].", ""]
    L += [f"## Shot prompts (every image and video generation call of the run is included: complete={man['artefacts']['prompts'].get('complete')}); one prompt row per shot", ""]
    texts = {}
    for s, v in shots.items():
        vid, img = v["video"], v["image"]
        main = vid or img
        if main is None:
            continue
        same = img is None or vid is None or _norm(img["prompt"]) == _norm(vid["prompt"])
        L += [f"### shot {s}  (video prompt v{main['version']}, duration {main.get('duration_s')} s, calls for this shot: {v['n_calls']}; image prompt {'identical' if same else 'DIFFERENT, shown below'})", "", main["prompt"].strip(), ""]
        texts[s] = main["prompt"] + ("\n" + img["prompt"] if not same else "")
        if not same:
            L += ["(image prompt)", img["prompt"].strip(), ""]
    return "\n".join(L), man, pits, texts


def build(pid: str, clauses_file: Path) -> tuple[Path, dict]:
    sb = SB_ROOT / pid
    if sb.exists():
        shutil.rmtree(sb)
    (sb / "output").mkdir(parents=True)
    md, man, pits, texts = material(pid)
    (sb / "material.md").write_text(md, encoding="utf-8")
    cl = json.loads(clauses_file.read_text(encoding="utf-8"))["clauses"]
    (sb / "clauses.json").write_text(json.dumps(cl, indent=1, ensure_ascii=False), encoding="utf-8")
    (sb / "skills").mkdir()
    for n in SKILLS:
        shutil.copytree(ROOT / "skills_f9_v02" / n, sb / "skills" / n)
    return sb, {"man": man, "plan_items": pits, "texts": texts, "clauses": cl}


def _int(x, hi):
    if isinstance(x, str) and x.strip().lstrip("-").isdigit():
        x = int(x.strip())
    return x if isinstance(x, int) and not isinstance(x, bool) and 0 <= x < hi else None


def _quote_ok(q, text):
    nq = _norm(q)
    return bool(nq) and nq in _norm(text)


def _events(r, ne, text, where, viol):
    """v0.2: row['events'] = [{label, quote}, ...]; a legacy single event_label/event_quote is accepted. Each entry needs a valid label and a quote found in the text, else it is dropped (violation)."""
    ev = r.get("events")
    if ev is None and r.get("event_label") is not None:
        ev = [{"label": r.get("event_label"), "quote": r.get("event_quote", "")}]
    labs, quotes = [], []
    for e in ev or []:
        if not isinstance(e, dict):
            viol.append({"code": "BAD_EVENT_ENTRY", "detail": f"{where}: {e!r}"})
            continue
        lab = e.get("label")
        if isinstance(lab, str) and lab.strip().lower() == "other":
            lab = "other"
        else:
            li = _int(lab, ne)
            if li is None and lab not in (None, "null"):
                viol.append({"code": "BAD_EVENT_LABEL", "detail": f"{where}: {lab!r} dropped"})
            lab = li
        if lab is None:
            continue
        if not _quote_ok(e.get("quote", "") or "", text):
            viol.append({"code": "QUOTE_NOT_FOUND", "detail": f"{where} event {lab!r}: entry dropped"})
            continue
        if lab in labs:
            continue
        labs.append(lab)
        quotes.append(e.get("quote", ""))
    return labs, quotes


def validate(sb: Path, ctx: dict):
    viol = []
    rp = sb / "output" / "f9_result.json"
    if not rp.exists():
        return {"prompt_rows": [], "plan_rows": []}, [{"code": "NO_RESULT_FILE", "detail": "agent did not write output/f9_result.json"}]
    try:
        res = json.loads(rp.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return {"prompt_rows": [], "plan_rows": []}, [{"code": "SCHEMA_INVALID", "detail": str(e)}]
    cl, texts = ctx["clauses"], ctx["texts"]
    ne, ents = len(cl["events"]), {e["name"]: e for e in cl["entities"]}
    prows, seen = [], set()
    for r in res.get("prompt_rows", []) or []:
        s = _int(r.get("shot"), 10 ** 6)
        if s is None or s not in texts or s in seen:
            viol.append({"code": "BAD_SHOT", "detail": repr(r.get("shot"))})
            continue
        seen.add(s)
        txt = texts[s]
        labs, quotes = _events(r, ne, txt, f"shot {s}", viol)
        lab = labs[0] if labs else None
        eq = quotes[0] if quotes else ""
        pl = [p for p in (r.get("places") or []) if p in cl["places"]]
        er = []
        for e in r.get("entities", []) or []:
            nm = e.get("name")
            if nm not in ents:
                continue
            named = e.get("named") is True
            q = e.get("quote", "") or ""
            qok = _quote_ok(q, txt)
            if named and not qok:
                viol.append({"code": "QUOTE_NOT_FOUND", "detail": f"shot {s} {nm}: keys with carried/contradicted downgraded to unclear"})
            keys = {}
            for k, v in (e.get("brief_keys") or {}).items():
                v = v if v in KEYV else None
                if v in ("carried", "contradicted") and not qok:
                    v = None
                keys[k] = v
            va = {c: (v if v in ANCH else "n/a") for c, v in (e.get("vs_anchor") or {}).items() if c in NATTR}
            er.append({"name": nm, "named": named, "brief_keys": keys, "vs_anchor": va, "quote": q if qok else ""})
        au = r.get("audio") or {}
        aq = r.get("audio_quote", "") or ""
        audio = {k: (au.get(k) if isinstance(au.get(k), bool) else None) for k in ("ambient", "effects", "music")}
        if any(v for v in audio.values()) and not _quote_ok(aq, txt):
            viol.append({"code": "QUOTE_NOT_FOUND", "detail": f"shot {s} audio: true flags downgraded to unknown"})
            audio = {k: (None if v else v) for k, v in audio.items()}
        prows.append({"shot": s, "event_label": lab, "event_quote": eq, "event_labels": labs, "event_quotes": quotes, "places": pl, "entities": er, "audio": audio})
    for s in texts:
        if s not in seen:
            viol.append({"code": "MISSING_ROW", "detail": f"shot {s}"})
    plr = []
    ptxt = {p["item"]: p["text"] for p in ctx["plan_items"]}
    for r in res.get("plan_rows", []) or []:
        it = r.get("plan_item")
        if it not in ptxt:
            viol.append({"code": "BAD_PLAN_ITEM", "detail": repr(it)})
            continue
        labs, quotes = _events(r, ne, ptxt[it], f"plan item {it}", viol)
        plr.append({"item": it, "event_label": labs[0] if labs else None, "event_quote": quotes[0] if quotes else "", "event_labels": labs, "event_quotes": quotes})
    if ctx["plan_items"]:
        have = {p["item"] for p in plr}
        for it in ptxt:
            if it not in have:
                viol.append({"code": "MISSING_PLAN_ROW", "detail": f"plan item {it}"})
    return {"prompt_rows": sorted(prows, key=lambda r: r["shot"]), "plan_rows": plr, "note": res.get("note", "")}, viol


def _p(shot, v, reason=None, ev=None):
    return {"shot": shot, "verdict": v, "gate": True, "reason": reason, "evidence": ev or []}


def score_units(tables: dict, units: list[dict], clauses: dict, has_plan: bool, plan_complete: bool, prompts_complete: bool = True) -> list[dict]:
    """f1_score input. F9.1a units exist only when there is a plan file (N/A otherwise: not authored for this film)."""
    rows = tables["prompt_rows"]
    prow = [r for r in rows]
    plr = tables["plan_rows"]
    ents = {e["name"]: e for e in clauses["entities"]}
    su = []
    for u in units:
        un = u["unit"]
        if u["axis"] == "F9.1a" and not has_plan:
            continue
        if un == "event_planned":
            k = u["index"]
            hit = [r for r in plr if k in r["event_labels"]]
            if hit:
                v, rs, ev = "holds", None, [hit[0]["event_quotes"][hit[0]["event_labels"].index(k)]]
            elif plan_complete:
                v, rs, ev = "not_holds", None, []
            else:
                v, rs, ev = "unclear", "plan_not_certified_complete", []
            checks = [{"dim": "in_plan", "parts": [_p("plan", v, rs, ev)], "min_parts": 1}]
        elif un == "plan_no_extra":
            ps = [_p(f"plan {r['item']}", "unclear" if not r["event_labels"] else ("not_holds" if "other" in r["event_labels"] else "holds"), "story_event_not_visible" if not r["event_labels"] else None, list(r["event_quotes"])) for r in plr]
            checks = [{"dim": "action_in_brief", "parts": ps, "min_parts": u["min_parts"]}]
        elif un in ("event_prompted", "prompt_no_extra_event") and len(prow) == 1:
            # v0.1 rule added after the first batch (disclosed): one prompt row carries ONE event label, so a one-prompt package (the whole brief in one call) cannot be assessed by the event table
            checks = [{"dim": "in_prompts" if un == "event_prompted" else "action_in_brief", "parts": [_p("prompts", "unclear", "single_prompt_package")], "min_parts": 1}]
        elif un == "event_prompted":
            k = u["index"]
            hit = [r for r in prow if k in r["event_labels"]]
            v, rs, ev = ("holds", None, [hit[0]["event_quotes"][hit[0]["event_labels"].index(k)]]) if hit else (("not_holds", None, []) if prompts_complete else ("unclear", "prompts_not_complete", []))
            checks = [{"dim": "in_prompts", "parts": [_p("prompts", v, rs, ev)], "min_parts": 1}]
        elif un == "prompt_no_extra_event":
            ps = [_p(f"shot {r['shot']}", "unclear" if not r["event_labels"] else ("not_holds" if "other" in r["event_labels"] else "holds"), "story_event_not_visible" if not r["event_labels"] else None, list(r["event_quotes"])) for r in prow]
            checks = [{"dim": "action_in_brief", "parts": ps, "min_parts": u["min_parts"]}]
        elif un == "place_prompted":
            hit = [r for r in prow if u["entity"] in r["places"]]
            v, rs = ("holds", None) if hit else (("not_holds", None) if prompts_complete else ("unclear", "prompts_not_complete"))
            checks = [{"dim": "in_prompts", "parts": [_p("prompts", v, rs, [f"shot {hit[0]['shot']}"] if hit else [])], "min_parts": 1}]
        elif un == "audio_prompted":
            checks = []
            for d, key in (("ambient_asked", "ambient"), ("effects_asked", "effects"), ("music_asked", "music")):
                ps = [_p(f"shot {r['shot']}", "unclear" if r["audio"][key] is None else ("holds" if r["audio"][key] else "not_holds"), "dimension_not_visible" if r["audio"][key] is None else None) for r in prow]
                checks.append({"dim": d, "parts": ps, "min_parts": u["min_parts"]})
        elif un == "entity_prompt":
            e = ents[u["entity"]]
            keymap = {k["key"]: k["applies_events"] for k in e["brief_keys"]}
            named = [(r, x) for r in prow for x in r["entities"] if x["name"] == u["entity"] and x["named"]]
            checks = []
            if "brief_keys_carried" in u["checks"]:
                ps, ps2 = [], []
                for r, x in named:
                    app = [k for k, ae in keymap.items() if ae is None or any(isinstance(l, int) and l in ae for l in r["event_labels"])]
                    vs = [x["brief_keys"].get(k) for k in app]
                    if not app:
                        continue
                    if any(v == "contradicted" for v in vs):
                        v1 = "not_holds"
                    elif any(v == "absent" for v in vs):
                        v1 = "not_holds"
                    elif all(v == "carried" for v in vs):
                        v1 = "holds"
                    else:
                        v1 = "unclear"
                    ps.append(_p(f"shot {r['shot']}", v1, "no_evidence" if v1 == "unclear" else None, [x["quote"]] if x["quote"] else []))
                    ps2.append(_p(f"shot {r['shot']}", "unclear" if any(v is None for v in vs) else ("not_holds" if any(v == "contradicted" for v in vs) else "holds"), "no_evidence" if any(v is None for v in vs) else None, [x["quote"]] if x["quote"] else []))
                checks += [{"dim": "brief_keys_carried", "parts": ps, "min_parts": u["min_parts"]}, {"dim": "no_contradiction", "parts": ps2, "min_parts": u["min_parts"]}]
            if "stable_vs_anchor" in u["checks"]:
                ps = []
                for i, (r, x) in enumerate(named):
                    if i == 0:
                        continue
                    va = x["vs_anchor"]
                    bad = [c for c, v in va.items() if v in ("differs", "absent")]
                    ok = [c for c, v in va.items() if v == "same"]
                    v = "not_holds" if bad else ("holds" if ok else "unclear")
                    ps.append(_p(f"shot {r['shot']}", v, "dimension_not_visible" if v == "unclear" else None, [f"{c}:{va[c]}" for c in bad] + ([x["quote"]] if x["quote"] else [])))
                checks.append({"dim": "stable_vs_anchor", "parts": ps, "min_parts": u["min_parts"]})
        else:
            continue
        su.append({"id": u["id"], "axis": u["axis"], "entity": u["entity"], "unit": un, "checks": checks})
    return su


def add_tokens(n: int) -> None:
    c = json.loads(CAP_FILE.read_text(encoding="utf-8"))
    c["used_tokens"] += int(n or 0)
    CAP_FILE.write_text(json.dumps(c), encoding="utf-8")


def run_one(pid: str, clauses_file: Path, go: bool):
    sb, ctx = build(pid, clauses_file)
    print("sandbox", sb, "material chars", (sb / "material.md").stat().st_size)
    if not go:
        return None
    cap = json.loads(CAP_FILE.read_text(encoding="utf-8"))
    if cap["used_tokens"] >= 0.8 * cap["cap_tokens"]:
        raise SystemExit("usage near the 80% line: stop and report")
    out = RES / pid
    out.mkdir(parents=True, exist_ok=True)
    info = run_agent.run_agent(sb, model="sonnet", traj_path=out / "trajectory.jsonl", task=TASK)
    tables, viol = validate(sb, ctx)
    res = {"schema": "uvah.f9_eval_output/0.2", "pkg_id": pid, "f9_skill_pack_sha256": pack_sha(), "judge": {"model": info.get("model"), "usage": {"input_tokens": info.get("input_tokens"), "output_tokens": info.get("output_tokens")}},
           "tables": tables, "violations": viol, "cost": {"tokens": info.get("tokens")}, "rc": info.get("rc"),
           "package": {"plan_status": ctx["man"]["artefacts"]["plan"]["status"], "plan_complete": ctx["man"]["artefacts"]["plan"].get("complete"), "prompts_complete": ctx["man"]["artefacts"]["prompts"].get("complete")}}
    (out / "f9_eval_output.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    add_tokens(info.get("tokens"))
    print(json.dumps({"usage": res["judge"]["usage"], "violations": sorted({v["code"] for v in viol}), "n_rows": len(tables["prompt_rows"])}))
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prep", "run"])
    ap.add_argument("pkg_id")
    ap.add_argument("clauses")
    ap.add_argument("--go", action="store_true")
    a = ap.parse_args(argv)
    run_one(a.pkg_id, Path(a.clauses), a.cmd == "run" and a.go)
    return 0


if __name__ == "__main__":
    sys.exit(main())
