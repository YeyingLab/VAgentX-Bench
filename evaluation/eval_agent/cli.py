# UVAH-CANARY-EVAL-0633456B230C8AEB
"""Evaluate one finished video (stage 7) with one or both judges.

    python -m eval_agent.cli --video <final.mp4> --story st1 --kind str --run-id demo.N3.str.st1.r01
                             [--expected-shots 10] [--judges minimax,claude] [--role dev|report] [--frames-per-shot 6]
                             [--claude-model sonnet]

Main judge (default): the Claude Code evaluation agent (`claude -p`, restricted sandbox), optionally with the video tool `video_look`
(--video-tool; MiniMax-M3 video understanding, key in MINIMAX_API_KEY, observations only).
Optional independent cross-check (off by default): `--judges claude,minimax` adds the MiniMax frame judge (key MINIMAX_API_KEY).
Propositions come from eval_ws/eval_only at run time. Everything this tool writes goes under $VAX_WORKSPACE/eval_ws:
  sandboxes/<run-id>/        frames, strips, manifest, propositions (what a judge may see)
  results/<run-id>/<judge>/  eval_output.json (+ raw responses / trajectory)
Every evaluation output records the exact model name, endpoint and token usage of the judge.
"""
from __future__ import annotations
from . import paths

import argparse
import json
import sys
from pathlib import Path

from . import mm_judge, props as props_mod, run_agent
from .prepare_sandbox import build_from_video

EVAL_WS = paths.EVAL_WS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--story", required=True, choices=list(props_mod.STORY_MAP))
    ap.add_argument("--kind", required=True, choices=["str", "nat"])
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--expected-shots", type=int, default=None)
    ap.add_argument("--judges", default="claude", help="claude (main, default) and/or minimax (optional cross-check)")
    ap.add_argument("--video-tool", action="store_true", help="give the Claude agent the video_look tool (needs MINIMAX_API_KEY)")
    ap.add_argument("--max-calls-per-prop", type=int, default=3)
    ap.add_argument("--max-clip-s", type=float, default=8.0)
    ap.add_argument("--claude-model", default="sonnet")
    ap.add_argument("--label", default="", help="suffix of the result folder name (e.g. -tool) so variants of one run do not overwrite each other")
    ap.add_argument("--mm-types", default="", help="comma list of proposition types for the MiniMax frame judge (default: all), e.g. state")
    ap.add_argument("--clips-dir", default="", help="folder with shotNN_v*.mp4: true cut points = cumulative clip durations, shot numbers from the file names")
    ap.add_argument("--clips-map", default="", help="json {shot number: clip file} (the clip that is in the final film); cuts = cumulative durations in shot order")
    ap.add_argument("--tag", default="", help="subfolder tag (e.g. v13): results/<tag>/<run-id>, sandboxes/<tag>/<run-id>")
    ap.add_argument("--role", default="dev", choices=["dev", "report"])
    ap.add_argument("--frames-per-shot", type=int, default=6)
    ap.add_argument("--props-file", default=props_mod.DEFAULT_FILE)
    a = ap.parse_args(argv)
    plist, pmeta = props_mod.load(a.story, a.kind, a.props_file)
    unit_notes = pmeta.pop("unit_notes", {})
    extra = {"top": {"unit_notes": unit_notes}} if unit_notes else None
    sb = EVAL_WS / "sandboxes" / a.tag / a.run_id
    res_root = EVAL_WS / "results" / a.tag / a.run_id
    bounds = ids = None
    if a.clips_map:
        from .prepare_sandbox import probe_duration
        cm = {int(k): Path(v) for k, v in json.loads(Path(a.clips_map).read_text(encoding="utf-8")).items()}
        ids = sorted(cm)
        t0, bounds = 0.0, []
        for i in ids:
            d = probe_duration(cm[i])
            bounds.append((t0, t0 + d))
            t0 += d
        vd = probe_duration(Path(a.video))
        if not ids or abs(t0 - vd) > 0.5:
            raise SystemExit(f"selected clip durations ({t0:.2f}s) do not add up to the video ({vd}s); not using them")
    elif a.clips_dir:
        import re
        from .prepare_sandbox import probe_duration
        files = {}
        for f in Path(a.clips_dir).glob("shot*_v*.mp4"):
            m = re.match(r"shot(\d+)_v(\d+)\.mp4$", f.name)
            if m and (int(m[1]) not in files or int(m[2]) > files[int(m[1])][0]):
                files[int(m[1])] = (int(m[2]), f)
        ids = sorted(files)
        t0, bounds = 0.0, []
        for i in ids:
            d = probe_duration(files[i][1])
            bounds.append((t0, t0 + d))
            t0 += d
        vd = probe_duration(Path(a.video))
        if not ids or abs(t0 - vd) > 0.5:
            raise SystemExit(f"clip durations ({t0:.2f}s) do not add up to the video ({vd}s); not using them")
    build_from_video(sb, Path(a.video), a.run_id, plist, a.kind, a.expected_shots, a.frames_per_shot, bounds, ids)
    meta = {"run_id": a.run_id, "condition": ".".join(a.run_id.split(".")[1:3]) if a.run_id.count(".") >= 4 else None,
            "story": a.story, "brief_kind": a.kind}
    summary = {}
    for j in [x.strip() for x in a.judges.split(",") if x.strip()]:
        out = res_root / (j + a.label)
        out.mkdir(parents=True, exist_ok=True)
        if j == "minimax":
            types = {t for t in a.mm_types.split(",") if t} or None
            info = mm_judge.run_judge(sb, out, workers=3, only_types=types)
            sub = [p for p in plist if (not types or p["type"] in types)]
            res = run_agent.assemble(sb, info, mm_judge.MODEL, role=a.role, trace_ref=str(out / "raw_responses.json"), props=sub,
                                     result_path=out / "judge_result.json", judge_agent="minimax-chat", props_meta=pmeta,
                                     endpoint=info["endpoint"], run_meta=meta, extra=extra)
        elif j == "claude":
            mcp, tlog = None, None
            if a.video_tool:
                import os
                if not os.environ.get("MINIMAX_API_KEY"):
                    raise SystemExit("MINIMAX_API_KEY is not set (needed for --video-tool)")
                tlog = out / "video_look_log.jsonl"
                mcp = run_agent.video_tool_config(Path(a.video), sb / "frames" / "manifest.json", [p["id"] for p in plist], tlog,
                                                  max_per_prop=a.max_calls_per_prop, max_clip_s=a.max_clip_s)
            info = run_agent.run_agent(sb, model=a.claude_model, traj_path=out / "trajectory.jsonl", mcp_json=mcp)
            res = run_agent.assemble(sb, info, a.claude_model, role=a.role, trace_ref=str(out / "trajectory.jsonl"),
                                     props_meta=pmeta, run_meta=meta, video_tool_log=tlog, extra=extra)
            jr = sb / "output" / "judge_result.json"
            if jr.exists():
                (out / "judge_result.json").write_text(jr.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            raise SystemExit(f"unknown judge {j}")
        (out / "eval_output.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
        summary[j] = {"model": res["judge"]["model"], "usage": res["judge"]["usage"], "violations": [v["code"] for v in res["violations"]],
                      "families": {f: {k: d[k] for k in ("score", "score_floor", "score_ceiling", "unclear_rate", "counts")} for f, d in res["families"].items()}}
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
