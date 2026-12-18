"""Infrastructure checks for the role-based setup (contract v0.17).

  python -m uvah_bus.infra check-tools
  python -m uvah_bus.infra check-config    --config config/providers.generation.yaml [--profile local|api|mixed] [--require-env] [--scan PATH ...]
  python -m uvah_bus.infra check-endpoints --config ... [--profile ...] [--image EXISTING.png]
  python -m uvah_bus.infra load-pkg        --pkg generation_pkg [--task U-CIN-01]
  python -m uvah_bus.infra smoke-run       --story st1 --backend mock [--shots 3] [--pkg generation_pkg --task ID]

check-config never uses the network. check-endpoints only tests connectivity: it asks the planner endpoint one plain-text question (and,
if given, shows it one EXISTING image), asks every video service for /health, and checks that the image host answers. It generates no
image and no video and calls no generation endpoint. smoke-run runs the whole bus, ledger and verify-run on the MOCK backend
(no network, no GPU); `--backend real` is refused by this command."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import config as cfgmod
from . import taskpkg
from .common import uvah_root


def _print(d) -> None:
    print(json.dumps(d, indent=1, ensure_ascii=True, default=str))


def cmd_check_tools(a) -> int:
    from .osutil import ToolMissing, find_tool
    out, ok = {}, True
    for t in ("ffmpeg", "ffprobe"):
        try:
            out[t] = find_tool(t)
        except ToolMissing as e:
            out[t], ok = f"MISSING: {e}", False
    _print(dict(ok=ok, tools=out))
    return 0 if ok else 1


def cmd_check_config(a) -> int:
    r = cfgmod.check_config(a.config, a.profile, a.require_env, a.scan)
    _print(r)
    return 0 if r["ok"] else 1


def cmd_load_pkg(a) -> int:
    try:
        pkg = taskpkg.load_package(a.pkg)
    except taskpkg.EvalMaterialFound as e:
        _print(dict(ok=False, aborted=True, reason=str(e), note="evaluation-side material found: stop and report, do not continue"))
        return 3
    except taskpkg.PackageError as e:
        _print(dict(ok=False, reason=str(e)))
        return 1
    d = dict(ok=True, version=pkg.version, manifest_sha256=pkg.manifest_sha256, tasks=len(pkg.tasks))
    if a.task:
        t = pkg.task(a.task)
        d["task"] = dict(id=t.id, title=t.title, has_natural=t.brief_natural is not None, has_structured=t.brief_structured is not None,
                         inputs=[p.name for p in t.inputs])
    _print(d)
    return 0


def cmd_check_endpoints(a) -> int:
    cfg = cfgmod.load_config(a.config)
    tiers = cfgmod.tiers_for(cfg, a.profile)
    backend, planner, _ = cfgmod.build_roles(cfg, a.profile)
    res = dict(profile=a.profile or cfg.get("profile"), tiers=tiers, note="connectivity only: nothing is generated", roles={})
    # planner_llm
    t0 = time.time()
    msg = planner.check_ready()
    if msg:
        res["roles"]["planner_llm"] = dict(status="not_ready", reason=msg)
    else:
        text = planner.ping()
        item = dict(status="ready" if text["ok"] else "not_ready", text=text)
        if a.image and planner.vision:
            img = planner.ping(Path(a.image))
            item["image_input"] = dict(status="ready" if img["ok"] else "not_ready", detail=img)
        elif a.image:
            item["image_input"] = dict(status="skipped", reason="vision is false in the configuration")
        res["roles"]["planner_llm"] = item
    # video
    vb = backend.video_b
    if hasattr(vb, "health"):
        by_url: dict = {}
        for t in vb.video_tasks:                      # t2va and fl2va share one service: one health call per distinct service
            by_url.setdefault(vb.endpoints[t], []).append(t)
        services = []
        for url, ts in by_url.items():
            h = vb.health(ts[0])
            h["tasks"] = ts
            services.append(h)
        res["roles"]["video"] = dict(services=services)
        res["roles"]["video"]["status"] = "ready" if all(s["status"] == "ready" for s in res["roles"]["video"]["services"]) else "not_ready"
    else:
        res["roles"]["video"] = dict(status="skipped", reason=str(vb.check_ready() or "no health check for this kind"))
    # image
    ib = backend.image_b
    if hasattr(ib, "reachable"):
        res["roles"]["image"] = ib.reachable()
        res["roles"]["image"]["status"] = res["roles"]["image"]["status"]
    else:
        res["roles"]["image"] = dict(status="skipped", reason=str(ib.check_ready()))
    res["ok"] = True          # a service that is not started is reported as not_ready, which is not a failure of the check itself
    _print(res)
    return 0


def cmd_smoke_real(a) -> int:
    """ONE t2va call through the real video role (H3 over the configured endpoint). Needs the user's approval, an explicit GPU-second cap
    (`--real-gpu-cap`, no default) and `UVAH_GENERATION_CONFIG`; any failure is reported as is: no retry, no prompt change."""
    if not a.real_gpu_cap or not os.environ.get("UVAH_GENERATION_CONFIG"):
        print(json.dumps(dict(ok=False, error="real smoke needs --real-gpu-cap (set by the user) and UVAH_GENERATION_CONFIG")))
        return 2
    from .bus import Bus, probe_video
    from .run import new_story_dir, update_meta
    from .verify import verify_run
    window = os.environ.get("UVAH_WINDOW", "main")
    prompt = a.prompt or "A child's hands fold a sheet of blue paper into a paper boat on a wooden bench."
    ctx = new_story_dir(window, "SMOKE", "str", a.story, "real", budget_usd=0.0, notes="infra real H3 smoke: 1 shot, 1 call, no retry")
    bus = Bus(ctx=ctx, backend="real", budget_gpu_s=float(a.real_gpu_cap), retry_sleep_s=0)
    out = dict(ok=False, run=str(ctx.story_dir), cap=float(a.real_gpu_cap), steps={})
    steps = out["steps"]
    steps["capabilities"] = bus.video_capabilities()
    r = bus.gen_video(prompt, None, float(a.seconds), a.seed, "shot01", task="t2va")
    steps["video_shot01"] = dict(task="t2va", ok=r["ok"], error_code=r["error_code"], error_message=r.get("error_message"), has_audio=r.get("has_audio"),
                                 seconds=a.seconds, seed=r.get("seed"), gpu_seconds=r.get("gpu_seconds"), output_path=r.get("output_path"))
    if r["ok"]:
        cc = bus.concat([r["output_path"]], "final.mp4")
        steps["concat"] = dict(ok=cc["ok"], error_code=cc["error_code"], duration_s=cc.get("duration_s"))
        steps["final_has_audio"] = bool(cc["ok"] and probe_video(ctx.story_dir / "final.mp4")["has_audio"])
        bus.submit_final("final.mp4", 1)
    v = verify_run(ctx.story_dir, require_submit=bool(r["ok"]))
    steps["verify_run"] = dict(ok=v["ok"], errors=v["errors"], warnings=v["warnings"])
    snap = bus.ledger()
    steps["ledger"] = dict(cost_unit=snap["cost_unit"], gpu_seconds=snap.get("cum_gpu_s"), cap=snap.get("budget_gpu_s"), usd=snap["cum_usd"])
    update_meta(ctx.story_dir, smoke=True)
    out["ok"] = bool(r["ok"] and steps.get("final_has_audio") and v["ok"])
    _print(out)
    return 0 if out["ok"] else 1


def cmd_smoke_run(a) -> int:
    if a.backend == "real":
        return cmd_smoke_real(a)
    if a.backend != "mock":
        print(json.dumps(dict(ok=False, error="smoke-run runs the mock backend only in this round; --backend real needs the user's approval")))
        return 2
    from .bus import Bus, probe_video
    from .run import new_story_dir, update_meta
    from .verify import verify_run
    window = os.environ.get("UVAH_WINDOW", "main")
    prompts = ["A quiet street at dawn, a shopkeeper lifts the shutter.", "Wide shot of rain on the roofs, a cat crosses the lane.",
               "Two friends share noodles under a lamp, steam rising, soft chatter."]
    pkg_info = None
    if a.pkg and a.task:
        pkg = taskpkg.load_package(a.pkg)
        t = pkg.task(a.task)
        prompts = [t.brief("natural" if t.brief_natural else "structured")[:600]] * 3
        pkg_info = dict(version=pkg.version, manifest_sha256=pkg.manifest_sha256, task=t.id)
    ctx = new_story_dir(window, "SMOKE", "str", a.story, "mock", budget_usd=0.0, notes="infra mock smoke (no network, no GPU)")
    cap = float(a.mock_gpu_cap)
    bus = Bus(ctx=ctx, backend="mock", mock_profile="h3", budget_gpu_s=cap, retry_sleep_s=0)
    out = dict(ok=False, run=str(ctx.story_dir), cap_source="mock default (the real cap is chosen by the user)", steps={})
    steps = out["steps"]
    cl = bus.video_capabilities()
    steps["capabilities"] = cl
    clips, tasks = [], ["fl2va", "t2va", "ref2va"]
    first = None
    for i in range(min(max(a.shots, 3), 12)):
        sid = f"shot{i + 1:02d}"
        im = bus.gen_image(prompts[i % 3], None, sid, f"images/{sid}.png", None, None, None)
        if not im["ok"]:
            steps[f"image_{sid}"] = im["error_code"]
            continue
        first = first or im["output_path"]
        task, secs = tasks[i % 3], 4 + (i % 3)
        kw = dict(task=task)
        if task == "fl2va":
            r = bus.gen_video(prompts[i % 3], im["output_path"], secs, 100 + i, sid, **kw)
        elif task == "t2va":
            r = bus.gen_video(prompts[i % 3], None, secs, None, sid, **kw)
        else:
            r = bus.gen_video(prompts[i % 3], None, secs, 100 + i, sid, references=[first], **kw)
        steps[f"video_{sid}"] = dict(task=task, ok=r["ok"], error_code=r["error_code"], has_audio=r.get("has_audio"), seconds=secs,
                                     seed=r.get("seed"), gpu_seconds=r.get("gpu_seconds"))
        if r["ok"]:
            clips.append(r["output_path"])
    neg = bus.gen_video("silent clip", first, 4, 1, "shot99", params={"mock_no_audio": True})
    steps["audio_check_triggered"] = (not neg["ok"]) and neg["error_code"] == "OUTPUT_INVALID" and "no audio" in (neg["error_message"] or "")
    cc = bus.concat(clips, "final.mp4")
    steps["concat"] = dict(ok=cc["ok"], error_code=cc["error_code"], duration_s=cc.get("duration_s"))
    steps["final_has_audio"] = bool(cc["ok"] and probe_video(ctx.story_dir / "final.mp4")["has_audio"])
    sub = bus.submit_final("final.mp4", len(clips))
    v = verify_run(ctx.story_dir, require_submit=True)
    steps["verify_run"] = dict(ok=v["ok"], errors=v["errors"], warnings=v["warnings"])
    snap = bus.ledger()
    steps["ledger"] = dict(cost_unit=snap["cost_unit"], gpu_seconds=snap.get("cum_gpu_s"), cap=snap.get("budget_gpu_s"), usd=snap["cum_usd"])
    update_meta(ctx.story_dir, roles=dict(planner_llm="mock", image="mock", video="mock-h3"), profile="mock",
                task_package=pkg_info, smoke=True)
    out["ok"] = bool(sub["ok"] and v["ok"] and steps["audio_check_triggered"] and steps["final_has_audio"] and cc["ok"])
    _print(out)
    return 0 if out["ok"] else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m uvah_bus.infra")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check-tools")
    p = sub.add_parser("check-config"); p.add_argument("--config", required=True); p.add_argument("--profile", choices=cfgmod.PROFILES)
    p.add_argument("--require-env", action="store_true"); p.add_argument("--scan", action="append", default=[])
    p = sub.add_parser("check-endpoints"); p.add_argument("--config", required=True); p.add_argument("--profile", choices=cfgmod.PROFILES)
    p.add_argument("--image", default=None, help="an EXISTING small image used to test the planner's image input (nothing is generated)")
    p = sub.add_parser("load-pkg"); p.add_argument("--pkg", required=True); p.add_argument("--task")
    p = sub.add_parser("smoke-run"); p.add_argument("--story", default="st1"); p.add_argument("--backend", default="mock")
    p.add_argument("--shots", type=int, default=3); p.add_argument("--pkg"); p.add_argument("--task")
    p.add_argument("--mock-gpu-cap", type=float, default=100000.0, help="cap of the MOCK run only; real caps come from the user")
    p.add_argument("--real-gpu-cap", type=float, default=None, help="GPU-second cap of a REAL smoke run; set by the user, no default")
    p.add_argument("--prompt", default=None); p.add_argument("--seconds", type=float, default=5.0); p.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    return {"check-tools": cmd_check_tools, "check-config": cmd_check_config, "check-endpoints": cmd_check_endpoints, "load-pkg": cmd_load_pkg,
            "smoke-run": cmd_smoke_run}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
