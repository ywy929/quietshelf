"""Faults on the real lanes: drift past the upload window, and a lost upload reply."""

import time
from typing import Any

import pytest
from conftest import BUCKET, TAG

from quietshelf.camera.battery import Battery
from quietshelf.camera.device import Camera
from quietshelf.camera.net import RealNetwork
from quietshelf.pipeline.detect import SceneDetector
from quietshelf.pipeline.process import Pipeline
from quietshelf.pipeline.store import MinioStore
from quietshelf.pipeline.vision import LocalEstimator
from quietshelf.scene import render

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.filterwarnings("ignore:datetime.datetime.utcnow:DeprecationWarning"),
]


class Clock:
    def __init__(self) -> None:
        self.t = time.time()

    def __call__(self) -> float:
        return self.t


def camera(upload: str, clock: Clock, broker: tuple[str, int]) -> tuple[Camera, RealNetwork]:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    network = RealNetwork(
        "cam-harbour-1",
        "s3cret",
        upload,
        broker,
        Ed25519PrivateKey.generate(),
    )
    cam = Camera(
        device="cam-harbour-1",
        scene=lambda: render("stocked", seed=1).jpeg,
        network=network,
        battery=Battery(),
        clock=clock,
    )
    cam.write_tag(TAG)
    return cam, network


def uploads(cam: Camera) -> int:
    return sum(1 for e in cam.log if e["event"] == "uploaded")


def test_drift_past_five_minutes_loses_frames_until_a_power_cycle(
    minio: Any, upload_url: str, broker: tuple[str, int]
) -> None:
    clock = Clock()
    cam, network = camera(upload_url, clock, broker)
    try:
        cam.power_cycle()
        clock.t += 30
        cam.motion()
        assert uploads(cam) == 2
        cam.drift(per_sleep_s=0, jump_s=310)
        clock.t += 30
        cam.motion()
        assert uploads(cam) == 2 and cam.retained.upload_failures == 1 and cam.frames_lost == 1
        clock.t += 30
        cam.power_cycle()  # the clock is set again
        assert uploads(cam) == 3
    finally:
        network.close()


def test_a_lost_reply_stores_one_capture_twice_and_both_are_masked(
    minio: Any, upload_url: str, broker: tuple[str, int]
) -> None:
    client = minio[0]
    store = MinioStore(client, BUCKET)
    before = {k for k, _ in store.waiting()}
    clock = Clock()
    cam, network = camera(upload_url, clock, broker)
    try:
        cam.power_cycle()
        network.set_fault("lost-reply", True)
        clock.t += 30
        cam.motion()
    finally:
        network.close()
    new = sorted({k for k, _ in store.waiting()} - before)
    assert len(new) == 3  # the power-on frame, then the motion frame twice
    pipeline = Pipeline(store, {"cam-harbour-1": 270}, SceneDetector(), LocalEstimator())
    assert [pipeline.handle(k) for k in new] == ["done", "done", "done"]
    assert all(store.get(k.replace("quarantine/", "redacted/") + ".verdict.json") for k in new)
