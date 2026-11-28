"""The shelf the camera sees: three shelves of tins in an invented corner shop, drawn upright and
then turned 90° clockwise, as the camera's mount turns it. People are drawn as simple figures
with heads, so the pipeline has faces to mask and the tests have their true positions.

Everything is drawn, nothing is photographed, and the same seed gives the same bytes.
"""

from __future__ import annotations

import io
import random
from dataclasses import dataclass

from PIL import Image, ImageDraw

Box = tuple[int, int, int, int]  # x0, y0, x1, y1, in the raw (turned) frame

UPRIGHT = (1080, 1920)
KINDS = (
    "stocked",
    "one-taken",
    "half",
    "bare",
    "person",
    "person-passing",
    "person-leaning",  # head on its side: the detector misses it
    "person-edge",  # head half out of frame: the detector misses it
    "dim",
    "blocked",
    "no-shelf",
)
WALL = (212, 206, 196)
BOARD = (118, 84, 52)
CLOTHES = (58, 68, 108)
SKIN = (226, 182, 152)
EYES = (40, 30, 30)
TIN_COLOURS = [
    (176, 42, 40),
    (40, 98, 160),
    (226, 168, 40),
    (52, 132, 72),
    (120, 60, 140),
    (200, 90, 30),
]
TIN_W, TIN_H = 180, 240  # big enough to own a whole 120×90 region however they fall
# Three shelves, not four: with four the tins filled so much of the frame that an emptied shelf
# sat on the change check's 60% line and read as occluded for some seeds.
SHELVES, PER_SHELF = 3, 5


@dataclass(frozen=True)
class Scene:
    kind: str
    upright: Image.Image
    raw: Image.Image
    jpeg: bytes
    tins: list[Box]
    heads: list[Box]


def _turned(box: Box) -> Box:
    """An upright box as it lies in the raw frame after a 90° clockwise turn."""
    x0, y0, x1, y1 = box
    return (UPRIGHT[1] - y1, x0, UPRIGHT[1] - y0, x1)


def _tin_boxes() -> list[Box]:
    boxes = []
    for level in range(SHELVES):
        top = 300 + level * 420
        for k in range(PER_SHELF):
            left = 45 + k * (TIN_W + 30)
            boxes.append((left, top, left + TIN_W, top + TIN_H))
    return boxes


def _draw_shelves(draw: ImageDraw.ImageDraw) -> None:
    for level in range(SHELVES):
        top = 300 + level * 420 + TIN_H
        draw.rectangle((0, top, UPRIGHT[0], top + 30), fill=BOARD)


def _draw_tin(draw: ImageDraw.ImageDraw, box: Box, colour: tuple[int, int, int]) -> None:
    x0, y0, x1, y1 = box
    draw.rectangle(box, fill=colour)
    label = tuple(min(255, c + 70) for c in colour)
    draw.rectangle((x0, y0 + 80, x1, y0 + 160), fill=label)
    draw.rectangle((x0, y0, x1, y0 + 12), fill=(190, 190, 196))


def _draw_person(
    draw: ImageDraw.ImageDraw, body: Box, head: Box, *, sideways: bool = False
) -> None:
    draw.rectangle(body, fill=CLOTHES)
    draw.ellipse(head, fill=SKIN)
    hx0, hy0, hx1, hy1 = head
    w, h = hx1 - hx0, hy1 - hy0
    if sideways:  # the face turned a quarter: eyes one above the other
        for ey in (hy0 + h * 0.3, hy0 + h * 0.7):
            draw.ellipse((hx0 + w * 0.38, ey - h * 0.06, hx0 + w * 0.46, ey + h * 0.06), fill=EYES)
        return
    for ex in (hx0 + w * 0.3, hx0 + w * 0.7):
        draw.ellipse((ex - w * 0.06, hy0 + h * 0.38, ex + w * 0.06, hy0 + h * 0.46), fill=EYES)


def _clip(box: Box) -> Box:
    x0, y0, x1, y1 = box
    return (max(0, x0), max(0, y0), min(UPRIGHT[0], x1), min(UPRIGHT[1], y1))


def _jitter(colour: tuple[int, int, int], rng: random.Random) -> tuple[int, int, int]:
    r, g, b = (max(0, min(255, c + rng.randint(-12, 12))) for c in colour)
    return (r, g, b)


def render(kind: str, seed: int = 0) -> Scene:
    if kind not in KINDS:
        raise ValueError(f"There is no scene called {kind}.")
    rng = random.Random(seed)
    colours = [rng.choice(TIN_COLOURS) for _ in range(SHELVES * PER_SHELF)]
    colours = [_jitter(col, rng) for col in colours]
    image = Image.new("RGB", UPRIGHT, WALL)
    draw = ImageDraw.Draw(image)
    tins = list(range(SHELVES * PER_SHELF))
    if kind == "one-taken":
        tins.remove(rng.randrange(len(tins)))
    elif kind == "half":
        tins = [i for i in tins if i % 2 == 0]
    elif kind in ("bare", "no-shelf", "blocked"):
        tins = []
    heads: list[Box] = []
    # Where a person stands varies with the seed, from its own generator so the shelf's colours
    # and the tin taken stay as they were.
    place = random.Random(seed * 7919 + 1)
    dx, dy = place.randint(-40, 40), place.randint(0, 40)
    if kind == "blocked":
        draw.rectangle((0, 0, *UPRIGHT), fill=(26, 26, 30))
    else:
        if kind != "no-shelf":
            _draw_shelves(draw)
        boxes = _tin_boxes()
        for i in tins:
            _draw_tin(draw, boxes[i], colours[i])
        if kind == "person":
            head = (390 + dx, dy, 690 + dx, 360 + dy)
            _draw_person(draw, (90 + dx, 360 + dy, 990 + dx, UPRIGHT[1]), head)
            heads.append(head)
        elif kind == "person-passing":
            head = (50 + abs(dx), 590 + dy, 220 + abs(dx), 800 + dy)
            _draw_person(draw, (abs(dx), 800 + dy, 260 + abs(dx), UPRIGHT[1]), head)
            heads.append(head)
        elif kind == "person-leaning":
            head = (420 + dx, 560 + dy, 680 + dx, 780 + dy)
            _draw_person(draw, (300 + dx, 780 + dy, 800 + dx, UPRIGHT[1]), head, sideways=True)
            heads.append(head)
        elif kind == "person-edge":
            head = (-140, 600 + dy, 90, 810 + dy)  # more than half out: one eye shows
            _draw_person(draw, (0, 810 + dy, 150, UPRIGHT[1]), head)
            heads.append(_clip(head))
    if kind == "dim":
        image = image.point(lambda v: int(v * 0.55))
    raw = image.rotate(-90, expand=True)
    out = io.BytesIO()
    raw.save(out, format="JPEG", quality=85)
    boxes = _tin_boxes()
    return Scene(
        kind=kind,
        upright=image,
        raw=raw,
        jpeg=out.getvalue(),
        tins=[_turned(boxes[i]) for i in tins],
        heads=[_turned(h) for h in heads],
    )
