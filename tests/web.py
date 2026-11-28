"""Starlette's TestClient prefers httpx2 and warns once, at import, when given httpx. A pyproject
filter loses to the gate's `-W error`, so the one warning is silenced here, around this import."""

import warnings

with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message="Using `httpx` with `starlette.testclient`")
    from fastapi.testclient import TestClient

__all__ = ["TestClient"]
