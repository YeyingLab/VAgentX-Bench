"""Condition C0 (control): brief -> Claude writes a shot list (one LLM call) -> generate each shot -> assemble.
No checking, no viewing, no redo. A failed shot is recorded and skipped."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from uvah_brief import load_brief
from uvah_bus import Bus
from uvah_bus.common import sha256_str
from uvah_bus.run import new_story_dir, update_meta
from uvah_bus.verify import verify_run

SHOT_LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "shots": {
            "type": "array", "minItems": 1, "maxItems": 20,
            "items": {"type": "object",
                      "properties": {"n": {"type": "integer"}, "image_prompt": {"type": "string", "minLength": 20},
                                     "video_prompt": {"type": "string", "minLength": 20}},
                      "required": ["n", "image_prompt", "video_prompt"]},
        }
    },
    "required": ["shots"],
}

SYSTEM = "You are a film planner. You turn a story brief into a shot list for an image-to-video generator."


def build_prompt(brief) -> str:
    seconds = brief.shot_seconds or 6
    head = ("Write a shot list for a short film of about one minute. For every shot give two prompts:\n"
            "- image_prompt: describes the FIRST FRAME as a still image (who is in it with their full appearance, the place, lighting, "
            "camera framing). It must be fully self-contained because each prompt is used on its own with no memory of other shots.\n"
            f"- video_prompt: describes what moves during the {seconds}-second clip that starts from that first frame "
            "(at most two visible actions, camera movement if any). It must also be self-contained.\n"
            "Do not put text, captions or logos in any shot. Keep people and places looking the same from shot to shot by repeating their "
            "appearance in every prompt.\n")
    if brief.kind == "str":
        head += f"Use exactly the {brief.n_shots} shots of the shot plan, numbered 1 to {brief.n_shots}.\n"
    else:
        head += "Choose the number of shots yourself (about 10).\n"
    return head + "\n=== BRIEF ===\n" + brief.raw_text + "\n=== END BRIEF ===\nReturn the shot list as JSON with the key \"shots\"."


def fake_llm(brief) -> dict:
    """Deterministic stand-in for tests (no model call)."""
    n = brief.n_shots or 10
    shots = [dict(n=i + 1, image_prompt=f"[fake] {brief.title}, shot {i + 1}: still frame of the scene in warm light",
                  video_prompt=f"[fake] {brief.title}, shot {i + 1}: gentle motion for a few seconds")
             for i in range(n)]
    return dict(ok=True, json=dict(shots=shots), text="", usage=dict(input=0, output=0, cache_read=0, cache_write=0),
                usage_available=False, latency_s=0.0, error_code=None, error_message=None, model="fake")


def run_c0(story: str, kind: str = "str", backend: str = "mock", window: str = "main", use_fake_llm: bool = False,
           runs_root=None, budget_usd: float = 8.0, mock_charges: bool = False, retry_sleep_s: float = 5.0, max_shots: int = 0) -> dict:
    brief = load_brief(story, kind)
    ctx = new_story_dir(window, "C0", kind, story, backend, budget_usd, brief.sha256, fidelity=None,
                        notes="control: single planning call, no checking, no redo", runs_root=runs_root)
    os.environ["UVAH_RUN_DIR"] = str(ctx.story_dir)
    bus = Bus(ctx=ctx, backend=backend, budget_usd=budget_usd, mock_charges=mock_charges, retry_sleep_s=retry_sleep_s, use_task_ledger=backend == "real")
    # 1. plan
    if use_fake_llm:
        res = fake_llm(brief)
    else:
        from uvah_shim import llm
        res = llm(build_prompt(brief), json_schema=SHOT_LIST_SCHEMA, system=SYSTEM, max_tokens=8000, tag="c0:planner").to_dict()
    text = json.dumps(res.get("json"), indent=1) if res.get("json") else ""
    shots = (res.get("json") or {}).get("shots", []) if res.get("ok") else []
    shots = sorted(shots, key=lambda s: s["n"])
    if max_shots:
        shots = shots[:max_shots]          # smoke tests only (stage 5.1)
    bus.record_llm(res, "plan", "c0:planner", dict(kind="plan", n_shots=len(shots) or None, text_sha256=sha256_str(text), text_chars=len(text)),
                   stage="planning")
    if not shots:
        update_meta(ctx.story_dir, notes="planning failed: " + str(res.get("error_code")))
        return dict(ok=False, story_dir=str(ctx.story_dir), error=res.get("error_code"))
    (ctx.story_dir / "plans" / "shot_list.json").write_text(text, encoding="utf-8")
    seconds = brief.shot_seconds or bus.clip_seconds_default
    # 2. generate (no checking, no redo)
    clips = []
    for s in shots:
        sid = f"shot{s['n']:02d}"
        im = bus.gen_image(s["image_prompt"], shot_id=sid, actor="c0:generator", stage="generation")
        if not im["ok"]:
            continue
        v = bus.gen_video(s["video_prompt"], im["output_path"], seconds=seconds, shot_id=sid, actor="c0:generator", stage="generation")
        if v["ok"]:
            clips.append(v["output_path"])
    # 3. assemble and submit
    out = dict(ok=False, story_dir=str(ctx.story_dir), n_clips=len(clips))
    if clips:
        c = bus.concat(clips, "final.mp4", actor="c0:assembler")
        if c["ok"]:
            sub = bus.submit_final("final.mp4", n_shots=len(clips), actor="c0:assembler")
            out["ok"] = sub["ok"]
    vr = verify_run(ctx.story_dir, require_submit=True, expect_clips=len(shots) if kind == "str" else None)
    out.update(verify_ok=vr["ok"], verify_errors=vr["errors"], cost_usd=vr["stats"]["cost_usd"], trace_rows=vr["stats"]["trace_rows"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--story", default="st1")
    ap.add_argument("--kind", default="str", choices=["str", "nat"])
    ap.add_argument("--backend", default="mock", choices=["mock", "real"])
    ap.add_argument("--window", default="main")
    ap.add_argument("--fake-llm", action="store_true")
    ap.add_argument("--max-shots", type=int, default=0)
    a = ap.parse_args()
    r = run_c0(a.story, a.kind, a.backend, a.window, a.fake_llm, max_shots=a.max_shots)
    print(json.dumps(r, indent=1, ensure_ascii=True))
    sys.exit(0 if r["ok"] and r["verify_ok"] else 1)


if __name__ == "__main__":
    main()
