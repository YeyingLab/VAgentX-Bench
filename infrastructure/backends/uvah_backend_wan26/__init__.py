"""Wan 2.6 real backend adapter (window B).

Image: wan2.6-image (async, DashScope). Video: wan2.6-i2v-flash (first-frame driven, async, DashScope).
The key is read from the environment variable DASHSCOPE_API_KEY and is never logged or returned.
"""
from .wan import WanBackend, classify_error

__all__ = ["WanBackend", "classify_error"]
