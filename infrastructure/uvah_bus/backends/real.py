"""Real backend slot.
  * Default: the Wan 2.6 Flash adapter delivered by window B as module `uvah_backend_wan26` (class `WanBackend(Backend)`).
  * H3 experiments (contract v0.17): when UVAH_GENERATION_CONFIG names a generation-side provider configuration, the `image` and `video`
    roles are built from it (profile from UVAH_PROFILE, default the file's own). Nothing else in the bus changes."""
from __future__ import annotations

import os

from .base import Backend


def RealBackend(**kw) -> Backend:
    cfg_path = os.environ.get("UVAH_GENERATION_CONFIG")
    if cfg_path:
        from ..config import build_roles, load_config
        backend, _planner, _tiers = build_roles(load_config(cfg_path), os.environ.get("UVAH_PROFILE") or None)
        return backend
    try:
        from uvah_backend_wan26 import WanBackend      # type: ignore
    except ImportError as e:
        raise RuntimeError("real backend adapter 'uvah_backend_wan26' (window B) is not installed") from e
    return WanBackend(**kw)
