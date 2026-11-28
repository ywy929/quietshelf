"""The camera's change check: does the shelf look different from the day it was stocked?

It knows nothing about products. The frame, as it arrives, is cut into a 16×12 grid; each
region's mean brightness and spread are kept as one byte each; a region has changed when its
mean moves by more than 18 or its spread by more than 14. More than 60% of regions changed means
something is in front of the lens. The result is a label on the telemetry, never a gate.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageStat, UnidentifiedImageError

COLS, ROWS = 16, 12
REGIONS = COLS * ROWS
MEAN_BAR = 18
SPREAD_BAR = 14
OCCLUDED_ABOVE = 0.60


@dataclass(frozen=True)
class Signature:
    means: bytes
    spreads: bytes

    def to_bytes(self) -> bytes:
        return self.means + self.spreads

    @classmethod
    def from_bytes(cls, data: bytes) -> Signature:
        if len(data) != 2 * REGIONS:
            raise ValueError("A baseline is 384 bytes.")
        return cls(data[:REGIONS], data[REGIONS:])


@dataclass(frozen=True)
class Reading:
    changed: bool
    regions: int
    occluded: bool
    strongest: int
    strongest_region: int
    flip: bool


def signature(jpeg: bytes) -> Signature | None:
    """The grid's statistics, sampling every second pixel each way. None for a frame that
    cannot be decoded: the reading is then simply left out."""
    try:
        image = Image.open(io.BytesIO(jpeg))
        image.load()
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    grey = image.convert("L")
    half = grey.resize((grey.width // 2, grey.height // 2), Image.Resampling.NEAREST)
    w, h = half.width / COLS, half.height / ROWS
    means, spreads = bytearray(), bytearray()
    for row in range(ROWS):
        for col in range(COLS):
            box = (round(col * w), round(row * h), round((col + 1) * w), round((row + 1) * h))
            stat = ImageStat.Stat(half.crop(box))
            means.append(min(255, round(stat.mean[0])))
            spreads.append(min(255, round(stat.stddev[0])))
    return Signature(bytes(means), bytes(spreads))


def changed_regions(now: Signature, baseline: Signature) -> list[int]:
    """The regions, numbered row by row from the frame's top left, that moved past either bar."""
    return [
        i
        for i in range(REGIONS)
        if abs(now.means[i] - baseline.means[i]) > MEAN_BAR
        or abs(now.spreads[i] - baseline.spreads[i]) > SPREAD_BAR
    ]


def compare(now: Signature, baseline: Signature, *, last_changed: bool) -> Reading:
    moved = len(changed_regions(now, baseline))
    strongest, strongest_region = 0, 0
    for i in range(REGIONS):
        d_mean = abs(now.means[i] - baseline.means[i])
        if d_mean > strongest:
            strongest, strongest_region = d_mean, i
    occluded = moved > OCCLUDED_ABOVE * REGIONS
    # Ruling: an occluded frame keeps the last state. Someone standing in front of an emptied
    # shelf has not restocked it.
    changed = last_changed if occluded else moved > 0
    return Reading(
        changed=changed,
        regions=moved,
        occluded=occluded,
        strongest=strongest,
        strongest_region=strongest_region,
        flip=changed != last_changed,
    )
