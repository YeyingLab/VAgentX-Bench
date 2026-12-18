"""python -m uvah_bus.cli <command> [--story-dir DIR]
Output: exactly one ASCII-only JSON line on stdout. Exit 0 for handled failures (ok=false), non-zero only for crashes."""
from __future__ import annotations

import argparse
import json
import sys

from .bus import Bus
from .store import TraceError, TraceWriter
from .verify import summarize, verify_run


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def build_parser():
    ap = argparse.ArgumentParser(prog="uvah_bus.cli")
    ap.add_argument("--story-dir", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, shot=True):
        p.add_argument("--story-dir", dest="story_dir2", default=None)
        p.add_argument("--actor", default=None)
        if shot:
            p.add_argument("--shot-id", default=None)

    p = sub.add_parser("gen-image"); common(p)
    p.add_argument("--prompt-file", required=True); p.add_argument("--ref", action="append", default=[])
    p.add_argument("--out"); p.add_argument("--seed", type=int); p.add_argument("--stage")
    p.add_argument("--size", help="WIDTHxHEIGHT, e.g. 1280x704 (default) or 1408x704")
    p = sub.add_parser("image-capabilities"); common(p, False)
    p = sub.add_parser("gen"); common(p)
    p.add_argument("--prompt-file", required=True); p.add_argument("--first-frame")
    p.add_argument("--seconds", type=float); p.add_argument("--seed", type=int); p.add_argument("--stage")
    p.add_argument("--params-file")
    p.add_argument("--task", choices=["t2va", "fl2va", "ref2va"], default=None, help="video task (default fl2va = first frame)")
    p.add_argument("--ref", action="append", default=[], help="reference image for ref2va (repeatable)")
    p = sub.add_parser("video-capabilities"); common(p, False)
    p = sub.add_parser("extract-frame"); common(p)
    p.add_argument("--video", required=True); p.add_argument("--frac", type=float, default=0.5)
    p.add_argument("--t-seconds", type=float); p.add_argument("--out")
    p = sub.add_parser("view"); common(p)
    p.add_argument("--source", action="append", required=True); p.add_argument("--n", type=int, default=8)
    p.add_argument("--cols", type=int, default=4); p.add_argument("--width", type=int, default=480)
    p = sub.add_parser("ack"); common(p, False)
    p.add_argument("--call-id", required=True); p.add_argument("--code", required=True)
    p = sub.add_parser("note"); common(p)
    p.add_argument("--kind", required=True); p.add_argument("--data-file"); p.add_argument("--text-file"); p.add_argument("--stage")
    p = sub.add_parser("concat"); common(p, False)
    p.add_argument("--clip", action="append", required=True); p.add_argument("--out", default="final.mp4")
    p = sub.add_parser("submit"); common(p, False)
    p.add_argument("--path", default="final.mp4"); p.add_argument("--n-shots", type=int)
    p = sub.add_parser("summary"); common(p, False)
    p = sub.add_parser("ledger"); common(p, False)
    p = sub.add_parser("trace-emit"); common(p)
    p.add_argument("--type", required=True); p.add_argument("--stage"); p.add_argument("--args-file", required=True)
    p.add_argument("--status", default="ok"); p.add_argument("--error-code"); p.add_argument("--note")
    p.add_argument("--cost-usd", type=float, default=0.0); p.add_argument("--tokens-file"); p.add_argument("--call-id")
    p.add_argument("--latency-s", type=float, default=0.0)
    p = sub.add_parser("verify-run"); common(p, False)
    p.add_argument("--require-submit", action="store_true"); p.add_argument("--expect-clips", type=int)
    return ap


