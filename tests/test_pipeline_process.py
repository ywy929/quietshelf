import io
import json
from dataclasses import dataclass, field
from typing import Any

import pytest
from PIL import Image

from quietshelf.pipeline import process as stage
from quietshelf.pipeline.detect import SceneDetector
from quietshelf.pipeline.process import Pipeline
from quietshelf.pipeline.store import Stored
from quietshelf.pipeline.vision import Assessment, LocalEstimator, VisionError
from quietshelf.scene import render

RAW = "quarantine/cam-harbour-1/20261129/0123abcd.jpg"
MASKED = "redacted/cam-harbour-1/20261129/0123abcd.jpg"
VERDICT = MASKED + ".verdict.json"
META = {"trigger": "motion", "captured-at": "1800000000"}


@dataclass
class RecordingStore:
    objects: dict[str, Stored] = field(default_factory=dict)
    writes: list[tuple[str, str]] = field(default_factory=list)
    fail_get: bool = False

    def get(self, key: str) -> Stored | None:
        if self.fail_get:
            raise ConnectionError("the store is unreachable")
        return self.objects.get(key)

    def put(
        self, key: str, data: bytes, content_type: str, metadata: dict[str, str] | None = None
    ) -> None:
        self.writes.append(("put", key))
        self.objects[key] = Stored(data, dict(metadata or {}), content_type)

    def copy(self, source: str, target: str) -> None:
        self.writes.append(("copy", target))
        self.objects[target] = self.objects[source]

    def delete(self, key: str) -> None:
        self.writes.append(("delete", key))
        self.objects.pop(key, None)


class SpyVision(LocalEstimator):
    def __init__(self) -> None:
        self.seen: list[bytes] = []

    def assess(self, masked_jpeg: bytes) -> Assessment:
        self.seen.append(masked_jpeg)
        return super().assess(masked_jpeg)


def rig(
    kind: str = "person", seed: int = 1, vision: Any = None
) -> tuple[Pipeline, RecordingStore, Any]:
    store = RecordingStore()
    store.objects[RAW] = Stored(render(kind, seed=seed).jpeg, dict(META), "image/jpeg")
    vision = vision or SpyVision()
    pipeline = Pipeline(
        store,
        {"cam-harbour-1": 270},
        SceneDetector(),
        vision,
        sleep=lambda s: None,
        clock=lambda: 1_800_000_030.0,
    )
    return pipeline, store, vision


def test_a_frame_is_masked_judged_and_its_raw_deleted_in_that_order() -> None:
    pipeline, store, vision = rig()
    assert pipeline.handle(RAW) == "done"
    assert store.writes == [("put", MASKED), ("put", VERDICT), ("delete", RAW)]
    assert vision.seen == [store.objects[MASKED].data]
    assert RAW not in store.objects


