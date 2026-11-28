"""Turning the frame upright and covering faces (§7.4). Masks are solid: blur can be undone."""

from __future__ import annotations

import math

from PIL import Image, ImageDraw

Box = tuple[int, int, int, int]
GROW = 1.75
LIFT = 0.15  # of the grown height, for hair and hats


def rotate(image: Image.Image, clockwise: int) -> Image.Image:
    return image.rotate(-clockwise, expand=True) if clockwise % 360 else image.copy()


def mask_box(face: Box, size: tuple[int, int]) -> Box:
    """The face's box grown about its centre, lifted, rounded outwards and clamped."""
    x0, y0, x1, y1 = face
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w, h = (x1 - x0) * GROW, (y1 - y0) * GROW
    cy -= h * LIFT
    width, height = size
    return (
        max(0, math.floor(cx - w / 2)),
        max(0, math.floor(cy - h / 2)),
        min(width, math.ceil(cx + w / 2)),
        min(height, math.ceil(cy + h / 2)),
    )


def mask(image: Image.Image, faces: list[Box]) -> tuple[Image.Image, list[Box]]:
    out = image.copy()
    draw = ImageDraw.Draw(out)
    boxes = [mask_box(face, image.size) for face in faces]
    for x0, y0, x1, y1 in boxes:
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=(0, 0, 0))
    return out, boxes
