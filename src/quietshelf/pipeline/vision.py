"""The verdict: how much of the shelf is bare, and what state that is.

The vision step only ever sees the masked frame. It answers with a percentage, a confidence and
one sentence; the state is the pipeline's, from fixed lines (§7.8). A failed step degrades the
verdict, never the image, and never raises (§7.10).
"""

from __future__ import annotations

import io
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from PIL import Image

from quietshelf import scene

log = logging.getLogger(__name__)
STOCKED_AT_MOST, EMPTY_AT_LEAST = 20, 80
TRIES = 3
WAITS_S = (1, 2)  # the original also waited 4 s after the last try, which bought nothing


@dataclass(frozen=True)
class Assessment:
    bare_pct: float
    confidence: float
    sentence: str


class VisionError(Exception):
    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


class Vision(Protocol):
    name: str

    def assess(self, masked_jpeg: bytes) -> Assessment: ...


@dataclass(frozen=True)
class Verdict:
    state: str
    bare_pct: int | None
    confidence: float
    sentence: str
    model: str
    attempts: int


def state_for(pct: float) -> tuple[str, int]:
    rounded = max(0, min(100, math.floor(pct + 0.5)))
    if rounded <= STOCKED_AT_MOST:
        return "stocked", rounded
    if rounded >= EMPTY_AT_LEAST:
        return "empty", rounded
    return "partial", rounded


def judge(
    vision: Vision, masked_jpeg: bytes, *, sleep: Callable[[float], None] = time.sleep
) -> Verdict:
    for attempt in range(1, TRIES + 1):
        try:
            a = vision.assess(masked_jpeg)
            if not math.isfinite(a.bare_pct) or not math.isfinite(a.confidence):
                raise VisionError("the answer was not a number", retryable=False)
            state, pct = state_for(a.bare_pct)
            confidence = max(0.0, min(1.0, a.confidence))
            return Verdict(state, pct, confidence, a.sentence[:280], vision.name, attempt)
        except Exception as e:  # noqa: BLE001 - the verdict call never raises
            retryable = isinstance(e, VisionError) and e.retryable
            log.warning("The vision step failed (try %d): %s", attempt, e)
            if not retryable or attempt == TRIES:
                return Verdict(
                    "error", None, 0.0, "The shelf could not be judged.", vision.name, attempt
                )
            sleep(WAITS_S[attempt - 1])
    raise AssertionError("unreachable")  # pragma: no cover


WALL_NEAR = 30
MASKED_BELOW = 16
BOARD_NEAR = 60
STEP = 4
MIN_BOARD_SEEN = 0.05  # below this share of the shelf edges, there is no shelf in view
HALF_HIDDEN = 0.5


class LocalEstimator:
    """Measures, across the shelf bands of the simulated shop, the share of the tins' span that
    shows the wall behind. It knows this shop's layout; it is a stand-in for a vision model, not
    a general one. Mask pixels are left out and lower the confidence."""

    name = "local-estimator"

    def assess(self, masked_jpeg: bytes) -> Assessment:
        image = Image.open(io.BytesIO(masked_jpeg)).convert("RGB")
        px = image.load()
        assert px is not None  # noqa: S101
        span = (45, 45 + scene.PER_SHELF * scene.TIN_W + (scene.PER_SHELF - 1) * 30)
        bare = covered = masked = 0
        board_seen = board_all = 0
        for level in range(scene.SHELVES):
            top = 300 + level * 420
            board = [px[x, top + scene.TIN_H + 15] for x in range(span[0], span[1], STEP)]
            board_seen += sum(_near(p, scene.BOARD, BOARD_NEAR) for p in board)  # type: ignore[arg-type]
            board_all += len(board)
            for y in range(top + 2, top + scene.TIN_H - 2, STEP):
                for x in range(span[0], span[1], STEP):
                    p = px[x, y]
                    if max(p) < MASKED_BELOW:  # type: ignore[arg-type]
                        masked += 1
                    elif _near(p, scene.WALL, WALL_NEAR):  # type: ignore[arg-type]
                        bare += 1
                    else:
                        covered += 1
        visible = board_seen / board_all
        if visible < MIN_BOARD_SEEN:
            return Assessment(100.0, 0.2, "No shelf edge in view, so the frame reads as bare.")
        seen = bare + covered
        pct = 100.0 * bare / seen if seen else 100.0
        # How much of the shelf edge shows is how much of the shelf this reading can vouch for.
        confidence = round(0.9 * visible * seen / (seen + masked), 3)
        if visible < HALF_HIDDEN:
            return Assessment(pct, confidence, "Most of the shelf is hidden by something in front.")
        return Assessment(pct, confidence, f"About {round(pct)}% of the shelf shows the wall.")


def _near(p: tuple[int, int, int], target: tuple[int, int, int], limit: int) -> bool:
    return sum(abs(a - b) for a, b in zip(p, target, strict=True)) < limit