@pytest.mark.parametrize("where", ["get", "decode", "rotate", "detect", "mask", "encode"])
def test_a_crash_before_the_masked_upload_writes_nothing_and_keeps_the_raw(
    where: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline, store, vision = rig()

    def boom(*a: object, **k: object) -> object:
        raise RuntimeError(f"{where} failed")

    if where == "get":
        store.fail_get = True
    elif where == "decode":
        store.objects[RAW] = Stored(b"\xff\xd8 not really a jpeg", dict(META), "image/jpeg")
    else:
        monkeypatch.setattr(stage, where, boom)
    with pytest.raises(Exception):  # noqa: B017 - any failure, as long as it reaches the caller
        pipeline.handle(RAW)
    assert store.writes == []
    assert vision.seen == []
    assert RAW in store.objects


def black(image: Image.Image, box: tuple[int, int, int, int]) -> bool:
    region = image.crop(box).convert("L")
    return region.getextrema()[1] < 40  # solid black, give or take JPEG ringing


@pytest.mark.parametrize("seed", range(10))
@pytest.mark.parametrize("kind", ["person", "person-passing"])
def test_every_drawn_face_is_black_in_what_is_published(kind: str, seed: int) -> None:
    pipeline, store, _ = rig(kind, seed)
    pipeline.handle(RAW)
    published = Image.open(io.BytesIO(store.objects[MASKED].data))
    assert published.size == (1080, 1920)  # upright
    (head,) = [(y0, 1920 - x1, y1, 1920 - x0) for (x0, y0, x1, y1) in render(kind, seed=seed).heads]
    assert black(published, head)
    verdict = json.loads(store.objects[VERDICT].data)
    assert verdict["masked_regions"] == 1


def test_a_frame_with_nobody_in_it_is_published_with_nothing_masked() -> None:
    pipeline, store, _ = rig("stocked")
    pipeline.handle(RAW)
    verdict = json.loads(store.objects[VERDICT].data)
    assert (verdict["masked_regions"], verdict["state"]) == (0, "stocked")


def test_a_duplicate_delivery_finds_the_raw_gone_and_writes_nothing() -> None:
    pipeline, store, _ = rig()
    pipeline.handle(RAW)
    store.writes.clear()
    assert pipeline.handle(RAW) == "duplicate"
    assert store.writes == []


def test_a_failed_model_still_publishes_the_image_with_an_error_verdict() -> None:
    class Down:
        name = "down"

        def assess(self, masked: bytes) -> Assessment:
            raise VisionError("unavailable", retryable=True)

    pipeline, store, _ = rig("half", vision=Down())
    assert pipeline.handle(RAW) == "done"
    verdict = json.loads(store.objects[VERDICT].data)
    assert (verdict["state"], verdict["bare_pct"], verdict["confidence"], verdict["attempts"]) == (
        "error",
        None,
        0.0,
        3,
    )
    assert MASKED in store.objects and RAW not in store.objects


def test_the_verdict_says_what_and_when() -> None:
    pipeline, store, _ = rig("half")
    pipeline.handle(RAW)
    verdict = json.loads(store.objects[VERDICT].data)
    assert verdict == {
        "key": MASKED,
        "device": "cam-harbour-1",
        "captured_at": 1_800_000_000,
        "trigger": "motion",
        "state": "partial",
        "bare_pct": verdict["bare_pct"],
        "confidence": verdict["confidence"],
        "sentence": verdict["sentence"],
        "masked_regions": 0,
        "model": "local-estimator",
        "attempts": 1,
        "processed_at": "2027-01-15T08:00:30Z",
    }
    assert 21 <= verdict["bare_pct"] <= 79
    assert store.objects[MASKED].metadata == META


def poisoning_rig() -> tuple[Pipeline, RecordingStore, list[float]]:
    store = RecordingStore()
    store.objects[RAW] = Stored(b"\xff\xd8 poison", dict(META), "image/jpeg")
    clock = [1_800_000_000.0]
    pipeline = Pipeline(
        store,
        {"cam-harbour-1": 270},
        SceneDetector(),
        SpyVision(),
        sleep=lambda s: None,
        clock=lambda: clock[0],
    )
    return pipeline, store, clock


def test_five_quick_failures_do_not_poison_a_frame() -> None:
    # A store or detector fault of a few seconds must not move a frame with a face out of the
    # normal path: MinIO redelivers a failed event every few seconds.
    pipeline, store, clock = poisoning_rig()
    for _ in range(20):
        with pytest.raises(Exception):  # noqa: B017
            pipeline.handle(RAW)
        clock[0] += 3
    assert store.writes == []


def test_a_frame_that_keeps_failing_for_ten_minutes_is_moved_aside_inside_quarantine() -> None:
    pipeline, store, clock = poisoning_rig()
    for _ in range(4):
        with pytest.raises(Exception):  # noqa: B017
            pipeline.handle(RAW)
        clock[0] += 200
    assert pipeline.handle(RAW) == "poisoned"
    # Still inside quarantine: private, cleared by the same one-day rule, and five segments deep,
    # so the event filter never takes it for work.
    assert store.writes == [
        ("copy", "quarantine/poison/cam-harbour-1/20261129/0123abcd.jpg"),
        ("delete", RAW),
    ]
    assert pipeline.counts["poisoned"] == 1


def test_a_frame_too_large_to_be_a_camera_frame_is_refused_before_decoding() -> None:
    pipeline, store, _ = rig()
    big = io.BytesIO()
    Image.new("RGB", (4000, 3000), (200, 200, 200)).save(big, format="JPEG", quality=50)
    store.objects[RAW] = Stored(big.getvalue(), dict(META), "image/jpeg")
    with pytest.raises(ValueError, match="pixels"):
        pipeline.handle(RAW)
    assert store.writes == []


def test_a_name_the_filter_would_not_pass_is_refused_outright() -> None:
    pipeline, store, _ = rig()
    with pytest.raises(ValueError):
        pipeline.handle("redacted/cam-harbour-1/20261129/0123abcd.jpg")
    assert store.writes == []