def run(argv=None) -> dict:
    a = build_parser().parse_args(argv)
    sd = a.story_dir2 or a.story_dir
    c = a.cmd
    if c == "verify-run":
        return verify_run(sd or __import__("os").environ["UVAH_RUN_DIR"], a.require_submit, a.expect_clips)
    if c == "trace-emit":
        try:
            tw = TraceWriter(sd)
            tokens = json.loads(_read(a.tokens_file)) if a.tokens_file else None
            row = tw.emit(type=a.type, actor=a.actor or "unknown:agent", shot_id=a.shot_id, stage=a.stage,
                          args=json.loads(_read(a.args_file)), status=a.status, error_code=a.error_code, cost_usd=a.cost_usd,
                          tokens=tokens, latency_s=a.latency_s, call_id=a.call_id, note=a.note)
            return dict(ok=True, seq=row["seq"])
        except (TraceError, ValueError) as e:
            return dict(ok=False, error_code="INVALID_ARGUMENT", error_message=str(e)[:300])
    if c == "summary":
        return summarize(sd or __import__("os").environ["UVAH_RUN_DIR"])
    if __import__("os").environ.get("UVAH_BUS_URL"):          # agent sessions: the server holds the keys and the Bus
        bus = _Remote()
    else:
        bus = Bus.from_env() if sd is None else Bus(**_bus_kwargs(sd))
    if c == "gen-image":
        size = None
        if a.size:
            try:
                w, h = a.size.lower().split("x")
                size = dict(width=int(w), height=int(h))
            except ValueError:
                return dict(ok=False, error_code="INVALID_ARGUMENT", error_message="--size must look like 1280x704")
        return bus.gen_image(_read(a.prompt_file), a.ref, a.shot_id, a.out, a.seed, a.actor, a.stage, size=size)
    if c == "image-capabilities":
        return bus.image_capabilities()
    if c == "gen":
        params = json.loads(_read(a.params_file)) if a.params_file else None
        return bus.gen_video(_read(a.prompt_file), a.first_frame, a.seconds, a.seed, a.shot_id, params, a.actor, a.stage,
                             a.task, a.ref or None)
    if c == "video-capabilities":
        return bus.video_capabilities()
    if c == "extract-frame":
        return bus.extract_frame(a.video, a.frac, a.t_seconds, a.out, a.shot_id, a.actor)
    if c == "view":
        return bus.view_frames(a.source if len(a.source) > 1 else a.source[0], a.n, a.cols, a.width, a.shot_id, a.actor)
    if c == "ack":
        return bus.ack_view(a.call_id, a.code, a.actor)
    if c == "note":
        return bus.note(a.kind, json.loads(_read(a.data_file)) if a.data_file else None,
                        _read(a.text_file) if a.text_file else None, a.shot_id, a.actor, a.stage)
    if c == "concat":
        return bus.concat(a.clip, a.out, a.actor)
    if c == "submit":
        return bus.submit_final(a.path, a.n_shots, a.actor)
    if c == "ledger":
        return bus.ledger()
    raise SystemExit(2)


class _Remote:
    """Same methods as Bus (the ones the CLI uses), each sent to the bus server."""

    @staticmethod
    def _c(method, **kw):
        from . import client
        return client.call(method, **kw)

    def gen_image(self, prompt, reference_images, shot_id, out, seed, actor, stage, size=None):
        return self._c("gen_image", prompt=prompt, reference_images=reference_images, shot_id=shot_id, out=out, seed=seed,
                       actor=actor, stage=stage, size=size)

    def gen_video(self, prompt, first_frame, seconds, seed, shot_id, params, actor, stage, task=None, references=None):
        return self._c("gen_video", prompt=prompt, first_frame=first_frame, seconds=seconds, seed=seed, shot_id=shot_id,
                       params=params, actor=actor, stage=stage, task=task, references=references)

    def video_capabilities(self):
        return self._c("video_capabilities")

    def extract_frame(self, video, frac, t_seconds, out, shot_id, actor):
        return self._c("extract_frame", video=video, frac=frac, t_seconds=t_seconds, out=out, shot_id=shot_id, actor=actor)

    def view_frames(self, sources, n, cols, width, shot_id, actor):
        return self._c("view_frames", sources=sources, n=n, cols=cols, width=width, shot_id=shot_id, actor=actor)

    def ack_view(self, call_id, code, actor):
        return self._c("ack_view", call_id=call_id, code=code, actor=actor)

    def note(self, kind, data, text, shot_id, actor, stage):
        return self._c("note", kind=kind, data=data, text=text, shot_id=shot_id, actor=actor, stage=stage)

    def concat(self, clips, out, actor):
        return self._c("concat", clips=clips, out=out, actor=actor)

    def submit_final(self, path, n_shots, actor):
        return self._c("submit_final", path=path, n_shots=n_shots, actor=actor)

    def ledger(self):
        return self._c("ledger")

    def image_capabilities(self):
        return self._c("image_capabilities")


def _bus_kwargs(sd):
    import os
    from .store import RunContext
    ctx = RunContext.from_env(sd)
    cond = ctx.condition.split(".")[0]
    mg = os.environ.get("UVAH_MAX_GEN_CALLS")
    return dict(ctx=ctx, backend=ctx.backend, budget_usd=float(os.environ.get("UVAH_BUDGET_USD") or (12.0 if cond == "F" else 8.0)),
                max_gen_calls=int(mg) if mg else None)


def main(argv=None):
    try:
        out = run(argv)
    except SystemExit:
        raise
    except Exception as e:                                       # crash: non-zero exit
        sys.stdout.write(json.dumps(dict(ok=False, error_code="INTERNAL_ERROR", error_message=f"{type(e).__name__}: {str(e)[:200]}")) + "\n")
        sys.exit(1)
    sys.stdout.write(json.dumps(out, ensure_ascii=True) + "\n")


if __name__ == "__main__":
    main()
