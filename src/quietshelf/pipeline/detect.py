"""Finding faces to mask. The detector is pluggable; the default finds the simulator's drawn
heads, and like the original's models it knows only upright faces.

A detector is not assumed safe to call from two threads at once: the original's was not, and
it returned wrong answers silently, which is a privacy failure (§7.5). Every call goes through
one lock.
"""

from __future__ import annotations

import threading
from collections import deque
from typing import Protocol

from PIL import Image

from quietshelf.pipeline.geometry import Box

THRESHOLD = 0.6
SKIN = (226, 182, 152)
EYES = (40, 30, 30)
SCALE = 4
MIN_AREA = 40  # pixels at quarter size


class Detector(Protocol):
    name: str

    def faces(self, image: Image.Image) -> list[tuple[Box, float]]: ...


_LOCK = threading.Lock()


def detect(detector: Detector, image: Image.Image, threshold: float = THRESHOLD) -> list[Box]:
    with _LOCK:
        found = detector.faces(image)
    return [box for box, score in found if score >= threshold]


def _near(pixel: tuple[int, int, int], target: tuple[int, int, int], limit: int) -> bool:
    return sum(abs(a - b) for a, b in zip(pixel, target, strict=True)) < limit


class SceneDetector:
    """A skin-toned blob with two dark eyes side by side in its upper half is a face."""

    name = "scene"

    def faces(self, image: Image.Image) -> list[tuple[Box, float]]:
        small = image.convert("RGB").reduce(SCALE)
        w, h = small.size
        pixels = small.load()
        assert pixels is not None  # noqa: S101 - a loaded RGB image always has pixel access
        skin = [[_near(pixels[x, y], SKIN, 60) for x in range(w)] for y in range(h)]  # type: ignore[arg-type]
        seen = [[False] * w for _ in range(h)]
        found: list[tuple[Box, float]] = []
        for y in range(h):
            for x in range(w):
                if not skin[y][x] or seen[y][x]:
                    continue
                box, area = self._blob(skin, seen, x, y, w, h)
                if area < MIN_AREA:
                    continue
                score = 0.9 if self._two_eyes(pixels, box) else 0.3
                x0, y0, x1, y1 = box
                found.append(((x0 * SCALE, y0 * SCALE, (x1 + 1) * SCALE, (y1 + 1) * SCALE), score))
        return found

    @staticmethod
    def _blob(
        skin: list[list[bool]], seen: list[list[bool]], x: int, y: int, w: int, h: int
    ) -> tuple[Box, int]:
        queue = deque([(x, y)])
        seen[y][x] = True
        x0, y0, x1, y1, area = x, y, x, y, 0
        while queue:
            cx, cy = queue.popleft()
            area += 1
            x0, y0, x1, y1 = min(x0, cx), min(y0, cy), max(x1, cx), max(y1, cy)
            for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if 0 <= nx < w and 0 <= ny < h and skin[ny][nx] and not seen[ny][nx]:
                    seen[ny][nx] = True
                    queue.append((nx, ny))
        return (x0, y0, x1, y1), area

    @staticmethod
    def _two_eyes(pixels: object, box: Box) -> bool:
        x0, y0, x1, y1 = box
        bh = y1 - y0 + 1
        mid = (x0 + x1) / 2
        left = right = False
        for y in range(y0 + int(bh * 0.3), y0 + int(bh * 0.55) + 1):
            for x in range(x0, x1 + 1):
                if _near(pixels[x, y], EYES, 90):  # type: ignore[index]
                    if x < mid:
                        left = True
                    else:
                        right = True
        return left and right
