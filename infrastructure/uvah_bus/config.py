"""Generation-side provider configuration (`config/providers.generation.yaml`) and its offline checks.

Roles: planner_llm, video, image. Each role has a `local` and an `api` entry; the profile (`local | api | mixed`) says which one is used
(`mixed` needs `tiers: {role: local|api}`). One tier per role per experiment; the choice goes into meta.json.
This module reads ONLY the generation-side file. The evaluation-side file (providers.evaluation.yaml) belongs to the evaluation windows:
it is never read, written or looked for here, and a file of that name next to the generation config is reported as a leak.

Keys never appear in configuration: only the NAME of the environment variable (`key_env`). Numbers the user must choose (caps) are never
defaulted here: a missing cap is reported as `needs_user_value`."""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import miniyaml

ROLES = ("planner_llm", "video", "image")
TIERS = ("local", "api", "wan")        # "wan": Wan 2.6 Flash via DashScope (video + image roles only; profile `mixed` with tiers)
PROFILES = ("local", "api", "mixed")
KINDS = {"planner_llm": ("openai_compatible",), "video": ("sglang_h3", "fal_h3", "wan26"), "image": ("minimax_image", "local_placeholder", "wan26_image")}
LIMIT_KEYS = ("per_task_wall_clock_s", "per_task_max_generation_calls", "per_shot_max_retries", "per_task_gpu_second_cap", "per_task_usd_cap")
FORBIDDEN_FILE = "providers.evaluation.yaml"

