# UVAH-CANARY-EVAL-0633456B230C8AEB
"""MiniMax judge (non-agentic): one chat call per proposition, frames as images, the card SKILL.md as the instruction.

The model has no tools and no file access. It sees only: the card rubric, one proposition, the shot strips of this video.
Output is turned into judge_result.json and then goes through the same validation and scoring as every other judge.
The key is read from the environment variable MINIMAX_API_KEY only; it is never written anywhere.
"""
from __future__ import annotations
from . import paths

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import core

BASE = os.environ.get("UVAH_MINIMAX_BASE", "https://api.minimaxi.com/v1")
MODEL = os.environ.get("UVAH_MINIMAX_MODEL", "MiniMax-M3")
SKILL_OF = {"M3.id_prop": "judge-identity", "M5.loc_lar": "judge-location", "M7.state_prop": "judge-state", "M8.event_prop": "judge-event"}
ROOT = Path(__file__).resolve().parents[1]

COMMON = """You are the evaluation judge of a video evaluation pipeline. You see numbered shot strips (6 frames per strip, ids printed in the top-left corner of each frame) from ONE short film and judge ONE proposition with the rubric below.
Rules that never bend:
1. Verdicts are holds, not_holds or unclear. Unclear is never a pass. Use only what is visible; never infer from what the story would imply.
2. Every part cites frame ids printed on the strips (format F<shot>_<index>, for example F03_02). Never invent ids.
3. `observed` is plain English, at most 240 characters, no hedging words (probably, seems, may be, not clearly) on holds or not_holds parts; use unclear instead.
4. `shots` in the proposition may be hints; verify them against what you see.
Return ONLY one JSON object, no prose, no code fence, of this exact shape:
{"verdict": "holds|not_holds|unclear", "shots": [ints], "evidence": ["F01_00"], "confidence": 1-5, "unclear_reason": "only when unclear: not_visible|occluded_or_small|ambiguous|frames_insufficient|conflicting_evidence|shot_not_found",
 "n_stages": int (state card only), "note": "short",
 "parts": [{"label": "short", "shots": [int], "verdict": "holds|not_holds|unclear", "evidence": ["F01_00"], "observed": "what is literally visible", "state_label": int (state card only, holds parts), "unclear_reason": "optional"}]}
"""


def _img(path: Path) -> dict:
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()}}


REQ_LOG = Path(os.environ.get("UVAH_MM_LOG") or (paths.EVAL_WS / "results" / "minimax_requests.jsonl"))
_RL_WORDS = ("limit", "remain", "quota", "retry-after", "balance")


def _reqlog(row: dict) -> None:
    """One line per MiniMax request of this window (component=eval); the key is shared with the generation side, so usage must be countable."""
    try:
        REQ_LOG.parent.mkdir(parents=True, exist_ok=True)
        with REQ_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "component": "eval", "kind": "frame_judge", "model": MODEL, **row}) + "\n")
    except OSError:
        pass


def _call(messages: list[dict], max_tokens: int = 20000, timeout: int = 240) -> tuple[str, dict]:
    key = os.environ["MINIMAX_API_KEY"]
    body = json.dumps({"model": MODEL, "messages": messages, "max_tokens": max_tokens, "temperature": 0.2}).encode()
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(BASE + "/chat/completions", data=body,
                                         headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
            resp = urllib.request.urlopen(req, timeout=timeout)
            rl = {k.lower(): v for k, v in dict(resp.headers).items() if any(w in k.lower() for w in _RL_WORDS)}
            r = json.load(resp)
            u = r.get("usage", {})
            _reqlog({"status": "ok" if r.get("base_resp", {}).get("status_code", 0) == 0 else "api_error", "http": 200,
                     "api_code": r.get("base_resp", {}).get("status_code"), "api_msg": str(r.get("base_resp", {}).get("status_msg") or "")[:80] or None,
                     "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"), "rate_headers": rl or None})
            if r.get("base_resp", {}).get("status_code", 0) != 0:
                raise RuntimeError(f"api status {r['base_resp'].get('status_code')}: {r['base_resp'].get('status_msg')}")
            return r["choices"][0]["message"]["content"], {**r.get("usage", {}), "_model": r.get("model")}
        except urllib.error.HTTPError as e:
            _reqlog({"status": "http_error", "http": e.code, "rate_headers": {k.lower(): v for k, v in dict(e.headers).items() if any(w in k.lower() for w in _RL_WORDS)} or None})
            last = f"http {e.code}"
            if e.code not in (429, 500, 502, 503, 504):
                break
        except Exception as e:  # network or api status
            last = type(e).__name__ + ": " + str(e)[:150]
        time.sleep(5 * 2 ** attempt)
    raise RuntimeError(last)


