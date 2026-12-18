"""B0: the one-shot baseline. One image-01 first frame and ONE image-to-video call (audio on) per task, no retry, no stitching, no editing.

  python -m uvah_cond.b0_run --task U-SOC-02 --backend mock --budget-usd 1
  python -m uvah_cond.b0_run --task U-SOC-02 --backend real --budget-usd <user number> --image-cap 1

Input: the task's brief.natural.md read VERBATIM from the generation package. The video prompt is the story paragraph plus the audio
paragraph (the title line and the final task sentence "Please make a short film ... at most N seconds / N shots" are left out). The first-frame
prompt is the story paragraph only (no audio paragraph). The word "cinematic" is removed from the first-frame prompt if the story contains it,
and the removal is recorded. Nothing is rewritten to get past a safety block: a block is recorded as CONTENT_BLOCKED and the run stops.
The video length is min(15, the nominal length named in the brief) whole seconds: a single call of the backend cannot be longer, so the
film is shorter than those of the other systems (stated in the run label and in report.md).
Outputs per run: final.mp4 (the backend's clip, copied byte for byte), shot_manifest.json (1 shot), report.md (program generated),
request.json (prompt texts, first-frame file, seed), plus the standard bus files; then ARTIFACTS_INDEX.json."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from uvah_bus import Bus
from uvah_cond import brief_form, t2v2
from uvah_bus import archive, failinject
from uvah_bus.artifact_index import write_index
from uvah_bus.common import sha256_file, uvah_root
from uvah_bus.run import new_story_dir, update_meta
from uvah_bus.verify import verify_run

LABEL_NOTE = "B0 one-shot baseline: the film length is limited by the single-call limit of the backend (15 s), so it is shorter than the other systems' films"
MAX_VIDEO_S = 15
SEED = 1
WALL_CAP_S = 600.0
DEFAULT_PKG = Path(os.environ.get("UVAH_GENERATION_PKG") or (uvah_root() / "runs" / "inbox" / "generation_pkg"))
TASK_SENTENCE = re.compile(r"^Please make a short film\b.*$", re.M)


def parse_brief(text: str) -> dict:
    """Split a brief.natural.md into title, story paragraph, audio paragraph, task sentence and the nominal length in seconds."""
    lines = text.replace("\r\n", "\n").split("\n")
    title = next((l[2:].strip() for l in lines if l.startswith("# ")), "")
    body = [l for l in lines if not l.startswith("# ")]
    paras = [p.strip() for p in "\n".join(body).split("\n\n") if p.strip()]
    task = next((p for p in paras if TASK_SENTENCE.match(p)), None)
    if task is None:
        raise ValueError("brief has no task sentence ('Please make a short film ...')")
    rest = [p for p in paras if p is not task]
    audio = next((p for p in rest if p.startswith("The film must have a soundtrack")), "")
    story = [p for p in rest if p is not audio]
    if len(story) != 1:
        raise ValueError(f"expected exactly one story paragraph, found {len(story)}")
    m = re.search(r"(?:about|at most)\s+(\d+)\s+seconds", task)
    if not m:
        raise ValueError("no nominal length in the task sentence")
    return dict(title=title, story=story[0], audio=audio, task_sentence=task, nominal_s=int(m.group(1)))


def parse_full(text: str) -> dict:
    """C-set task: the whole brief file is used verbatim for both prompts (on-screen text lists and spoken lines stay in); only the nominal length is read."""
    m = re.search(r"(?:about|at most)\s+(\d+)\s+seconds", text)
    if not m:
        raise ValueError("no nominal length in the brief")
    return dict(title="", story=text.replace("\r\n", "\n").strip(), audio="", task_sentence="", nominal_s=int(m.group(1)), full=True)


def build_prompts(b: dict) -> dict:
    if b.get("full"):
        return dict(first_frame=b["story"], video=b["story"], removed_words=[], video_seconds=min(MAX_VIDEO_S, b["nominal_s"]))
    first = b["story"]
    removed = []
    if re.search(r"(?i)cinematic", first):
        removed = re.findall(r"(?i)cinematic", first)
        first = re.sub(r"(?i)\s*cinematic\s*", " ", first).strip()
    video = b["story"] + ("\n\n" + b["audio"] if b["audio"] else "")
    return dict(first_frame=first, video=video, removed_words=removed, video_seconds=min(MAX_VIDEO_S, b["nominal_s"]))


def run_one(task: str, backend: str, budget_usd: float, image_cap: int = 1, pkg: Path = DEFAULT_PKG, wall_cap_s: float = WALL_CAP_S,
            backend_obj=None, runs_root=None, max_video_s: int = MAX_VIDEO_S, kind: str = "nat", seed: int = SEED, t3_dir=None, t2v2_spec=None) -> dict:
    form = brief_form.brief_form()                  # env UVAH_BRIEF_FORM: natural (default) | structured
    brief_path = Path(pkg) / "tasks" / task / brief_form.brief_filename(form)
    defect = None
    if t3_dir:                                      # T3 repair: structured brief + defect list verbatim, one call for the whole film (agent_inputs only)
        form = "structured"
        brief_path = Path(t3_dir) / task / "brief.structured.md"
        defect = (Path(t3_dir) / task / "defect_list.md").read_bytes().decode("utf-8").replace("\r\n", "\n").strip()
    raw = brief_path.read_bytes()
    if form == "structured":
        brief = brief_form.parse_structured(raw.decode("utf-8"))
        pr = brief_form.build_structured_prompts(brief, defect)
        if pr["over_limit"]:                        # the cut rule is not enough: do not start, do not spend, report
            return dict(task=task, run=None, status="error", error_code="PROMPT_OVER_LIMIT", steps={}, seed=seed, ledger_usd=0.0,
                        error_message=f"structured prompt still over the limit after the cut rule: {pr['structured']}", per_shot_check={"match": True})
    else:
        text = raw.decode("utf-8")
        if t2v2_spec:                               # T2 v2: the v2 limits replace the v1 task sentence in the task text
            t2v2_c = t2v2.load_spec(t2v2_spec)[task]
            text = t2v2.rewrite_brief(text, t2v2_c)
        brief = (parse_full if task.startswith("C-") else parse_brief)(text)
        pr = build_prompts(brief)
    pr["video_seconds"] = min(max_video_s, brief["nominal_s"])
    if t2v2_spec:                                   # one shot: within total seconds and the single-shot limit (one shot <= max shots; cost checked by the caps)
        pr["video_seconds"] = t2v2.one_shot_seconds(t2v2_c, brief["nominal_s"], max_video_s)
    t0 = time.time()
    ctx = new_story_dir("main", "B0", kind, task, backend if isinstance(backend, str) else "real", budget_usd=budget_usd,
                        brief_sha256=__import__("hashlib").sha256(raw).hexdigest(), notes=LABEL_NOTE, runs_root=runs_root)
    update_meta(ctx.story_dir, brief_form=form)
    if t2v2_spec:
        (ctx.story_dir / "constraints_t2v2.json").write_text(json.dumps(dict(task=task, **t2v2_c, video_seconds=pr["video_seconds"], shots=1, task_sentence=t2v2.task_sentence(t2v2_c)), indent=1), encoding="utf-8")
    if form == "structured":                        # the run directory holds only the structured brief
        shutil.copyfile(brief_path, ctx.story_dir / "brief.structured.md")
        if t3_dir:
            shutil.copyfile(Path(t3_dir) / task / "defect_list.md", ctx.story_dir / "defect_list.md")
    if backend_obj is None and backend == "real":          # same as the wan26_flash tier: audio on, so the price used for the ledger is the with-audio price
        from uvah_backend_wan26 import WanBackend
        backend_obj = WanBackend(resolution="720P", audio=True)          # region: UVAH_WAN_REGION, default intl
    bus = Bus(ctx=ctx, backend=backend_obj or backend, budget_usd=budget_usd, per_shot_max_video_calls=1, per_shot_max_image_calls=1,
              timeout_s=max(60.0, wall_cap_s - 60.0), max_retries=0, retry_sleep_s=0, retry_rate_limited=False, max_gen_calls=1 + int(image_cap),
              fixed_clip_seconds=None)
    sd = ctx.story_dir
    req = dict(task=task, brief_sha256=sha256_file(brief_path), seed=seed, first_frame_prompt=pr["first_frame"], video_prompt=pr["video"],
               video_seconds=pr["video_seconds"], audio=True, removed_words=pr["removed_words"], removed_word_count=len(pr["removed_words"]), full_brief_verbatim=bool(brief.get("full")), first_frame_file="images/first.png", brief_form=form, structured_prompt_record=pr.get("structured"), t3_defect_list_sha256=(__import__("hashlib").sha256(defect.encode("utf-8")).hexdigest() if defect else None))
    (sd / "request.json").write_text(json.dumps(req, indent=1, ensure_ascii=False), encoding="utf-8")
    out = dict(task=task, run=str(sd), status="error", error_code=None, error_message=None, steps={}, seed=seed)
    img = bus.gen_image(pr["first_frame"], None, "shot01", "images/first.png", seed)
    out["steps"]["image"] = dict(ok=img["ok"], error_code=img["error_code"], error_message=img.get("error_message"), cost_usd=img.get("cost_usd"))
    vid = None
    if img["ok"] and time.time() - t0 < wall_cap_s:
        vid = bus.gen_video(pr["video"], "images/first.png", float(pr["video_seconds"]), seed, "shot01", params=dict(audio=True))
        out["steps"]["video"] = dict(ok=vid["ok"], error_code=vid["error_code"], error_message=vid.get("error_message"), cost_usd=vid.get("cost_usd"),
                                     has_audio=vid.get("has_audio"), output_path=vid.get("output_path"))
    failed = vid if vid and not vid["ok"] else (img if not img["ok"] else None)
    if failed:
        out.update(error_code=failed["error_code"], error_message=failed.get("error_message"))
    elif vid is None:
        out.update(error_code="WALL_CLOCK", error_message="wall-clock cap reached before the video call")
    else:
        shutil.copy2(sd / vid["output_path"], sd / "final.mp4")
        sub = bus.submit_final("final.mp4", 1)
        out["steps"]["submit"] = dict(ok=sub["ok"], error_code=sub["error_code"])
        out["status"] = "ok" if sub["ok"] else "error"
    led = bus.ledger()
    out["ledger_usd"] = led.get("cum_usd")
    out["wall_s"] = round(time.time() - t0, 1)
    if out["status"] == "ok":
        from uvah_bus.bus import probe_video
        info = probe_video(sd / "final.mp4")
        out["clip"] = dict(duration_s=round(info["duration_s"], 3), width=info["width"], height=info["height"], fps=info["fps"], has_audio=info["has_audio"],
                           bytes=(sd / "final.mp4").stat().st_size, sha256=sha256_file(sd / "final.mp4"))
        (sd / "shot_manifest.json").write_text(json.dumps(dict(
            schema="uvah.shot_manifest/0.1", system="B0", task=task, n_shots=1, total_duration_s=out["clip"]["duration_s"],
            shots=[dict(shot_id="shot01", clip="clips/" + Path(vid["output_path"]).name, start_s=0.0, duration_s=out["clip"]["duration_s"],
                        first_frame="images/first.png", seed=seed, has_audio=True)]), indent=1), encoding="utf-8")
    v = verify_run(sd, require_submit=out["status"] == "ok")
    out["verify_run"] = dict(ok=v["ok"], errors=v["errors"], warnings=v["warnings"])
    (sd / "report.md").write_text(_report(out, brief, pr, req), encoding="utf-8", newline="\n")
    update_meta(sd, b0=True, status=out["status"], error_code=out["error_code"], wall_s=out["wall_s"])
    reasons = {"script": "B0 is a one-shot baseline: it writes no script (the brief text is the whole input)",
               "storyboard": "B0 is a one-shot baseline: one shot, no storyboard stage",
               "process_log": "B0 has no agent conversation or plans: a fixed driver makes the two calls"}
    failinject.finalize(sd)                    # T2: copy the bus-side injection log into the run (no-op unless injection is on for this task)
    idx = write_index(sd, reasons)
    out["index"] = str(idx)
    ij = json.loads(idx.read_text(encoding="utf-8"))
    out["run_bytes"] = ij["total_bytes"]
    out["per_shot_check"] = _per_shot_check(sd, ij)
    return out


def _per_shot_check(sd: Path, ij: dict) -> dict:
    """per_shot_generation mp4 count must equal the number of successful video calls in the ledger; otherwise write PER_SHOT_MISMATCH.md."""
    ok_calls = 0
    for line in (sd / "ledger.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r.get("tool") == "gen_video" and r.get("status") == "ok":
                ok_calls += 1
    mp4 = [f["path"] for f in ij["categories"]["per_shot_generation"]["files"] if f["path"].lower().endswith(".mp4")]
    res = dict(ledger_ok_video_calls=ok_calls, per_shot_mp4=len(mp4), match=ok_calls == len(mp4), files=mp4)
    rep = archive.write_report(sd)                 # the bus archive is the reference; a file missing from the run folder is only listed
    if rep["archive_present"]:
        res.update(match=rep["match"], archive_ok=rep["archive_ok"], agent_missing_archive_ok=[x["call_id"] for x in rep["agent_missing_archive_ok"]])
    if not res["match"] and not rep["archive_present"]:
        txt = "\n".join(["# PER_SHOT_MISMATCH", "", f"ledger successful video calls: {ok_calls}",
                         f"mp4 files in per_shot_generation: {len(mp4)} {mp4}", ""])
        (sd / "PER_SHOT_MISMATCH.md").write_text(txt, encoding="utf-8", newline="\n")
    return res


def _report(out: dict, brief: dict, pr: dict, req: dict) -> str:
    c = out.get("clip") or {}
    lines = ["# B0 one-shot baseline report (program generated)", "",
             f"- task: {out['task']}  status: {out['status']}  error: {out['error_code'] or 'none'}",
             f"- {LABEL_NOTE}",
             f"- nominal length in the brief: {brief['nominal_s']} s; length requested from the backend: {pr['video_seconds']} s; actual film length: {c.get('duration_s', 'n/a')} s",
             f"- calls: 1 image (image-01 first frame), 1 video (audio on, seed {out.get("seed", SEED)}), no retry, no stitching, no editing",
             f"- ledger USD: {out.get('ledger_usd')}  wall: {out['wall_s']} s",
             f"- first-frame prompt: the story paragraph only; removed words: {pr['removed_words'] or 'none'}",
             f"- clip: {c.get('width')}x{c.get('height')} @ {c.get('fps')} fps, audio stream: {c.get('has_audio')}",
             f"- verify_run: {out['verify_run']['ok']}", "", "The full request is in request.json."]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m uvah_cond.b0_run", description=__doc__.split("\n")[0])
    ap.add_argument("--task", action="append", required=True)
    ap.add_argument("--backend", choices=("mock", "real"), required=True)
    ap.add_argument("--budget-usd", type=float, required=True, help="paid cap in USD, given by the user (no default)")
    ap.add_argument("--image-cap", type=int, default=1, help="image calls per task (user number)")
    ap.add_argument("--pkg", default=str(DEFAULT_PKG))
    ap.add_argument("--kind", default="nat", help="run directory suffix (B0.<kind>), e.g. FORMAL1")
    ap.add_argument("--block-retries", type=int, default=0, help="CONTENT_BLOCKED: same prompts, next seed, at most N more attempts (new run dir each)")
    ap.add_argument("--stop-after-blocks", type=int, default=0, help="0: any failure stops the batch; N: CONTENT_BLOCKED tasks do not stop it until N in a row")
    ap.add_argument("--cap-usd", type=float, default=0.0, help="stop before an attempt when spent + 0.8 would exceed this (0 = off)")
    ap.add_argument("--cap-images", type=int, default=0, help="stop before an attempt when image calls would exceed this (0 = off)")
    ap.add_argument("--spent-usd", type=float, default=0.0, help="already spent in this batch family (counted from the user's cap)")
    ap.add_argument("--spent-images", type=int, default=0)
    ap.add_argument("--first-seed", action="append", default=[], metavar="TASK=SEED")
    ap.add_argument("--status-file", default="")
    ap.add_argument("--t2v2-spec", default="", help="T2 v2: constraint table (CSV); its limits replace the v1 task sentence and cap the clip length")
    ap.add_argument("--t3-dir", default="", help="T3 repair: agent_inputs directory (brief.structured.md + defect_list.md per task)")
    ap.add_argument("--claim", action="store_true", help="parallel mode: take a task by creating an exclusive claim file; skip tasks that have a run dir or a claim")
    a = ap.parse_args(argv)
    first = {k: int(v) for k, _, v in (x.partition("=") for x in a.first_seed)}
    spent, images, blocks_in_row, code = a.spent_usd, a.spent_images, 0, 0
    for t in a.task:
        if a.claim and not _claim(a.kind, t):          # parallel drivers: a task already claimed or run by another one is skipped
            continue
        seed, tries, last = first.get(t, SEED), 0, None
        while True:
            if (a.cap_usd and spent + 0.8 > a.cap_usd) or (a.cap_images and images + 1 > a.cap_images):
                print(json.dumps(dict(stop="cap", spent_usd=spent, images=images)))
                return 3
            r = run_one(t, a.backend, a.budget_usd, a.image_cap, Path(a.pkg), kind=a.kind, seed=seed, t3_dir=a.t3_dir or None, t2v2_spec=a.t2v2_spec or None)
            spent += r.get("ledger_usd") or 0.0
            images += 1
            print(json.dumps(r, ensure_ascii=False), flush=True)
            last = r
            if r["error_code"] == "CONTENT_BLOCKED" and a.block_retries and tries < a.block_retries:
                _note(a.status_file, r, "retry with next seed" )
                tries, seed = tries + 1, seed + 1
                continue
            break
        if last["error_code"] == "CONTENT_BLOCKED" and a.stop_after_blocks:
            _note(a.status_file, last, "recorded as failure, batch continues")
            blocks_in_row += 1
            if blocks_in_row >= a.stop_after_blocks:
                print(json.dumps(dict(stop="blocks_in_row", n=blocks_in_row)))
                return 4
            continue
        blocks_in_row = 0
        if last["status"] != "ok" or not last["per_shot_check"]["match"]:
            code = 1
            break                       # a failure stops the batch; the failed run stays
    return code


def _claim(kind: str, task: str) -> bool:
    """True when this process may run the task: no run dir yet and the exclusive claim file could be created (atomic across processes)."""
    from uvah_bus.run import RUNS_ROOT
    base = RUNS_ROOT / "main" / f"B0.{kind}"
    base.mkdir(parents=True, exist_ok=True)
    if (base / task).exists():
        return False
    try:
        fd = os.open(str(base / f".claim_{task}"), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return True


def _note(path, r, what):
    """One line per content block (task, place, code, cost) appended to STATUS.md."""
    if not path:
        return
    place = "first frame" if not r["steps"].get("image", {}).get("ok", True) else "video"
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"* BLOCK {r['task']} seed {r.get('seed')}: {place}, {r['error_code']}, cost {r.get('ledger_usd')} USD, dir {r['run']} -> {what}\n")


if __name__ == "__main__":
    raise SystemExit(main())
