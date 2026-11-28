import io

import pytest
from PIL import Image

from quietshelf.scene import KINDS, render

REGION_W, REGION_H = 120, 90


def owns_a_region(box: tuple[int, int, int, int]) -> bool:
    x0, y0, x1, y1 = box
    cols = [c for c in range(16) if x0 <= c * REGION_W and (c + 1) * REGION_W <= x1]
    rows = [r for r in range(12) if y0 <= r * REGION_H and (r + 1) * REGION_H <= y1]
    return bool(cols and rows)


def test_every_scene_is_a_1920_by_1080_jpeg_of_the_turned_shelf() -> None:
    for kind in KINDS:
        scene = render(kind, seed=1)
        image = Image.open(io.BytesIO(scene.jpeg))
        assert (image.format, image.size) == ("JPEG", (1920, 1080)), kind
        assert scene.upright.size == (1080, 1920)
        assert scene.raw.tobytes() == scene.upright.rotate(-90, expand=True).tobytes()


def test_the_same_seed_gives_the_same_bytes_and_another_seed_does_not() -> None:
    assert render("stocked", seed=3).jpeg == render("stocked", seed=3).jpeg
    assert render("stocked", seed=3).jpeg != render("stocked", seed=4).jpeg


@pytest.mark.parametrize(
    ("kind", "tins"), [("stocked", 20), ("one-taken", 19), ("half", 10), ("bare", 0), ("dim", 20)]
)
def test_the_shelf_has_the_tins_the_scene_says(kind: str, tins: int) -> None:
    assert len(render(kind, seed=2).tins) == tins


def test_every_tin_owns_at_least_one_whole_region_of_the_raw_frame() -> None:
    assert all(owns_a_region(t) for t in render("stocked", seed=5).tins)


@pytest.mark.parametrize(("kind", "heads"), [("person", 1), ("person-passing", 1), ("stocked", 0)])
def test_people_have_heads_whose_boxes_lie_in_the_raw_frame(kind: str, heads: int) -> None:
    scene = render(kind, seed=6)
    assert len(scene.heads) == heads
    for x0, y0, x1, y1 in scene.heads:
        assert 0 <= x0 < x1 <= 1920 and 0 <= y0 < y1 <= 1080


def test_a_head_is_sideways_in_the_raw_frame() -> None:
    (x0, y0, x1, y1) = render("person-passing", seed=6).heads[0]
    assert (x1 - x0) > (y1 - y0)  # taller than wide upright, so wider than tall once turned


def test_one_taken_takes_a_different_tin_for_a_different_seed() -> None:
    gaps = {
        tuple(sorted(set(render("stocked", seed=s).tins) - set(render("one-taken", seed=s).tins)))
        for s in range(6)
    }
    assert len(gaps) > 1


def test_an_unknown_scene_is_refused() -> None:
    with pytest.raises(ValueError):
        render("flooded")
