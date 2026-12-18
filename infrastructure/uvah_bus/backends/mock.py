"""Mock backend: no network, no key. Placeholder PNG (PIL) and MP4 (ffmpeg, slow zoom on the first frame)."""
from __future__ import annotations

import hashlib
import subprocess
import time
from pathlib import Path

from ..common import BackendError
from ..osutil import ToolMissing, tool_cmd
from .base import Backend

_calls_seen: dict = {}


class MockBackend(Backend):
    name = "mock"
    endpoint_image = "mock-image"
    endpoint_video = "mock-video"
    key_env = None
    min_seconds, max_seconds = 1.0, 10.0

    def __init__(self, mock_charges: bool = False, price_image: float = 0.035, price_video_per_s: float = 0.025,
                 profile: str | None = None, gpu_s_per_video_s: float = 30.0, **_):
        """profile=None: the old first-frame mock (6 s clips, silent, USD).
        profile="h3": behaves like the local H3 service for the bus: t2va / fl2va / ref2va, integer 4-15 s clips with an audio track,
        accounting in GPU seconds (no money). No network, no GPU; ffmpeg only."""
        self.mock_charges, self._pi, self._pv = mock_charges, price_image, price_video_per_s
        self.profile, self._gpu_rate = profile, gpu_s_per_video_s
        if profile == "h3":
            self.video_tasks = ("t2va", "fl2va", "ref2va")
            self.min_seconds, self.max_seconds = 4.0, 15.0
            self.fixed_seconds, self.has_audio, self.cost_unit = None, True, "gpu_second"
            self.max_video_references = 4
            self.size = (1280, 768)
            self.fps = 24
            self.endpoint_video = "mock-h3"
        elif profile is not None:
            raise ValueError("mock profile must be None or 'h3'")

    def video_capabilities(self) -> dict:
        d = super().video_capabilities()
        if self.profile == "h3":
            d.update(integer_seconds=True, short_edge=768)
        return d

    def image_capabilities(self) -> dict:
        return dict(default_size=[1280, 704], ranges=dict(min_w=64, max_w=4096, min_h=64, max_h=4096, multiple_of=2),
                    max_reference_images=10, supports_edit=True)

    def price_image(self, n_refs: int | None = None) -> float:
        return self._pi if (self.mock_charges and self.profile is None) else 0.0

    def price_video(self, seconds: float) -> float:
        if self.profile == "h3":
            return round(self._gpu_rate * seconds, 6)          # estimated GPU seconds
        return round(self._pv * seconds, 6) if self.mock_charges else 0.0

    def _simulate(self, params: dict, call_key: str):
        err = (params or {}).get("mock_error")
        if err:
            raise BackendError(err, f"mock error simulated: {err}", billed=(params or {}).get("mock_billed"))
        once = (params or {}).get("mock_error_once")
        if once and not _calls_seen.get(call_key):
            _calls_seen[call_key] = True
            raise BackendError(once, f"mock error simulated once: {once}")
        d = float((params or {}).get("mock_delay_s", 0) or 0)
        if d:
            time.sleep(d)

    def image(self, prompt, refs, seed, out, params, timeout_s):
        from PIL import Image, ImageDraw
        self._simulate(params, "img:" + hashlib.sha256(prompt.encode()).hexdigest())
        h = hashlib.sha256(prompt.encode("utf-8")).digest()
        col = (60 + h[0] % 120, 60 + h[1] % 120, 60 + h[2] % 120)
        w, hgt = (params or {}).get("size") or self.size
        im = Image.new("RGB", (int(w), int(hgt)), col)
        d = ImageDraw.Draw(im)
        for i in range(8):                       # distinct but deterministic geometry per prompt
            x0, y0 = h[3 + i] * 4, h[11 + i] * 2
            d.rectangle([x0, y0, x0 + 120 + h[19 + i], y0 + 80 + h[21 + i] // 2], outline=(255, 255, 255), width=3)
        d.text((20, 20), f"mock image {h.hex()[:10]} refs={len(refs)}", fill=(255, 255, 255))
        out.parent.mkdir(parents=True, exist_ok=True)
        im.save(out)
        return dict(endpoint=self.endpoint_image, request_id=None)

    def video(self, prompt, first_frame, seconds, seed, out, params, timeout_s):
        refs = list((params or {}).get("references") or [])
        task = (params or {}).get("task") or "fl2va"
        src = first_frame or (refs[0] if refs else None)
        self._simulate(params, "vid:" + hashlib.sha256((prompt + str(src) + task).encode()).hexdigest())
        n = int(round(seconds * self.fps))
        out.parent.mkdir(parents=True, exist_ok=True)
        w, h = self.size
        tag = hashlib.sha256(prompt.encode()).hexdigest()[:12]
        if src is not None:
            vf = (f"scale={w*2}:{h*2}:force_original_aspect_ratio=increase,crop={w*2}:{h*2},zoompan=z='min(1+on*0.0006,1.08)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                  f":d=1:s={w}x{h}:fps={self.fps},format=yuv420p")
            vin = ["-loop", "1", "-framerate", str(self.fps), "-i", str(src)]
        else:                                                   # t2va: a flat colour picture derived from the prompt
            c = hashlib.sha256(prompt.encode()).digest()
            vf = "format=yuv420p"
            vin = ["-f", "lavfi", "-i", f"color=c=0x{c[0]:02x}{c[1]:02x}{c[2]:02x}:s={w}x{h}:r={self.fps}"]
        audio = self.has_audio and not (params or {}).get("mock_no_audio")
        ain = ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={seconds:g}"] if audio else []
        acodec = ["-c:a", "aac", "-b:a", "64k", "-ac", "2"] if audio else ["-an"]
        cmd = (["ffmpeg", "-v", "error", "-y"] + vin + ain + ["-frames:v", str(n), "-vf", vf, "-c:v", "libx264", "-crf", "30",
               "-preset", "veryfast"] + acodec + ["-metadata", f"comment=mock {tag}", str(out)])
        try:
            subprocess.run(tool_cmd(cmd), check=True, capture_output=True, timeout=max(30, timeout_s))
        except subprocess.TimeoutExpired:
            raise BackendError("BACKEND_TIMEOUT", "ffmpeg timed out")
        except (subprocess.CalledProcessError, FileNotFoundError, ToolMissing) as e:
            raise BackendError("BACKEND_ERROR", f"mock video encode failed: {type(e).__name__}")
        if seed is None and self.profile == "h3":              # like the real service adapter: a chosen seed is returned and recorded
            seed = int(hashlib.sha256((prompt + "seed").encode()).hexdigest()[:8], 16) % (2**31 - 1)
        meta = dict(endpoint=self.endpoint_video, request_id=None, num_frames=n, fps=self.fps, seed=seed)
        if self.profile == "h3":
            meta.update(gpu_seconds=round(0.9 * self._gpu_rate * seconds, 3), task=task)     # "measured" wall clock x cards
        return meta
