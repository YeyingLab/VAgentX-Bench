"""CompositeBackend: the `image` role and the `video` role chosen separately (each with its own tier), presented to the bus as one backend.

The bus talks to one object; this one forwards image calls to the image adapter and video calls to the video adapter. Money for images
(`price_image`, usually 0 on a monthly plan) and GPU seconds for video are kept apart by the bus (contract v0.17)."""
from __future__ import annotations

from pathlib import Path

from .base import Backend


class CompositeBackend(Backend):
    name = "real"

    def __init__(self, image: Backend, video: Backend, tiers: dict | None = None):
        self.image_b, self.video_b = image, video
        self.tiers = dict(tiers or {})
        self.endpoint_image, self.endpoint_video = image.endpoint_image, video.endpoint_video
        self.fps, self.size = video.fps, video.size
        self.video_seconds_allowed = video.video_seconds_allowed
        self.min_seconds, self.max_seconds = video.min_seconds, video.max_seconds
        self.cost_unit, self.has_audio = video.cost_unit, video.has_audio
        self.fixed_seconds, self.video_tasks = video.fixed_seconds, video.video_tasks
        self.max_video_references = video.max_video_references
        self.key_env = image.key_env or video.key_env
        self.max_concurrency = getattr(video, "max_concurrency", None)
        self.image_default_size = image.image_default_size

    def image_capabilities(self) -> dict:
        return self.image_b.image_capabilities()

    def video_capabilities(self) -> dict:
        return self.video_b.video_capabilities()

    def price_image(self, n_refs=None) -> float:
        return self.image_b.price_image(n_refs)

    def price_video(self, seconds: float) -> float:
        return self.video_b.price_video(seconds)

    def check_ready(self) -> str | None:
        return self.image_b.check_ready() or self.video_b.check_ready()

    def check_ready_video(self) -> str | None:
        return self.video_b.check_ready()

    def check_ready_image(self) -> str | None:
        return self.image_b.check_ready()

    def image(self, prompt, refs, seed, out: Path, params, timeout_s):
        return self.image_b.image(prompt, refs, seed, out, params, timeout_s)

    def video(self, prompt, first_frame, seconds, seed, out: Path, params, timeout_s):
        return self.video_b.video(prompt, first_frame, seconds, seed, out, params, timeout_s)

    def provenance(self) -> dict:
        d = dict(tiers=self.tiers, image_endpoint=self.endpoint_image, video_endpoint=self.endpoint_video)
        if hasattr(self.video_b, "provenance"):
            d["video"] = self.video_b.provenance()
        return d
