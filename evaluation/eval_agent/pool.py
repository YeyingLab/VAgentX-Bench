# UVAH-CANARY-EVAL-0633456B230C8AEB
"""Pooled confidence intervals and cross-judge disagreement.

    python -m eval_agent.pool pooled --dir <results dir A> [--dir B ...] [--out report.md]
    python -m eval_agent.pool compare --a <dir judge A> --b <dir judge B> [--out report.md] [--json out.json]

A directory holds one sub-folder per video with eval_output.json (matched across judges by sub-folder name).
No unit is dropped: unclear and missing units stay in every denominator that is named so.

pooled : per family, units pooled over videos: score (holds/valid), score_floor, score_ceiling, unclear_rate; 95% intervals by
         cluster bootstrap over videos (B = 2000, seed 42).
compare: per proposition 3-class agreement and Cohen's kappa (with cluster-bootstrap interval over videos), agreement when both
         judges are decisive (holds/not_holds), holds<->not_holds flips, unclear asymmetry, per-family mean absolute difference of
         score_floor and score, and a per-family `disagreement` = 1 - agreement over propositions of that family.
Cards whose rubric versions differ between the two judges are listed in the report (a difference there is not a judge difference).
"""
from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path

V = ["holds", "not_holds", "unclear"]


def load_dir(d: Path) -> dict[str, dict]:
    out = {}
    if (Path(d) / "eval_output.json").exists():          # a single-video folder
        j = json.loads((Path(d) / "eval_output.json").read_text(encoding="utf-8"))
        return {j.get("video_id", Path(d).name): j}
    for sub in sorted(Path(d).iterdir()):
        f = sub / "eval_output.json"
        if f.exists():
            out[sub.name] = json.loads(f.read_text(encoding="utf-8"))
    return out


def _stats(rows):
    h = sum(r["holds"] for r in rows); nh = sum(r["not_holds"] for r in rows)
    u = sum(r["unclear"] + r["missing"] for r in rows); n = h + nh + u
    return {"n": n, "score": h / (h + nh) if h + nh else None, "floor": h / n if n else None,
            "ceiling": (h + u) / n if n else None, "unclear": u / n if n else None}


def _q(xs, q):
    xs = sorted(x for x in xs if x is not None)
    return xs[int(q * (len(xs) - 1))] if xs else None


def pooled(dirs: list[Path], B: int = 2000) -> dict:
    vids = [v for d in dirs for v in load_dir(d).values()]
    rng = random.Random(42)
    out = {"videos": len(vids), "families": {}}
    for fam in sorted({f for v in vids for f in v["families"]}):
        rows = [dict(v["families"][fam]["counts"]) for v in vids if fam in v["families"]]
        pt = _stats(rows)
        boots = [_stats([rng.choice(rows) for _ in rows]) for _ in range(B)]
        out["families"][fam] = {"videos": len(rows), "units": pt["n"], **{
            k: {"point": pt[k], "ci95": [_q([b[k] for b in boots], 0.025), _q([b[k] for b in boots], 0.975)]}
            for k in ("score", "floor", "ceiling", "unclear")}}
    return out


def kappa(pairs):
    n = len(pairs)
    if not n:
        return None
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[v] * cb[v] for v in V) / n / n
    return (po - pe) / (1 - pe) if pe < 1 else None


