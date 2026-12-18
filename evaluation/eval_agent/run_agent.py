# UVAH-CANARY-EVAL-0633456B230C8AEB
"""Run the evaluation agent (Claude Code, restricted mode) on one prepared sandbox and assemble the evaluation output.

The agent can only: Read / Glob / Grep inside the sandbox, and Write under output/. No Bash, no web. Optionally ONE MCP tool,
video_look (eval_agent/video_look_server.py), which returns observations about the single video of this item.
Its full trajectory is saved (stream-json) for audit.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import core, paths

ROOT = Path(__file__).resolve().parents[1]
CLAUDE = os.environ.get("UVAH_CLAUDE_BIN", "claude")

TASK_PROMPT = (
    "You are the evaluation agent. Read skills/uvah-eval-agent/SKILL.md first and follow it exactly. "
    "Judge every proposition in propositions.json for the video in this sandbox, using the card skills under skills/. "
    "Write the single file output/judge_result.json. Use only files inside this working directory."
)

# Belt and braces: deny rules for everything the evaluation agent must never touch (see paths.py). DENY_PATHS holds optional extra entries.
DENY_PATHS: list = []


def _rule_forms(p: str) -> list:
    fwd = p.replace("\\", "/").rstrip("/")
    if len(fwd) > 1 and fwd[1] == ":":
        return [fwd, f"//{fwd[0].lower()}{fwd[2:]}"]
    return ["/" + fwd]


def settings_json(sandbox: Path) -> dict:
    if sandbox is None:
        raise paths.ConfigError("a sandbox path is required to build the judge settings")
    deny = []
    for p in paths.deny_list(sandbox) + list(DENY_PATHS):
        for form in _rule_forms(p):
            for tool in ("Read", "Glob", "Grep", "Edit", "Write"):
                deny.append(f"{tool}({form}/**)")
                deny.append(f"{tool}({form})")
    allow = ["Read", "Glob", "Grep", "Write(output/**)", "Edit(output/**)"]
    ab = _rule_forms(str(Path(sandbox).resolve()))[-1]
    allow += [f"Write({ab}/output/**)", f"Edit({ab}/output/**)"]
    return {"permissions": {"deny": deny, "allow": allow}, "includeCoAuthoredBy": False}


VIDEO_TOOL_NAME = "mcp__videolook__video_look"
VIDEO_TASK_ADDENDUM = (" The tool video_look is available; read the section 'Video tool' of skills/uvah-eval-agent/SKILL.md before using it. "
                       "It returns observations, never verdicts.")


def video_tool_config(video: Path, manifest: Path, prop_ids: list[str], log: Path, max_per_prop: int = 3, max_clip_s: float = 8.0,
                      max_out_chars: int = 1800, fps: float = 2.0, extra_env: dict | None = None, max_total: int | None = None) -> str:
    """MCP config (JSON string for --mcp-config). The key is NOT written here: it is expanded from the environment of the claude process
    (MINIMAX_API_KEY) into the MCP server process only."""
    env = {"UVAH_VL_VIDEO": str(video), "UVAH_VL_MANIFEST": str(manifest), "UVAH_VL_PROP_IDS": "|".join(prop_ids), "UVAH_VL_LOG": str(log),
           "UVAH_VL_MAX_PER_PROP": str(max_per_prop), "UVAH_VL_MAX_TOTAL": str(max_total if max_total is not None else min(max_per_prop * max(1, len(prop_ids)), 12)),
           "UVAH_VL_MAX_CLIP_S": str(max_clip_s), "UVAH_VL_MAX_OUT_CHARS": str(max_out_chars), "UVAH_VL_FPS": str(fps),
           "MINIMAX_API_KEY": "${MINIMAX_API_KEY}", **(extra_env or {})}
    return json.dumps({"mcpServers": {"videolook": {"command": sys.executable, "args": [str(ROOT / "eval_agent" / "video_look_server.py")], "env": env}}})


def build_cmd(task: str, model: str, settings_path: Path, mcp_json: str | None = None) -> list[str]:
    extra = ["--mcp-config", mcp_json] if mcp_json else []
    allowed = ["Read", "Glob", "Grep", "Write(output/**)", "Edit(output/**)"] + ([VIDEO_TOOL_NAME] if mcp_json else [])
    return [
        CLAUDE, "-p", task,
        "--restricted",
        "--tools", "Read,Glob,Grep,Write",
        "--allowedTools", *allowed,
        *extra,
        "--permission-mode", "dontAsk",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--settings", str(settings_path),
        "--model", model,
        "--output-format", "stream-json", "--verbose",
    ]


def parse_stream(raw: str) -> dict:
    """Pull cost / tokens / tool calls out of the stream-json trajectory."""
    info = {"usd": None, "tokens": None, "sec": None, "tool_calls": [], "denied": [], "result": None, "model": None, "is_error": None}
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            info["model"] = ev.get("model")
        elif t == "assistant":
            for c in ev.get("message", {}).get("content", []):
                if c.get("type") == "tool_use":
                    info["tool_calls"].append({"name": c.get("name"), "input": c.get("input")})
        elif t == "user":
            for c in ev.get("message", {}).get("content", []) if isinstance(ev.get("message", {}).get("content"), list) else []:
                if c.get("type") == "tool_result" and c.get("is_error"):
                    info["denied"].append(str(c.get("content"))[:300])
        elif t == "result":
            info["usd"] = ev.get("total_cost_usd")
            u = ev.get("usage") or {}
            info["tokens"] = int(sum(u.get(k, 0) or 0 for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")))
            info["input_tokens"] = int((u.get("input_tokens", 0) or 0) + (u.get("cache_read_input_tokens", 0) or 0) + (u.get("cache_creation_input_tokens", 0) or 0))
            info["output_tokens"] = int(u.get("output_tokens", 0) or 0)
            info["sec"] = (ev.get("duration_ms") or 0) / 1000.0
            info["result"] = ev.get("result")
            info["is_error"] = ev.get("is_error")
    return info


def run_agent(sandbox: Path, model: str = "sonnet", timeout: int = 1500, task: str = TASK_PROMPT,
              traj_path: Path | None = None, mcp_json: str | None = None) -> dict:
    sandbox = Path(sandbox).resolve()
    sp = sandbox.parent / f"_settings_{sandbox.name}.json"
    sp.write_text(json.dumps(settings_json(sandbox)), encoding="utf-8")
    env = dict(os.environ)
    for k in list(env):
        if (k.endswith("_KEY") or k.endswith("_TOKEN")) and not (mcp_json and k == "MINIMAX_API_KEY"):
            env.pop(k)
    if mcp_json:
        task = task + VIDEO_TASK_ADDENDUM
    t0 = time.time()
    try:
        p = subprocess.run(build_cmd(task, model, sp, mcp_json), cwd=sandbox, capture_output=True, text=True, timeout=timeout, env=env,
                           encoding="utf-8", errors="replace")
        raw, err, rc = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        raw, err, rc = (e.stdout or ""), "timeout", -9
        raw = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
    wall = time.time() - t0
    if traj_path:
        Path(traj_path).write_text(raw, encoding="utf-8")
    info = parse_stream(raw)
    info.update({"rc": rc, "stderr": err[-500:], "wall_s": wall})
    return info


def _read_tool_log(path: Path | None) -> list[dict]:
    if not path or not Path(path).exists():
        return []
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def _frames_read(info: dict, manifest: dict) -> set[str] | None:
    """Frame ids the agent itself opened: its own frame file, or the strip of a shot (which shows the ids)."""
    calls = info.get("tool_calls")
    if calls is None:
        return None
    read: set[str] = set()
    strips = {s["path"]: s["frame_ids"] for s in manifest.get("strips", [])}
    for c in calls:
        if c.get("name") != "Read":
            continue
        fp = str((c.get("input") or {}).get("file_path", "")).replace("\\", "/")
        name = fp.rsplit("/", 1)[-1]
        if "/frames/" in fp and name.endswith(".jpg"):
            read.add(name[:-4])
        for sp_, ids in strips.items():
            if fp.endswith(sp_):
                read.update(ids)
    return read


def _tool_summary(rows: list[dict]) -> dict:
    ok = [r for r in rows if r.get("status") == "ok"]
    return {"calls_ok": len(ok), "calls_refused": sum(r.get("status") == "refused" for r in rows), "calls_error": sum(r.get("status") == "error" for r in rows),
            "prompt_tokens": sum((r.get("usage") or {}).get("prompt_tokens") or 0 for r in ok),
            "completion_tokens": sum((r.get("usage") or {}).get("completion_tokens") or 0 for r in ok),
            "latency_s": round(sum(r.get("latency_s") or 0 for r in ok), 1), "model": "MiniMax-M3", "endpoint": "https://api.minimaxi.com/v1"}


def assemble(sandbox: Path, info: dict, model_label: str, role: str = "dev", trace_ref: str | None = None,
             result_path: Path | None = None, judge_agent: str = "claude-code-restricted", props: list | None = None, props_meta: dict | None = None, endpoint: str | None = None,
             run_meta: dict | None = None, video_tool_log: Path | None = None, extra: dict | None = None) -> dict:
    """Validate the agent's file and build the evaluation output (uvah.eval_output/0.1)."""
    sandbox = Path(sandbox)
    props = props if props is not None else json.loads((sandbox / "propositions.json").read_text(encoding="utf-8"))
    ctx = json.loads((sandbox / "context.json").read_text(encoding="utf-8"))
    manifest = core.load_manifest(sandbox)
    violations: list[dict] = []
    findings: list[dict] = []
    log_rows = _read_tool_log(video_tool_log)
    video_ctx = {"log": {r["call_id"]: r for r in log_rows if r.get("call_id")}, "read_frames": _frames_read(info, manifest)} if video_tool_log else None
    rp = Path(result_path) if result_path else sandbox / "output" / "judge_result.json"
    if not rp.exists():
        violations.append({"code": "NO_RESULT_FILE", "detail": "agent did not write output/judge_result.json"})
    else:
        try:
            result = json.loads(rp.read_text(encoding="utf-8"))
            result, repairs = core.normalise_judge_result(result)
            violations += repairs
            errs = core.schema_errors(result, "judge_result.schema.json")
        except json.JSONDecodeError as e:
            result, errs = None, [f"invalid JSON: {e}"]
        if errs:
            violations.append({"code": "SCHEMA_INVALID", "detail": "; ".join(errs[:6])})
        if result is not None and not errs:
            v, findings = core.validate_judge_result(result, props, manifest, video_ctx)
            violations += v
    degenerate = bool(ctx.get("degenerate"))
    if degenerate:
        violations.append({"code": "DEGENERATE_VIDEO", "detail": "unplayable, all black, frozen or no shots: units score as not passing"})
    fams = core.aggregate(findings, props, degenerate)
    cards_used = sorted({core.TYPE_TO_CARD[p["type"]] for p in props})
    card_info = []
    for c in cards_used:
        cf = ROOT / "cards" / f"{c}.yaml"
        import yaml
        d = yaml.safe_load(cf.read_text(encoding="utf-8")) if cf.exists() else {}
        card_info.append({"id": c, "version": d.get("version", "0.0.0"), "rubric_sha256": (d.get("rubric") or {}).get("sha256")})
    pack = hashlib.sha256(b"".join((ROOT / "skills" / n / "SKILL.md").read_bytes()
                                   for n in sorted(os.listdir(ROOT / "skills")))).hexdigest()
    out = {
        "schema": "uvah.eval_output/0.1",
        "video_id": ctx["video_id"],
        "run": run_meta or {"run_id": None, "condition": None, "story": None, "brief_kind": ctx.get("brief_kind")},
        "inputs": {
            "frame_manifest_sha256": core.sha256_file(sandbox / "frames" / "manifest.json"),
            "propositions_sha256": core.sha256_file(sandbox / "propositions.json"),
            "n_shots": ctx.get("n_shots_detected"),
            **({"propositions_version": props_meta.get("propositions_version"), "propositions_file_sha256": props_meta.get("propositions_file_sha256")} if props_meta else {}),
            "shot_boundary_method": manifest.get("boundary_method"),
            "cards": card_info, "skill_pack_sha256": pack,
        },
        "judge": {"agent": judge_agent, "model": info.get("model") or model_label, "model_requested": model_label, "mode": "frames",
                  "version": "uvah-eval-agent/0.1.0", "role": role,
                  "endpoint": endpoint or "claude -p (Claude Code CLI, --restricted sandbox)",
                  "usage": {"input_tokens": info.get("input_tokens"), "output_tokens": info.get("output_tokens"), "calls": info.get("n_calls", 1)}},
        "video_checks": {"playable": ctx["video_checks"]["playable"], "duration_s": ctx["video_checks"].get("duration_s"),
                         "all_black": ctx["video_checks"]["all_black"], "frozen": ctx["video_checks"]["frozen"],
                         "degenerate": degenerate},
        "families": fams,
        "findings": core.to_output_findings(findings),
        "violations": violations,
        "cost": {"usd": info.get("usd"), "tokens": info.get("tokens"), "sec": info.get("sec") or info.get("wall_s"),
                 "note": "usd is the CLI's notional cost under a subscription, not a bill"},
        "trace_ref": trace_ref,
        **({"tools": {"video_look": _tool_summary(log_rows)}} if video_tool_log else {}),
    }
    if extra:
        out["inputs"].update(extra.get("inputs", {}))
        out.update(extra.get("top", {}))
    errs = core.schema_errors(out, "eval_output.schema.json")
    if errs:
        out["violations"].append({"code": "OUTPUT_SCHEMA_INVALID", "detail": "; ".join(errs[:6])})
    return out
