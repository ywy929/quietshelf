"""The faces the detector misses, published unmasked, as the original's were (§7.5). The miss
rate is measured on the simulator's own labelled scenes and says nothing about real faces."""

import io
import json

import pytest
from PIL import Image
from test_pipeline_process import MASKED, RAW, VERDICT, rig

from quietshelf.pipeline.detect import SceneDetector, detect
from quietshelf.pipeline.geometry import rotate
from quietshelf.scene import render

SEEDS = range(20)


def upright_heads(kind: str, seed: int) -> list[tuple[int, int, int, int]]:
    return [(y0, 1920 - x1, y1, 1920 - x0) for (x0, y0, x1, y1) in render(kind, seed=seed).heads]


def found(kind: str, seed: int) -> int:
    raw = Image.open(io.BytesIO(render(kind, seed=seed).jpeg))
    return len(detect(SceneDetector(), rotate(raw, 270)))


@pytest.mark.parametrize(
    ("kind", "rate"),
    [("person", 0.0), ("person-passing", 0.0), ("person-leaning", 1.0), ("person-edge", 1.0)],
)
def test_the_miss_rate_on_the_simulator_s_own_scenes(kind: str, rate: float) -> None:
    missed = sum(found(kind, seed) == 0 for seed in SEEDS)
    assert missed / len(SEEDS) == rate


def test_heads_move_with_the_seed() -> None:
    assert len({upright_heads("person", seed)[0] for seed in SEEDS}) >= 10
    assert len({upright_heads("person-passing", seed)[0] for seed in SEEDS}) >= 10


@pytest.mark.parametrize("kind", ["person-leaning", "person-edge"])
def test_a_missed_face_is_published_unmasked(kind: str) -> None:
    pipeline, store, _ = rig(kind, seed=3)
    assert pipeline.handle(RAW) == "done"
    published = Image.open(io.BytesIO(store.objects[MASKED].data)).convert("RGB")
    (head,) = upright_heads(kind, 3)
    x0, y0, x1, y1 = head
    centre = published.getpixel(((x0 + x1) // 2, (y0 + y1) // 2))
    assert sum(centre) > 300  # skin, not a black box
    assert json.loads(store.objects[VERDICT].data)["masked_regions"] == 0


@pytest.mark.parametrize("kind", ["person-leaning", "person-edge"])
def test_the_true_head_box_lies_inside_the_frame(kind: str) -> None:
    for seed in SEEDS:
        for x0, y0, x1, y1 in render(kind, seed=seed).heads:
            assert 0 <= x0 < x1 <= 1920 and 0 <= y0 < y1 <= 1080
