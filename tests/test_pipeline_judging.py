import io

import pytest
from PIL import Image

from quietshelf.pipeline.detect import SceneDetector, detect
from quietshelf.pipeline.geometry import Box, rotate
from quietshelf.pipeline.vision import Assessment, LocalEstimator, VisionError, judge, state_for
from quietshelf.scene import render

DETECTOR = SceneDetector()


def upright(kind: str, seed: int) -> tuple[Image.Image, list[Box]]:
    """The frame as the pipeline sees it after turning it upright, and the true heads there."""
    scene = render(kind, seed=seed)
    raw = Image.open(io.BytesIO(scene.jpeg))
    heads = [(y0, 1920 - x1, y1, 1920 - x0) for (x0, y0, x1, y1) in scene.heads]
    return rotate(raw, 270), heads


def overlap(a: Box, b: Box) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix * iy
    return ix * iy / union


@pytest.mark.parametrize("seed", range(10))
@pytest.mark.parametrize("kind", ["person", "person-passing"])
def test_every_drawn_head_is_found_where_it_is(kind: str, seed: int) -> None:
    image, heads = upright(kind, seed)
    found = detect(DETECTOR, image)
    assert len(found) == len(heads) == 1
    assert overlap(found[0], heads[0]) >= 0.8


@pytest.mark.parametrize("kind", ["stocked", "half", "bare", "dim", "no-shelf", "blocked"])
def test_a_shelf_with_nobody_in_front_has_no_faces(kind: str) -> None:
    image, _ = upright(kind, 3)
    assert detect(DETECTOR, image) == []


@pytest.mark.parametrize("kind", ["person", "person-passing"])
def test_the_sideways_raw_frame_hides_every_face_until_it_is_turned(kind: str) -> None:
    # The mount lays people on their side; a detector that knows upright faces finds none of
    # them in the raw frame. That is why the pipeline exists (§8.3).
    raw = Image.open(io.BytesIO(render(kind, seed=1).jpeg))
    assert detect(DETECTOR, raw) == []
    assert detect(DETECTOR, rotate(raw, 180)) == []
    assert len(detect(DETECTOR, rotate(raw, 270))) == 1


def masked_jpeg(kind: str, seed: int = 1) -> bytes:
    image, _ = upright(kind, seed)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=90)
    return out.getvalue()


@pytest.mark.parametrize(
    ("kind", "state"),
    [("stocked", "stocked"), ("one-taken", "stocked"), ("half", "partial"), ("bare", "empty")],
)
def test_the_local_estimator_reads_the_shelf(kind: str, state: str) -> None:
    for seed in range(5):
        a = LocalEstimator().assess(masked_jpeg(kind, seed))
        assert state_for(a.bare_pct)[0] == state, (kind, seed, a.bare_pct)
        assert 0.8 <= a.confidence <= 0.9


def test_with_no_shelf_in_view_it_reads_bare_with_little_confidence() -> None:
    a = LocalEstimator().assess(masked_jpeg("no-shelf"))
    assert (a.bare_pct, a.confidence) == (100.0, 0.2)
    assert "shelf" in a.sentence


@pytest.mark.parametrize(
    ("pct", "state", "rounded"),
    [
        (20.0, "stocked", 20),
        (20.49, "stocked", 20),
        (20.5, "partial", 21),
        (79.0, "partial", 79),
        (79.5, "empty", 80),
        (-4.0, "stocked", 0),
        (130.0, "empty", 100),
    ],
)
def test_the_state_comes_from_fixed_lines_not_the_model(
    pct: float, state: str, rounded: int
) -> None:
    assert state_for(pct) == (state, rounded)


class Flaky:
    name = "flaky"

    def __init__(self, failures: list[Exception]) -> None:
        self.failures = failures
        self.seen: list[bytes] = []

    def assess(self, masked: bytes) -> Assessment:
        self.seen.append(masked)
        if self.failures:
            raise self.failures.pop(0)
        return Assessment(55.0, 0.7, "Half the shelf is bare.")


def test_two_failures_then_an_answer_take_three_tries_and_waits_of_1_and_2() -> None:
    waits: list[float] = []
    v = judge(Flaky([VisionError("busy", retryable=True)] * 2), b"jpeg", sleep=waits.append)
    assert (v.state, v.bare_pct, v.attempts, waits) == ("partial", 55, 3, [1, 2])


def test_three_failures_give_an_error_verdict_never_an_exception() -> None:
    waits: list[float] = []
    v = judge(Flaky([VisionError("busy", retryable=True)] * 3), b"jpeg", sleep=waits.append)
    assert (v.state, v.bare_pct, v.confidence, v.attempts, waits) == ("error", None, 0.0, 3, [1, 2])


@pytest.mark.parametrize("failure", [VisionError("refused", retryable=False), ValueError("a bug")])
def test_a_failure_not_worth_retrying_gives_up_at_once(failure: Exception) -> None:
    waits: list[float] = []
    v = judge(Flaky([failure]), b"jpeg", sleep=waits.append)
    assert (v.state, v.attempts, waits) == ("error", 1, [])


def test_a_percentage_that_is_not_a_number_is_a_failure() -> None:
    class Odd:
        name = "odd"

        def assess(self, masked: bytes) -> Assessment:
            return Assessment(float("nan"), 0.5, "?")

    assert judge(Odd(), b"jpeg", sleep=lambda s: None).state == "error"


def test_a_person_hiding_the_shelf_is_read_with_little_confidence_and_says_so() -> None:
    a = LocalEstimator().assess(masked_jpeg("person"))
    assert a.confidence < 0.3
    assert "hidden" in a.sentence


def test_a_dim_frame_hides_the_shelf_edge_and_reads_as_no_shelf() -> None:
    # A known limit, pinned: the estimator matches the shop's own colours, and at 55% light the
    # shelf boards no longer match. The change check flags the frame as changed everywhere.
    a = LocalEstimator().assess(masked_jpeg("dim"))
    assert (a.bare_pct, a.confidence) == (100.0, 0.2)