SECRET_VALUE_KEYS = re.compile(r"(?i)^(key|api_?key|token|secret|password|authorization|bearer)$")
SECRET_PATTERNS = [re.compile(p) for p in (
    r"sk-[A-Za-z0-9_\-]{16,}", r"(?i)bearer\s+[A-Za-z0-9._\-]{20,}", r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?[A-Za-z0-9._\-]{16,}",
    r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}")]
PLACEHOLDER = re.compile(r"^<.*>$")


class ConfigError(ValueError):
    pass


def load_config(path) -> dict:
    p = Path(path)
    try:
        d = miniyaml.load(p.read_text(encoding="utf-8"))
    except OSError as e:
        raise ConfigError(f"cannot read the configuration file: {type(e).__name__}") from None
    except miniyaml.YamlError as e:
        raise ConfigError(f"the configuration file is not valid YAML: {e}") from None
    if not isinstance(d, dict):
        raise ConfigError("the configuration must be a mapping at the top level")
    return d


def tiers_for(cfg: dict, profile: str | None = None) -> dict:
    """{role: 'local'|'api'} for the profile (default: the file's own `profile`)."""
    prof = profile or cfg.get("profile")
    if prof not in PROFILES:
        raise ConfigError(f"profile must be one of {PROFILES}, got {prof!r}")
    if prof in TIERS:
        return {r: prof for r in ROLES}
    t = cfg.get("tiers") or {}
    bad = {r: t.get(r) for r in ROLES if t.get(r) not in TIERS}
    if bad:
        raise ConfigError(f"profile mixed needs tiers for every role (local|api); problem with: {sorted(bad)}")
    return {r: t[r] for r in ROLES}


def role_cfg(cfg: dict, role: str, tier: str) -> dict:
    c = ((cfg.get("roles") or {}).get(role) or {}).get(tier)
    if not isinstance(c, dict):
        raise ConfigError(f"roles.{role}.{tier} is missing")
    return c


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _placeholder(v) -> bool:
    return v is None or (isinstance(v, str) and bool(PLACEHOLDER.match(v.strip())))


def _walk_secrets(o, path, out):
    if isinstance(o, dict):
        for k, v in o.items():
            if SECRET_VALUE_KEYS.match(str(k)) and isinstance(v, str) and v.strip() and not PLACEHOLDER.match(v.strip()):
                out.append(f"{path}.{k} holds a literal value (only the name of an environment variable may be written; use key_env)")
            _walk_secrets(v, f"{path}.{k}", out)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            _walk_secrets(v, f"{path}[{i}]", out)


def scan_text_for_secrets(text: str, label: str, env: dict | None = None) -> list:
    """Plain-text keys in a file's text: well-known key shapes, and the current VALUE of any environment variable that looks like a key."""
    hits = []
    for rx in SECRET_PATTERNS:
        if rx.search(text):
            hits.append(f"{label}: text matches a key-like pattern")
            break
    env = os.environ if env is None else env
    for k, v in env.items():
        if v and len(v) >= 12 and re.search(r"(?i)(key|token|secret|password)", k) and v in text:
            hits.append(f"{label}: contains the value of environment variable {k}")
    return hits


def check_config(path, profile: str | None = None, require_env: bool = False, scan_paths: list | None = None, env: dict | None = None) -> dict:
    """Offline contract check. Returns {ok, profile, tiers, errors, needs_user_value, warnings, env}. Never touches the network."""
    errors, needs, warnings = [], [], []
    env = os.environ if env is None else env
    p = Path(path)
    res = dict(ok=False, config=str(p), profile=None, tiers=None, errors=errors, needs_user_value=needs, warnings=warnings, env={})
    try:
        cfg = load_config(p)
    except ConfigError as e:
        errors.append(str(e))
        return res
    text = p.read_text(encoding="utf-8")
    for s in scan_text_for_secrets(text, p.name, env):
        errors.append("plaintext secret: " + s)
    _walk_secrets(cfg, "config", errors)
    if (p.parent / FORBIDDEN_FILE).exists():
        errors.append(f"{FORBIDDEN_FILE} lies next to the generation configuration: evaluation-side files must not be on the generation side")
    try:
        tiers = tiers_for(cfg, profile)
    except ConfigError as e:
        errors.append(str(e))
        return res
    res["profile"], res["tiers"] = profile or cfg.get("profile"), tiers
    roles = cfg.get("roles") or {}
    for role in ROLES:
        tier = tiers[role]
        c = (roles.get(role) or {}).get(tier)
        w = f"roles.{role}.{tier}"
        if not isinstance(c, dict):
            errors.append(f"{w} is missing")
            continue
        kind = c.get("kind")
        if kind not in KINDS[role]:
            errors.append(f"{w}.kind must be one of {KINDS[role]}, got {kind!r}")
            continue
        key_env = c.get("key_env")
        if tier in ("api", "wan"):
            if not key_env or _placeholder(key_env):
                errors.append(f"{w}.key_env must name an environment variable")
        if key_env and not _placeholder(key_env):
            isset = bool(env.get(key_env))
            res["env"][key_env] = "set" if isset else "unset"
            if not isset:
                (errors if require_env else warnings).append(f"environment variable {key_env} ({w}) is not set")
        if kind == "openai_compatible":
            for k in ("base_url", "model"):
                if not isinstance(c.get(k), str) or _placeholder(c.get(k)):
                    errors.append(f"{w}.{k} is missing")
            if not isinstance(c.get("vision"), bool):
                errors.append(f"{w}.vision must be true or false")
            for k in ("max_concurrency", "timeout_s"):
                if not _num(c.get(k)) or c.get(k) <= 0:
                    errors.append(f"{w}.{k} must be a positive number")
        elif kind == "sglang_h3":
            eps = c.get("endpoints")
            if not isinstance(eps, dict) or not eps:
                errors.append(f"{w}.endpoints must map task names to service URLs")
            else:
                for t, u in eps.items():
                    if t not in ("t2va", "fl2va", "ref2va"):
                        errors.append(f"{w}.endpoints has an unknown task {t!r}")
                    if not isinstance(u, str) or not re.match(r"^https?://", u):
                        errors.append(f"{w}.endpoints.{t} must be an http(s) URL")
                if "ref2va" in eps and not (isinstance(c.get("max_reference_images"), int) and c["max_reference_images"] >= 1):
                    needs.append(f"{w}.max_reference_images (ref2va is configured; take the number from the official model card)")
            sr = c.get("seconds_range")
            if not (isinstance(sr, list) and len(sr) == 2 and all(isinstance(x, int) for x in sr) and 4 <= sr[0] <= sr[1] <= 15):
                errors.append(f"{w}.seconds_range must be [min, max] whole seconds inside 4..15")
            for k in ("max_concurrency", "timeout_s"):
                if not _num(c.get(k)) or c.get(k) <= 0:
                    errors.append(f"{w}.{k} must be a positive number")
            if c.get("cost_unit") != "gpu_second":
                errors.append(f"{w}.cost_unit must be gpu_second for sglang_h3")
            srv = c.get("server") or {}
            if _placeholder(srv.get("pinned_commit")) or not isinstance(srv.get("pinned_commit"), str):
                errors.append(f"{w}.server.pinned_commit must be set (the SGLang commit is pinned for reproducibility)")
            if _placeholder(srv.get("weights_revision")) or not isinstance(srv.get("weights_revision"), str):
                warnings.append(f"{w}.server.weights_revision is not set (record the exact weights revision / checkpoint hash for reproducibility)")
            par = srv.get("parallel") or {}
            if isinstance(par, str):
                par = {"mode": par}
            if ("fsdp" in str(par).lower() or srv.get("fsdp") or par.get("fsdp") or srv.get("use_fsdp_inference")
                    or str(srv.get("use_fsdp_inference")).lower() == "true"):
                errors.append(f"{w}.server: FSDP inference is not allowed (silent-corruption risk); use tensor / Ulysses parallelism")
            if par.get("cfg_parallel", 1) != 1:
                errors.append(f"{w}.server.parallel.cfg_parallel must be 1")
            d = c.get("defaults") or {}
            for k in ("short_edge", "num_inference_steps", "flow_shift", "audio_flow_shift"):
                if k in d and not _num(d[k]):
                    errors.append(f"{w}.defaults.{k} must be a number")
        elif kind == "wan26":
            if c.get("resolution", "720P") not in ("720P", "1080P"):
                errors.append(f"{w}.resolution must be 720P or 1080P")
            if not isinstance(c.get("audio"), bool):
                errors.append(f"{w}.audio must be true or false (the benchmark needs true)")
            if c.get("region", "intl") not in ("cn", "intl"):
                errors.append(f"{w}.region must be intl (default) or cn (backup tier)")
        elif kind == "wan26_image":
            pass          # served by the same WanBackend as the video role (image-01 for text-to-image, wan2.6-image with references)
        elif kind == "minimax_image":
            for k in ("base_url", "model"):
                if not isinstance(c.get(k), str) or _placeholder(c.get(k)):
                    errors.append(f"{w}.{k} is missing")
        if tier == "api" and c.get("cost_unit") not in ("usd", None):
            errors.append(f"{w}.cost_unit for the api tier must be usd")
    lim = cfg.get("limits") or {}
    need_keys = ["per_task_max_generation_calls", "per_shot_max_retries", "per_task_wall_clock_s"]
    need_keys.append("per_task_gpu_second_cap" if tiers["video"] == "local" else "per_task_usd_cap")
    for k in need_keys:
        v = lim.get(k)
        if _placeholder(v) or not _num(v) or v <= 0:
            if k == "per_shot_max_retries" and _num(v) and v == 0:
                continue
            needs.append(f"limits.{k} (a number only the user can choose)")
    for sp in scan_paths or []:
        sp = Path(sp)
        files = [sp] if sp.is_file() else [f for f in sp.rglob("*") if f.is_file() and f.suffix.lower() in (".log", ".jsonl", ".txt", ".json", ".yaml", ".yml", ".md")]
        for f in files[:5000]:
            try:
                t = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for s in scan_text_for_secrets(t, str(f), env):
                errors.append("plaintext secret: " + s)
    res["ok"] = not errors and not needs
    return res


# ----------------------------------------------------------------------------- building backends from the configuration
def import_h3():
    """The role-adapter package. In a plain source tree it is found next to the bus package."""
    try:
        import uvah_backend_h3 as m
    except ImportError:
        import sys
        sib = Path(__file__).resolve().parents[2] / "backend"
        if (sib / "uvah_backend_h3").is_dir() and str(sib) not in sys.path:
            sys.path.insert(0, str(sib))
        import uvah_backend_h3 as m
    return m


def build_roles(cfg: dict, profile: str | None = None, env_check: bool = False):
    """(CompositeBackend, PlannerLLM, tiers). The caller has run check_config first; nothing here touches the network."""
    from uvah_bus.backends.composite import CompositeBackend
    tiers = tiers_for(cfg, profile)
    h3 = import_h3()
    FalH3Backend, H3Backend, LocalImagePlaceholder, MiniMaxImageBackend, PlannerLLM = (
        h3.FalH3Backend, h3.H3Backend, h3.LocalImagePlaceholder, h3.MiniMaxImageBackend, h3.PlannerLLM)
    vc = role_cfg(cfg, "video", tiers["video"])
    ic = role_cfg(cfg, "image", tiers["image"])
    pc = role_cfg(cfg, "planner_llm", tiers["planner_llm"])
    if vc["kind"] == "wan26":                     # one adapter serves both the video and the image role
        if ic["kind"] != "wan26_image":
            raise ConfigError("roles.video kind wan26 needs roles.image kind wan26_image")
        from uvah_backend_wan26 import WanBackend
        return WanBackend(resolution=vc.get("resolution", "720P"), audio=bool(vc.get("audio")), region=os.environ.get("UVAH_WAN_REGION") or vc.get("region", "intl")), PlannerLLM(pc), tiers
    video = H3Backend(vc) if vc["kind"] == "sglang_h3" else FalH3Backend(vc)
    image = MiniMaxImageBackend(ic) if ic["kind"] == "minimax_image" else LocalImagePlaceholder(ic)
    return CompositeBackend(image, video, tiers), PlannerLLM(pc), tiers


def limits_from(cfg: dict) -> dict:
    return dict(cfg.get("limits") or {})
