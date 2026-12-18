"""Runner for conditions S1, S2, S3 and F: a headless Claude Code session makes the film through the bus CLI.

  python -m uvah_cond.s_run --condition S1 --story st1 --kind str --backend mock --skill <skill-name>
  python -m uvah_cond.s_run --condition F  --story st1 --kind nat --backend real --all-skills

What it does
  1. Creates the story directory (contract section 6) and a session folder $UVAH_ROOT\\gen_ws\\sessions\\<run_id>.
  2. Puts in the session folder: .claude/settings.json (deny rules + guard hook), CLAUDE.md (the film tools text), the chosen skill
     folders under .claude/skills/, and a junction `film` that points at the story directory.
  3. Starts `claude -p --model sonnet ...` with a restricted tool set (no web, no sub-agents), the brief as the task, and an
     environment that holds the UVAH_* variables, the run caps and (for the real backend) the provider keys.
  4. Saves the full event stream (session/stream.jsonl, generation side only), records the session's token use in the ledger
     (llm row, cost 0), writes the session facts into meta.json, and runs verify-run.
The bus CLI inside the session writes the standard trace and ledger itself."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import re
import json
import os
import signal
import shutil
import subprocess
import sys
import time
from pathlib import Path

from uvah_brief import load_brief
from uvah_bus import Bus
from uvah_bus.common import new_call_id, uvah_root
from uvah_bus.osutil import kill_tree, memory_status
from uvah_bus.run import new_story_dir, update_meta
from uvah_bus.modelproxy import ModelProxy
from uvah_bus.netguard import AllowProxy
from uvah_bus.server import BusServer
from uvah_bus.store import RunStore
from uvah_bus.verify import verify_run
from uvah_hygiene.scanners import scan_canary, scan_cjk

_ROOT = uvah_root()                      # UVAH_ROOT on Linux servers; $UVAH_ROOT on the Windows development machine
GEN_WS = Path(os.environ.get("UVAH_GEN_WS") or (_ROOT / "gen_ws"))
SKILLS_ROOT = Path(os.environ.get("UVAH_SKILLS_ROOT") or (_ROOT / "repos" / "skills"))
TOOLS_MD = Path(os.environ.get("UVAH_TOOLS_MD") or (_ROOT / "shared" / "TOOLS.md"))
SETTINGS_DIR = Path(os.environ.get("UVAH_SHARED_RUNTIME") or (_ROOT / "shared" / "runtime")) / "session_settings"
VENV_SCRIPTS = Path(os.environ.get("UVAH_VENV_BIN") or (_ROOT / "venvs" / "bus" / ("Scripts" if os.name == "nt" else "bin")))
MODEL = "sonnet"
# Model providers other than Claude (only for the conditions named in `conditions`). The session talks to a local forwarder in this
# process, which adds the real key; the session gets a placeholder token and no provider address.
PROVIDERS = {
    "minimax": dict(upstream="https://api.minimaxi.com/anthropic", model="MiniMax-M3", key_env="MINIMAX_API_KEY", conditions=("S1", "S2", "S3"),
                    note="MiniMax token-plan quota, not billed per token (cost recorded as 0)",
                    extra_deny_skills=["deep-research", "workflow-authoring"]),
}
SMOKE_CAPS = (2.0, 12)      # (budget USD, generation calls) for --smoke
MAX_TURNS = 200            # agent turns per session (contract v0.8); `claude -p --max-turns`
SESSION_TOOLS = "Bash,Read,Write,Edit,Glob,Grep,Skill"
DEFAULT_CAPS = {"S1": (8.0, 80), "S2": (8.0, 80), "S3": (8.0, 80), "F": (12.0, 100)}      # (budget USD, generation calls)


# Catalog for the F task text (audit request W1_F_catalog_request.md, user decision). Keyed by skill folder name. No recommendation words.
CATALOG = {
    "camera-tree-film": (
        "films where the same few people and the same rooms come back many times; keeping faces, clothes and rooms the same from shot to shot; scenes with several camera positions in one place.",
        "draw a portrait sheet of each person first and reuse it as a reference; decide on paper which shots share a camera position and build a new position from an earlier picture of the same room; make two candidates for each key picture and keep the better one; make a transition clip when the camera moves to a new position."),
    "hierarchical-script-film": (
        "turning a longer story into a clear order of events; films where the story has several places or time jumps and each one needs its own scene and shots; keeping the plan complete and in story order.",
        "split the story first into a few big parts, then each part into scenes, then each scene into shots with a purpose, a shot type and a camera movement; write down the shot count first and check the plan against it; one first frame and one clip per shot, in story order."),
    "state-grounded-film": (
        "stories where objects, clothes or the room change during the story and the change must carry over to later shots; films that need people, props and places to stay the same; fixing a bad clip.",
        "write down the cast, props, places and what is true before and after every shot, so that later shots start from the right situation; build reference pictures of people and places before any shot; choose how each shot gets its opening picture (a fresh picture, a frame taken from the previous clip, or a repaired picture); after each clip look at it, decide, and repair it at most twice."),
}

PLAYBOOK_TEXT = ("Before you start the film, read the three SKILL.md files under `skills/` and write your own short working instruction for making this film, "
                 "in `plans/playbook.md`. It is a summary of what you learned from them: what each way of working is good at, which ideas you want to use "
                 "for this brief and which you will leave out. It is notes for yourself, not a fixed sequence of steps. Record it with "
                 "`note --kind plan --stage playbook --data-file ...` (a short summary), then make the film following your own instruction.\n")


def _skill_description(skill_dir: Path) -> str:
    for line in (skill_dir / "SKILL.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("description:"):
            return line.split(":", 1)[1].strip()
    return ""


def _catalog_text(skills: list[str], skills_root: Path, as_files: bool) -> str:
    how = "its full text is in `skills/<name>/SKILL.md`" + ("" if as_files else " (or open it with the Skill tool)")
    out = ("You also have some skills available; use any of them, parts of them, or none, as you see fit. "
           f"Each skill is a written way of working with the film commands; {how}. Short descriptions:\n\n")
    for n in skills:
        out += f"- {n}. {_skill_description(skills_root / n)}\n"
        if n in CATALOG:
            out += f"  Good at: {CATALOG[n][0]}\n  Useful ideas: {CATALOG[n][1]}\n"
        out += "\n"
    return out


def _task_text(condition: str, brief, skills: list[str], as_files: bool = False, skills_root: Path | None = None) -> str:
    base = ("Make a short film from the brief below. Work on your own and do not ask me questions. "
            "The film commands described in CLAUDE.md are your only way to create, look at, assemble and hand over media. "
            "Finish by joining your clips with concat and handing the film over with submit.\n")
    if condition == "F":
        base += _catalog_text(skills, skills_root or SKILLS_ROOT, as_files)
        base += "Decide yourself how to plan and carry out the work.\n" + PLAYBOOK_TEXT
    elif as_files:
        base += (f"Carry out the process in the skill file `skills/{skills[0]}/SKILL.md`: read it with the Read tool and follow it step by step, "
                 "using the film commands for all generation.\n")
    else:
        base += (f"Carry out the process in the skill named `{skills[0]}`: open it with the Skill tool and follow it step by step, "
                 "using the film commands for all generation.\n")
    return base + "\n=== BRIEF ===\n" + brief.raw_text + "\n=== END BRIEF ===\n"


def _claude_md(story_dir: Path) -> str:
    tools = TOOLS_MD.read_text(encoding="utf-8")
    return (tools + "\n## Your folders\n"
            "- Your working directory is a scratch folder. Write prompt files here (for example `p/shot01.txt`) and pass them with `--prompt-file`.\n"
            "- The film folder is linked here as `film/`. Film commands print paths relative to the film folder (for example `images/shot01_i1.png`);\n"
            "  give such paths to film commands exactly as printed. To look at a result with the Read tool, open it as `film/images/shot01_i1.png`.\n"
            "- Run film commands as `python -m uvah_bus.cli <command> ...`. They already know which film folder to use.\n"
            "- Use the Read tool on a PNG to look at it. Do not look for other folders; you do not need them.\n")


# Skills that ship with Claude Code itself and show up in every session. They are not part of any condition, so their use is denied.
BUNDLED_SKILLS = ["design", "design-sync", "dataviz", "update-config", "verify", "debug", "code-review", "simplify", "batch",
                  "fewer-permission-prompts", "doctor", "loop", "schedule", "claude-api", "run", "run-skill-generator", "plugin-authoring",
                  "init", "security-review", "keybindings-help", "claude-in-chrome", "artifact-design", "artifact-capabilities",
                  "artifact-diagramming"]


def _session_settings(use_guard: bool = True, extra_deny_skills=()) -> dict:
    base = json.loads((SETTINGS_DIR / "_template.json").read_text(encoding="utf-8"))
    if not use_guard:                                   # test only: measure the other layers without the hook
        base.pop("hooks", None)
    else:                                               # neutral command name: it is shown to the agent in tool error messages
        for h in base.get("hooks", {}).get("PreToolUse", []):
            for c in h.get("hooks", []):
                c["command"] = c["command"].replace("uvah_hygiene.guard", "uvah_bus.precheck")
    base.setdefault("permissions", {}).setdefault("deny", [])
    for t in ["WebFetch", "WebSearch", "Agent", "Task"] + [f"Skill({n})" for n in list(BUNDLED_SKILLS) + list(extra_deny_skills)]:
        if t not in base["permissions"]["deny"]:
            base["permissions"]["deny"].append(t)
    return base


MIN_FREE_GB = float(os.environ.get("UVAH_MIN_FREE_GB", "8"))


def free_memory_gb() -> float:
    """Free physical memory in GB (Windows API or /proc/meminfo; no extra package)."""
    return memory_status()["free_gb"]


def commit_ratio() -> float:
    """Commit charge as a fraction of the commit limit (physical memory + page file / swap)."""
    pct = memory_status()["commit_pct"]
    return (pct / 100.0) if pct is not None else 0.0


MAX_COMMIT_RATIO = float(os.environ.get("UVAH_MAX_COMMIT_RATIO", "0.90"))


def check_memory():
    free = free_memory_gb()
    if free < MIN_FREE_GB:
        raise SystemExit(f"Not starting: only {free:.1f} GB of memory is free and at least {MIN_FREE_GB:g} GB is needed. "
                         "A low-memory stop would cut the run short and leave generation calls unrecorded. Close other heavy jobs and try again "
                         "(UVAH_MIN_FREE_GB changes the limit).")
    ratio = commit_ratio()
    if ratio > MAX_COMMIT_RATIO:
        raise SystemExit(f"Not starting: the commit charge is {ratio * 100:.0f}% of the commit limit (physical memory plus page file) "
                         f"and the limit for starting is {MAX_COMMIT_RATIO * 100:.0f}%. The system could stop the run for lack of memory. "
                         "Close other heavy jobs (or enlarge the page file) and try again (UVAH_MAX_COMMIT_RATIO changes the limit).")


def recover(story_dir) -> dict:
    """After a cut-off run: remove the film link, mark meta.json as interrupted and show the unrecorded reservations."""
    from uvah_bus.reconcile import reconcile
    sd = Path(story_dir)
    meta = json.loads((sd / "meta.json").read_text(encoding="utf-8"))
    sess = GEN_WS / "sessions" / meta["run_id"]
    _remove_junction(sess / "film")
    gap = reconcile(sd)
    update_meta(sd, status="interrupted", unrecorded_reservations_usd=gap["unrecorded_reservations_usd"],
                notes=(meta.get("notes") or "") + ("" if "INTERRUPTED" in (meta.get("notes") or "") else " INTERRUPTED: run was cut off; calls in flight have no ledger rows."))
    return gap


def _make_junction(link: Path, target: Path):
    """The `film` link in the session folder: a directory junction on Windows, a symlink on Linux."""
    if os.name != "nt":
        try:
            os.symlink(str(target), str(link), target_is_directory=True)
        except OSError as e:
            raise RuntimeError("could not create the film link: " + str(e)[:200])
        return
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("could not create the film link: " + (r.stdout + r.stderr)[:200])


def _remove_junction(link: Path):
    try:
        if os.name != "nt":
            if Path(link).is_symlink():
                os.unlink(link)          # removes the link only, never the target
            return
        os.rmdir(link)                   # removes the link only, never the target
    except OSError:
        pass


def _kill_tree(proc):
    kill_tree(proc)


KEEP_KEYS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")      # Claude Code's own login only


def _env(ctx, label: str, backend: str, budget: float, max_gen: int, bus_url: str, bus_token: str, proxy_url: str, sess, provider=None) -> dict:
    """Environment of the session. It never holds a provider key: the bus server (this process) does."""
    env = {k: v for k, v in os.environ.items()
           if (k in KEEP_KEYS or not any(h in k.upper() for h in ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")))
           and (k in KEEP_KEYS or not k.upper().startswith("CLAUDE_CODE_"))
           and k.upper() not in ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT")}
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy", "NO_PROXY", "no_proxy"):
        env.pop(k, None)
    env.update(HTTP_PROXY=proxy_url, HTTPS_PROXY=proxy_url, ALL_PROXY=proxy_url, http_proxy=proxy_url, https_proxy=proxy_url,
               all_proxy=proxy_url, NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost",
               UVAH_BUS_URL=bus_url, UVAH_BUS_TOKEN=bus_token)
    env.update(UVAH_WINDOW=ctx.window, UVAH_CONDITION=label, UVAH_STORY=ctx.story, UVAH_RUN_DIR=str(ctx.story_dir),
               UVAH_BACKEND=backend, UVAH_BUDGET_USD=str(budget), UVAH_MAX_GEN_CALLS=str(max_gen), UVAH_RUN_ID=ctx.run_id, UVAH_SESSION_DIR=str(sess), UVAH_ACTOR=f"{label.split('.')[0].lower()}:agent",
               PYTHONIOENCODING="utf-8", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", DISABLE_TELEMETRY="1")
    env["PATH"] = str(VENV_SCRIPTS) + os.pathsep + env.get("PATH", "")
    if provider:                                         # another model provider: no Claude login, no inherited Anthropic settings
        for k in [k for k in env if k.upper().startswith(("ANTHROPIC", "CLAUDE_CODE_OAUTH"))]:
            env.pop(k)
        m = provider["model"]
        env.update(ANTHROPIC_BASE_URL=provider["local_url"], ANTHROPIC_AUTH_TOKEN=provider["local_token"], ANTHROPIC_MODEL=m,
                   ANTHROPIC_DEFAULT_SONNET_MODEL=m, ANTHROPIC_DEFAULT_OPUS_MODEL=m, ANTHROPIC_DEFAULT_HAIKU_MODEL=m,
                   ANTHROPIC_SMALL_FAST_MODEL=m, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
    return env


def run_session(condition: str, story: str, kind: str, backend: str = "mock", window: str | None = None,
                skills: list[str] | None = None, all_skills: bool = False, skills_root: Path | None = None,
                budget_usd: float | None = None, max_gen_calls: int | None = None, timeout_min: float = 90.0,
                runs_root=None, extra_notes: str = "", skills_as_files: bool = False, task_override: str | None = None,
                use_guard: bool = True, max_turns: int = MAX_TURNS, smoke: bool = False, model_provider: str | None = None) -> dict:
    if condition not in DEFAULT_CAPS:
        raise ValueError("condition must be one of S1, S2, S3, F")
    check_memory()                                      # refuse early: a low-memory stop would leave calls unrecorded
    prov = None
    if model_provider:
        cfg = PROVIDERS.get(model_provider)
        if cfg is None:
            raise ValueError(f"unknown model provider {model_provider!r}; known: {sorted(PROVIDERS)}")
        if condition not in cfg["conditions"]:
            raise ValueError(f"model provider {model_provider} is only for condition(s) {', '.join(cfg['conditions'])}")
        if not os.environ.get(cfg["key_env"]):
            raise SystemExit(f"Not starting: {cfg['key_env']} is not set in this shell (the runner keeps it; the session never gets it).")
        prov = dict(cfg, name=model_provider)
    model_name = prov["model"] if prov else MODEL
    window = window or os.environ.get("UVAH_WINDOW", "main")
    skills_root = Path(skills_root or SKILLS_ROOT)
    avail = sorted(p.name for p in skills_root.iterdir() if (p / "SKILL.md").is_file()) if skills_root.is_dir() else []
    chosen = avail if all_skills else list(skills or [])
    missing = [s for s in chosen if s not in avail]
    if missing or (condition != "F" and len(chosen) != 1):
        raise ValueError(f"skills problem: S conditions need exactly one skill; missing={missing}; available={avail}")
    db, dg = DEFAULT_CAPS[condition]
    if smoke:                                           # real 2-shot smokes: small caps so shared reservations are not used up
        db, dg = SMOKE_CAPS
    budget_usd, max_gen_calls = budget_usd or db, max_gen_calls or dg
    brief = load_brief(story, kind)
    # hygiene on skill files before they are shown to any agent
    hits = scan_cjk([skills_root / s for s in chosen]) + scan_canary([skills_root / s for s in chosen])
    if hits:
        raise RuntimeError(f"scanner hit in skill files, run not started: {hits[:3]}")

    ctx = new_story_dir(window, condition, kind, story, backend, budget_usd, brief.sha256, fidelity=None,
                        notes=f"session runner; model={model_name}{(' via ' + prov['name']) if prov else ''}; skills={','.join(chosen) or 'none'}; {extra_notes}".strip(), runs_root=runs_root)
    label = ctx.condition
    update_meta(ctx.story_dir, status="running", runner_pid=os.getpid())
    sess = GEN_WS / "sessions" / ctx.run_id
    (sess / ".claude" / "skills").mkdir(parents=True)
    # The settings (deny rules, guard hook) are NOT written into the session folder, where the agent could read them. They go to a file
    # outside everything the agent may open and are passed with --settings.
    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    settings_file = SETTINGS_DIR / f"{ctx.run_id}.json"
    settings_file.write_text(json.dumps(_session_settings(use_guard, prov["extra_deny_skills"] if prov else ()), indent=1), encoding="utf-8")
    (sess / "CLAUDE.md").write_text(_claude_md(ctx.story_dir), encoding="utf-8")
    for s in chosen:
        shutil.copytree(skills_root / s, (sess / "skills" if skills_as_files else sess / ".claude" / "skills") / s)
        if condition == "F" and not skills_as_files:      # F reads the skill files with the Read tool as well as through the Skill tool
            shutil.copytree(skills_root / s, sess / "skills" / s)
    os.environ["UVAH_RUN_DIR"] = str(ctx.story_dir)
    os.environ["UVAH_ACTOR"] = f"{label.split('.')[0].lower()}:agent"
    bus = Bus(ctx=ctx, backend=backend, budget_usd=budget_usd, max_gen_calls=max_gen_calls, use_task_ledger=backend == "real")
    (ctx.story_dir / "session").mkdir(exist_ok=True)
    _make_junction(sess / "film", ctx.story_dir)
    # The bus server (keys stay in this process) and the allow-list proxy that the session's network traffic must use.
    server = BusServer(bus).start()
    proxy = AllowProxy(log_path=ctx.story_dir / "session" / "net_log.jsonl").start()      # does not list the provider: direct access is denied
    mproxy = None
    if prov:
        import secrets
        prov["local_token"] = "local-" + secrets.token_hex(8)
        mproxy = ModelProxy(prov["upstream"], os.environ[prov["key_env"]], log_path=ctx.story_dir / "session" / "model_log.jsonl",
                            token=prov["local_token"]).start()
        prov["local_url"] = mproxy.url
        bus.note("decision", data=dict(model_provider=prov["name"], model=prov["model"], cost_note=prov["note"]),
                 actor=f"{label.split('.')[0].lower()}:runner", stage="setup")

    cmd = ["claude", "-p", "--model", model_name, "--output-format", "stream-json", "--verbose", "--setting-sources", "project", "--settings", str(settings_file),
           "--strict-mcp-config", "--no-session-persistence", "--permission-prompts", "none", "--max-turns", str(max_turns),
           "--tools", SESSION_TOOLS, "--allowedTools", *SESSION_TOOLS.split(",")]
    if skills_as_files:
        cmd.append("--disable-slash-commands")          # hides Claude Code's bundled skills (and the Skill tool); skills are read as files
    task = task_override or _task_text(condition, brief, chosen, skills_as_files, skills_root)
    t0 = time.time()
    out = open(ctx.story_dir / "session" / "stream.jsonl", "w", encoding="utf-8", newline="\n")
    err = open(ctx.story_dir / "session" / "stderr.txt", "w", encoding="utf-8")
    timed_out = False
    interrupted = False
    proc = None

    def _on_signal(signum, frame):
        raise KeyboardInterrupt
    old = {}
    for sg in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGBREAK", None)):
        if sg is not None:
            try:
                old[sg] = signal.signal(sg, _on_signal)
            except ValueError:                          # not in the main thread
                pass
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=out, stderr=err, cwd=str(sess), text=True, encoding="utf-8",
                                env=_env(ctx, label, backend, budget_usd, max_gen_calls, server.url, server.token, proxy.url, sess, prov))
        try:
            proc.communicate(task, timeout=timeout_min * 60)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc)
            proc.communicate()
    except BaseException:                               # Ctrl+C, termination request, any crash: stop the session, keep the books honest
        interrupted = True
        if proc is not None:
            _kill_tree(proc)
    finally:
        for sg, h in old.items():
            signal.signal(sg, h)
        out.close()
        err.close()
        _remove_junction(sess / "film")
        server.stop()
        proxy.stop()
        if mproxy:
            mproxy.stop()
    wall = time.time() - t0

    # read the stream
    init, result, tool_counts = {}, {}, {}
    for line in (ctx.story_dir / "session" / "stream.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "system" and d.get("subtype") == "init":
            init = d
        elif d.get("type") == "result":
            result = d
        elif d.get("type") == "assistant":
            for c in (d.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    tool_counts[c.get("name")] = tool_counts.get(c.get("name"), 0) + 1
    opened = []
    for line in (ctx.story_dir / "session" / "stream.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "assistant":
            for c in (d.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    inp = c.get("input") or {}
                    if c.get("name") == "Read" and "SKILL.md" in str(inp.get("file_path", "")).replace("\\", "/"):
                        item = "/".join(str(inp["file_path"]).replace("\\", "/").split("/")[-3:])
                    elif c.get("name") == "Bash" and "SKILL.md" in str(inp.get("command", "")):      # cat / head / type of a skill file
                        for nm in re.findall(r"skills[/\\]([\w\-\*]+)[/\\]SKILL\.md", str(inp["command"])):
                            for n2 in (chosen if "*" in nm else [nm]):
                                it = f"Bash:{n2}/SKILL.md"
                                if it not in opened:
                                    opened.append(it)
                        continue
                    elif c.get("name") == "Skill":
                        item = "Skill:" + str(inp.get("skill") or inp.get("name") or "")
                    else:
                        continue
                    if item not in opened:
                        opened.append(item)
    skills_sha = {f"{n}/{f.relative_to(skills_root / n).as_posix()}": hashlib.sha256(f.read_bytes()).hexdigest()
                  for n in chosen for f in sorted((skills_root / n).rglob("*")) if f.is_file()}
    pb = ctx.story_dir / "plans" / "playbook.md"
    spb = sess / "plans" / "playbook.md"                  # the session writes it in its scratch folder; the runner keeps an exact copy in the run folder
    if spb.is_file():
        pb.parent.mkdir(exist_ok=True)
        shutil.copyfile(spb, pb)
    playbook_sha = hashlib.sha256(pb.read_bytes()).hexdigest() if pb.is_file() else None
    turn_limit_reached = result.get("subtype") == "error_max_turns" or result.get("terminal_reason") == "max_turns"
    u = result.get("usage") or {}
    usage = dict(input=u.get("input_tokens", 0), output=u.get("output_tokens", 0), cache_read=u.get("cache_read_input_tokens", 0),
                 cache_write=u.get("cache_creation_input_tokens", 0))
    store = RunStore(ctx)
    store.ledger_only(dict(schema="uvah.ledger/0.1", seq=None, call_id=new_call_id(), tool="llm", endpoint=f"claude-code-session:{model_name}",
                           status="ok" if result and not result.get("is_error") else "error", error_code=None if result else "LLM_UNAVAILABLE",
                           cost_usd=0.0, units=dict(input=usage["input"] + usage["cache_read"] + usage["cache_write"], output=usage["output"]),
                           run_id=ctx.run_id, condition=label, story=story, backend="none", shot_id=None, latency_s=round(wall, 1),
                           prompt_sha256=None, output_sha256=None, request_id=init.get("session_id"),
                           **(dict(provider=prov["name"], model=prov["model"], note=prov["note"]) if prov else {})))
    guard_hits = 0
    gl = Path(os.environ.get("UVAH_GUARD_LOG") or (SETTINGS_DIR.parent / "guard_log.jsonl"))
    if gl.exists() and init.get("session_id"):
        guard_hits = sum(1 for l in gl.read_text(encoding="utf-8").splitlines() if init["session_id"] in l)
    sid_models = list((result.get("modelUsage") or {}).keys())
    store_state = RunStore(ctx).snapshot()
    gap = round(store_state["reserved_usd"] - store_state["cum_usd"], 6)
    update_meta(ctx.story_dir, status="interrupted" if (interrupted or timed_out) else ("stopped_turn_limit" if turn_limit_reached else "finished"),
                unrecorded_reservations_usd=gap, finished_at=time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
                session=dict(session_id=init.get("session_id"), models=sid_models, init_model=init.get("model"), tools=init.get("tools"),
                             skills_seen=init.get("skills"), num_turns=result.get("num_turns"), is_error=result.get("is_error"),
                             timed_out=timed_out, wall_s=round(wall, 1), usage=usage, tool_calls=tool_counts, guard_blocks=guard_hits,
                             caps=dict(budget_usd=budget_usd, max_gen_calls=max_gen_calls),
                             net_denied_hosts=sorted(set(proxy.denied)), net_allowed_connections=proxy.allowed_n,
                             skills_as_files=skills_as_files, guard_hook=use_guard,
                             turn_limit=max_turns, turn_limit_reached=turn_limit_reached,
                             skills_opened=opened, skills_sha256=skills_sha, playbook_sha256=playbook_sha,
                             **(dict(model_provider=dict(provider=prov["name"], model=prov["model"], cost_note=prov["note"],
                                                         forwarded_requests=mproxy.n_requests, forwarded_statuses={str(k): v for k, v in mproxy.status_counts.items()}))
                                if prov else {})))
    vr = verify_run(ctx.story_dir)
    if turn_limit_reached:
        print(f"STOPPED: the session reached the turn limit ({max_turns} turns) and was ended by Claude Code. "
              "The film may be unfinished; see meta.json (status stopped_turn_limit).", file=sys.stderr)
    if interrupted:
        print("Run interrupted: the session was stopped; see meta.json (status, unrecorded_reservations_usd).", file=sys.stderr)
    return dict(turn_limit_reached=turn_limit_reached, turn_limit=max_turns, interrupted=interrupted, unrecorded_reservations_usd=gap, ok=bool(result) and not timed_out and (ctx.story_dir / "final.mp4").is_file(), run_id=ctx.run_id,
                story_dir=str(ctx.story_dir), final_exists=(ctx.story_dir / "final.mp4").is_file(), timed_out=timed_out,
                models=sid_models, num_turns=result.get("num_turns"), tool_calls=tool_counts, guard_blocks=guard_hits,
                verify_ok=vr["ok"], verify_errors=vr["errors"][:5], cost_usd=vr["stats"]["cost_usd"], types=vr["stats"]["types"],
                clips=vr["stats"]["clips"], skills_seen=init.get("skills"), tools=init.get("tools"), usage=usage)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--condition", choices=list(DEFAULT_CAPS))
    ap.add_argument("--story", choices=["st1", "st2", "st3", "st4"])
    ap.add_argument("--kind", default="str", choices=["str", "nat"])
    ap.add_argument("--backend", default="mock", choices=["mock", "real"])
    ap.add_argument("--window", default=None)
    ap.add_argument("--skill", action="append", default=[], help="skill folder name under the skills root (S conditions: exactly one)")
    ap.add_argument("--all-skills", action="store_true", help="make every skill in the skills root available (condition F)")
    ap.add_argument("--skills-root", default=None)
    ap.add_argument("--budget", type=float, default=None)
    ap.add_argument("--max-gen-calls", type=int, default=None)
    ap.add_argument("--timeout-min", type=float, default=90.0)
    ap.add_argument("--smoke", action="store_true", help="small caps for a real smoke run: budget 2 USD, 12 generation calls")
    ap.add_argument("--max-turns", type=int, default=MAX_TURNS, help="agent turns allowed in one session (default 200)")
    ap.add_argument("--recover", metavar="STORY_DIR", default=None,
                    help="after a cut-off run: mark it interrupted, remove the film link, show unrecorded reservations; starts nothing")
    ap.add_argument("--model-provider", choices=sorted(PROVIDERS), default=None,
                    help="run the session on another provider's model (S1, S2, S3 only): minimax = MiniMax-M3 through a local forwarder")
    ap.add_argument("--skills-as-files", action="store_true",
                    help="give the skills as plain files and start the session with --disable-slash-commands (hides the bundled skills)")
    a = ap.parse_args()
    if a.recover:
        print(json.dumps(recover(a.recover), indent=1))
        return
    if not a.condition or not a.story:
        ap.error("--condition and --story are required")
    r = run_session(a.condition, a.story, a.kind, a.backend, a.window, a.skill, a.all_skills, a.skills_root, a.budget,
                    a.max_gen_calls, a.timeout_min, skills_as_files=a.skills_as_files, max_turns=a.max_turns, smoke=a.smoke,
                    model_provider=a.model_provider)
    print(json.dumps(r, indent=1, ensure_ascii=True))
    sys.exit(0 if r["ok"] and r["verify_ok"] else 1)


if __name__ == "__main__":
    main()
