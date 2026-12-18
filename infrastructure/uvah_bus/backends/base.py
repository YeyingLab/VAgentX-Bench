"""Internal backend adapter interface (contract section 2.8). Real and mock implement exactly this."""
from __future__ import annotations

from pathlib import Path


class Backend:
    name = "none"               # "mock" or "real"
    endpoint_image = ""
    endpoint_video = ""
    fps = 24
    size = (1280, 704)
    video_seconds_allowed: tuple = ()      # empty = any value in (min_s, max_s)
    min_seconds = 1.0
    max_seconds = 10.0
    key_env: str | None = None             # name of the environment variable that holds the key (never its value)

    image_default_size = (1280, 704)
    max_reference_images = 10
    supports_edit = True

    def image_capabilities(self) -> dict:
        """What gen_image can do on this backend (contract v0.3). Adapters override this when they support more than the default.
        `sizes`: list of exact [w, h] pairs, or `ranges`: {"min_w","max_w","min_h","max_h","multiple_of"} (exactly one of the two)."""
        return dict(default_size=list(self.image_default_size), sizes=[list(self.image_default_size)],
                    max_reference_images=self.max_reference_images, supports_edit=self.supports_edit)

    cost_unit = "usd"                      # "usd" or "gpu_second" (v0.17): the unit of price_image / price_video and of the caps
    has_audio = False                      # True when clips come with their own audio track (the bus then requires and keeps it)
    video_tasks: tuple = ("fl2va",)        # first-frame video only, as before v0.17
    fixed_seconds: float | None = 6.0      # pilot rule (Wan path): every clip has this length; None = any length in [min, max]
    max_video_references = 0

    def video_capabilities(self) -> dict:
        """What gen_video can do on this backend (contract v0.17): tasks, seconds range, audio, reference images, short edge, cost unit.
        The default describes the pre-v0.17 first-frame backends, so older adapters need no change."""
        secs = list(self.video_seconds_allowed) if self.video_seconds_allowed else None
        return dict(tasks=list(self.video_tasks), min_seconds=self.min_seconds, max_seconds=self.max_seconds, seconds_allowed=secs,
                    integer_seconds=False, fixed_seconds=self.fixed_seconds, has_audio=self.has_audio,
                    max_reference_images=self.max_video_references, short_edge=min(self.size), fps=self.fps, cost_unit=self.cost_unit)

    def price_image(self, n_refs: int | None = None) -> float:
        """Estimated price of one image call; adapters with several channels price by channel (n_refs = number of references)."""
        raise NotImplementedError

    def price_video(self, seconds: float) -> float:
        raise NotImplementedError

    def check_ready(self) -> str | None:
        """Return an error message when the backend cannot run (e.g. key missing), else None."""
        return None

    def image(self, prompt: str, refs: list[Path], seed: int | None, out: Path, params: dict, timeout_s: float) -> dict:
        """Write a PNG to `out` (size in params["size"] = [w, h], default 1280x704). Return meta {endpoint, request_id, ...}. Raise BackendError."""
        raise NotImplementedError

    def video(self, prompt: str, first_frame: Path | None, seconds: float, seed: int | None, out: Path, params: dict,
              timeout_s: float) -> dict:
        """Write an MP4 to `out`. Return meta {endpoint, request_id, num_frames, fps, seed}; local backends also {gpu_seconds}.
        Raise BackendError. Backends with several tasks get params["task"] (t2va | fl2va | ref2va) and params["references"] (list of
        Paths); first_frame is None for t2va and ref2va."""
        raise NotImplementedError