def parse_json(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("no JSON object")
    return json.loads(text[a:b + 1])


def judge_one(sandbox: Path, prop: dict, manifest: dict) -> tuple[dict | None, dict, str]:
    card = core.TYPE_TO_CARD[prop["type"]]
    rubric = (ROOT / "skills" / SKILL_OF[card] / "SKILL.md").read_text(encoding="utf-8")
    hint = f"Shot hints (may be wrong): {prop['shots']}" if prop.get("shots") else "No shot hints: find the relevant shots yourself."
    content = [{"type": "text", "text": f"PROPOSITION (id {prop['id']}, type {prop['type']}, mode {prop['mode']}):\n{prop['text']}\n{hint}\n"
                f"The film has {manifest['n_shots']} shots. Strips follow, one per shot, in time order."}]
    for st in manifest["strips"]:
        content.append({"type": "text", "text": f"Shot {st['shot']} strip (frames {', '.join(st['frame_ids'])}, left to right, top to bottom):"})
        content.append(_img(sandbox / st["path"]))
    content.append({"type": "text", "text": "Now follow the rubric and return the JSON object."})
    msgs = [{"role": "system", "content": COMMON + "\n=== RUBRIC ===\n" + rubric}, {"role": "user", "content": content}]
    usage_total = {"prompt_tokens": 0, "completion_tokens": 0, "model": None}
    raw = ""
    for attempt in range(2):
        try:
            raw, usage = _call(msgs)
            usage_total["prompt_tokens"] += usage.get("prompt_tokens", 0)
            usage_total["completion_tokens"] += usage.get("completion_tokens", 0)
            usage_total["model"] = usage.get("_model") or usage_total["model"]
            obj = parse_json(raw)
            return obj, usage_total, raw
        except (ValueError, json.JSONDecodeError):
            msgs = msgs + [{"role": "assistant", "content": raw[:2000]}, {"role": "user", "content": "That was not valid JSON. Return only the JSON object."}]
        except RuntimeError as e:
            return None, usage_total, f"ERROR {e}"
    return None, usage_total, raw


def run_judge(sandbox: Path, out_dir: Path, workers: int = 3, only_types: set[str] | None = None) -> dict:
    sandbox, out_dir = Path(sandbox), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    props = json.loads((sandbox / "propositions.json").read_text(encoding="utf-8"))
    if only_types:
        props = [p for p in props if p["type"] in only_types]
    manifest = core.load_manifest(sandbox)
    t0 = time.time()
    with ThreadPoolExecutor(workers) as ex:
        results = list(ex.map(lambda p: judge_one(sandbox, p, manifest), props))
    findings, tokens, raws = [], 0, {}
    tin = tout = 0
    model_returned = None
    for p, (obj, usage, raw) in zip(props, results):
        tokens += usage["prompt_tokens"] + usage["completion_tokens"]
        tin += usage["prompt_tokens"]; tout += usage["completion_tokens"]
        model_returned = usage.get("model") or model_returned
        raws[p["id"]] = raw
        if obj is None:
            continue
        card = core.TYPE_TO_CARD[p["type"]]
        parts = obj.get("parts") or []
        ev = obj.get("evidence") or sorted({e for x in parts for e in x.get("evidence", [])})
        f = {"proposition_id": p["id"], "card": card, "verdict": obj.get("verdict", "unclear"),
             "shots": [s for s in obj.get("shots", []) if isinstance(s, int) and s >= 1], "evidence": ev or ["F01_00"],
             "confidence": int(obj.get("confidence") or 3) if str(obj.get("confidence") or 3).isdigit() else 3,
             "parts": parts, "note": str(obj.get("note", ""))[:300]}
        if obj.get("unclear_reason"):
            f["unclear_reason"] = obj["unclear_reason"]
        if f["verdict"] == "unclear" and "unclear_reason" not in f:
            f["unclear_reason"] = "ambiguous"
        if obj.get("n_stages"):
            f["n_stages"] = int(obj["n_stages"])
        for x in parts:   # light shape repair; verdict logic stays in core
            x.setdefault("label", "part"); x.setdefault("observed", "-"); x.setdefault("shots", []); x.setdefault("evidence", [])
            x["shots"] = [s for s in x["shots"] if isinstance(s, int) and s >= 1]
            if not x["evidence"]:
                x["evidence"] = ["F01_00"]
                if x.get("verdict") in ("holds", "not_holds"):
                    x["verdict"] = "unclear"
            if x.get("state_label") is not None and not isinstance(x["state_label"], int):
                x["state_label"] = None
        if parts:
            findings.append(f)
    video_id = json.loads((sandbox / "context.json").read_text(encoding="utf-8"))["video_id"]
    result = {"schema": "uvah.judge_result/0.1", "video_id": video_id, "findings": findings}
    (out_dir / "judge_result.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    (out_dir / "raw_responses.json").write_text(json.dumps(raws, indent=1), encoding="utf-8")
    return {"tokens": tokens, "input_tokens": tin, "output_tokens": tout, "sec": time.time() - t0, "usd": None,
            "model": model_returned or MODEL, "endpoint": BASE, "n_calls": len(props),
            "n_failed": sum(1 for o in results if o[0] is None)}
