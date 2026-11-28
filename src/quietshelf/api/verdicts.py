"""Verdicts live only as files beside their images (§9.1). Each is read once and kept: a
verdict file, once written, describes its frame for good."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class Listed:
    key: str
    modified: float
    captured_at: float | None = None  # from the masked frame's own metadata


class Bucket(Protocol):
    def listing(self, prefix: str) -> list[Listed]: ...
    def folders(self, prefix: str) -> list[str]: ...
    def read(self, key: str) -> bytes | None: ...
    def sign(self, key: str, seconds: int) -> str: ...


class VerdictCache:
    def __init__(self, bucket: Bucket, limit: int = 20_000) -> None:
        self._bucket = bucket
        self._limit = limit
        self._kept: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> dict[str, Any] | None:
        """The parsed verdict, or None while the frame is still being judged."""
        with self._lock:
            if key in self._kept:
                return self._kept[key]
        data = self._bucket.read(key)
        if data is None:
            return None
        try:
            body = json.loads(data)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(body, dict):
            return None
        with self._lock:
            if len(self._kept) >= self._limit:
                self._kept.pop(next(iter(self._kept)))
            self._kept[key] = body
        return body
