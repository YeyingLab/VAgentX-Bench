from .base import Backend
from .mock import MockBackend


def load_backend(name: str, **kw) -> Backend:
    if name == "mock":
        return MockBackend(**kw)
    if name == "real":
        from .real import RealBackend
        return RealBackend(**kw)
    raise ValueError("backend must be 'mock' or 'real'")