def compare(da: Path, db: Path, B: int = 2000) -> dict:
    A, Bd = load_dir(da), load_dir(db)
    common = sorted(set(A) & set(Bd))
    per_video = {}
    cards_v = {}
    judge = {"a": None, "b": None}
    for vid in common:
        a, b = A[vid], Bd[vid]
        judge["a"], judge["b"] = a["judge"], b["judge"]
        va = {f["proposition_id"]: f["verdict"] for f in a["findings"]}
        vb = {f["proposition_id"]: f["verdict"] for f in b["findings"]}
        # a proposition judged by only one side counts as unclear on the other side (missing is not a pass)
        ids = sorted(set(va) | set(vb))
        per_video[vid] = [(pid, va.get(pid, "unclear"), vb.get(pid, "unclear")) for pid in ids]
        for c in a["inputs"].get("cards", []):
            cards_v.setdefault(c["id"], {})["a"] = c["version"]
        for c in b["inputs"].get("cards", []):
            cards_v.setdefault(c["id"], {})["b"] = c["version"]
    pairs = [(x, y) for rows in per_video.values() for _, x, y in rows]
    rng = random.Random(42)
    vids = list(per_video)

    def stat(sample):
        p = [(x, y) for v in sample for _, x, y in per_video[v]]
        dec = [(x, y) for x, y in p if x != "unclear" and y != "unclear"]
        return {"agree": sum(x == y for x, y in p) / len(p) if p else None, "kappa": kappa(p),
                "agree_decisive": sum(x == y for x, y in dec) / len(dec) if dec else None}
    pt = stat(vids)
    boots = [stat([rng.choice(vids) for _ in vids]) for _ in range(B)] if vids else []
    dec = [(x, y) for x, y in pairs if x != "unclear" and y != "unclear"]
    types = {}
    for rows in per_video.values():
        for pid, x, y in rows:
            t = pid.split(".")[1].split("#")[0] if "." in pid else "?"
            types.setdefault(t, []).append((x, y))
    fam = {}
    for vid in common:
        for f in set(A[vid]["families"]) & set(Bd[vid]["families"]):
            fa, fb = A[vid]["families"][f], Bd[vid]["families"][f]
            d = fam.setdefault(f, {"floor_diff": [], "score_diff": []})
            d["floor_diff"].append(abs(fa["score_floor"] - fb["score_floor"]))
            if fa["score"] is not None and fb["score"] is not None:
                d["score_diff"].append(abs(fa["score"] - fb["score"]))
    return {
        "videos": len(common), "propositions": len(pairs),
        "judge_a": judge["a"], "judge_b": judge["b"], "card_versions": cards_v,
        "agreement": {**{k: {"point": pt[k], "ci95": [_q([b[k] for b in boots], 0.025), _q([b[k] for b in boots], 0.975)]} for k in pt}},
        "decisive_pairs": len(dec),
        "holds_not_holds_flips": sum({x, y} == {"holds", "not_holds"} for x, y in pairs),
        "unclear_only_a": sum(x == "unclear" and y != "unclear" for x, y in pairs),
        "unclear_only_b": sum(y == "unclear" and x != "unclear" for x, y in pairs),
        "by_type": {t: {"n": len(p), "agree": sum(x == y for x, y in p) / len(p), "kappa": kappa(p)} for t, p in sorted(types.items())},
        "by_family": {f: {"videos": len(d["floor_diff"]), "mean_abs_diff_floor": sum(d["floor_diff"]) / len(d["floor_diff"]),
                          "mean_abs_diff_score": (sum(d["score_diff"]) / len(d["score_diff"])) if d["score_diff"] else None}
                      for f, d in sorted(fam.items())},
    }


def _fmt(x, nd=2):
    return "n/a" if x is None else f"{x:.{nd}f}"


def pooled_md(r: dict) -> str:
    L = [f"# Pooled results ({r['videos']} videos; 95% cluster bootstrap over videos; no unit dropped)", "",
         "| family | videos | units | score (holds / valid) | floor | ceiling | unclear rate |", "|---|---|---|---|---|---|---|"]
    for f, d in r["families"].items():
        c = lambda k: f"{_fmt(d[k]['point'])} [{_fmt(d[k]['ci95'][0])}, {_fmt(d[k]['ci95'][1])}]"
        L.append(f"| {f} | {d['videos']} | {d['units']} | {c('score')} | {c('floor')} | {c('ceiling')} | {c('unclear')} |")
    return "\n".join(L)


def compare_md(r: dict) -> str:
    ja, jb = r["judge_a"], r["judge_b"]
    a = r["agreement"]
    c = lambda k: f"{_fmt(a[k]['point'], 3)} [{_fmt(a[k]['ci95'][0], 3)}, {_fmt(a[k]['ci95'][1], 3)}]"
    L = [f"# Cross-judge agreement: {ja['model']} ({ja['agent']}) vs {jb['model']} ({jb['agent']})", "",
         f"- videos {r['videos']}, propositions {r['propositions']}, decisive pairs (both holds/not_holds) {r['decisive_pairs']}",
         f"- exact 3-class agreement {c('agree')}; Cohen's kappa {c('kappa')}; agreement when both decisive {c('agree_decisive')}",
         f"- holds<->not_holds flips: {r['holds_not_holds_flips']}; unclear only on judge A: {r['unclear_only_a']}; only on judge B: {r['unclear_only_b']}",
         f"- card versions used (a vs b): " + ", ".join(f"{k} {v.get('a')}/{v.get('b')}" for k, v in sorted(r["card_versions"].items())), "",
         "| type | n | agreement | kappa |", "|---|---|---|---|"]
    for t, d in r["by_type"].items():
        L.append(f"| {t} | {d['n']} | {_fmt(d['agree'], 3)} | {_fmt(d['kappa'], 3)} |")
    L += ["", "| family | videos | mean abs diff of score_floor | mean abs diff of score |", "|---|---|---|---|"]
    for f, d in r["by_family"].items():
        L.append(f"| {f} | {d['videos']} | {_fmt(d['mean_abs_diff_floor'], 3)} | {_fmt(d['mean_abs_diff_score'], 3)} |")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    p1 = sp.add_parser("pooled")
    p1.add_argument("--dir", action="append", required=True)
    p1.add_argument("--out")
    p2 = sp.add_parser("compare")
    p2.add_argument("--a", required=True)
    p2.add_argument("--b", required=True)
    p2.add_argument("--out")
    p2.add_argument("--json")
    a = ap.parse_args(argv)
    if a.cmd == "pooled":
        r = pooled([Path(d) for d in a.dir])
        text = pooled_md(r)
    else:
        r = compare(Path(a.a), Path(a.b))
        text = compare_md(r)
        if a.json:
            Path(a.json).write_text(json.dumps(r, indent=1), encoding="utf-8")
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
