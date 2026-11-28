"""The camera on the real lanes: its frame into a real bucket, its readings through a real broker
into Postgres."""

import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from conftest import BUCKET, TAG, free_port, wait_until
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from quietshelf.camera.battery import Battery
from quietshelf.camera.device import Camera
from quietshelf.camera.net import RealNetwork
from quietshelf.ingest.ingest import Ingest
from quietshelf.ingest.store import Store
from quietshelf.ingest.subscriber import Subscriber
from quietshelf.scene import render

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.filterwarnings("ignore:datetime.datetime.utcnow:DeprecationWarning"),
]


@pytest.fixture
def ingesting(database: str, broker: tuple[str, int]) -> Iterator[tuple[Ingest, Ed25519PrivateKey]]:
    key = Ed25519PrivateKey.generate()
    store = Store(database)
    ingest = Ingest(store, {"cam-harbour-1": key.public_key()})
    subscriber = Subscriber(ingest, *broker, client_id="quietshelf-ingest-lanes")
    stop = threading.Event()
    thread = threading.Thread(target=subscriber.run, args=(stop,), daemon=True)
    thread.start()
    assert wait_until(lambda: subscriber.subscribed, timeout_s=10)
    yield ingest, key
    stop.set()
    thread.join(timeout=10)
    store.close()


def camera(network: RealNetwork) -> Camera:
    cam = Camera(
        device="cam-harbour-1",
        scene=lambda: render("stocked", seed=1).jpeg,
        network=network,
        battery=Battery(),
        clock=time.time,
    )
    cam.write_tag(TAG)
    return cam


def readings(url: str) -> int:
    with psycopg.connect(url) as conn:
        row = conn.execute("SELECT count(*) FROM readings").fetchone()
        return int(row[0]) if row else 0


def test_a_power_on_puts_a_frame_in_quarantine_and_a_reading_in_the_store(
    minio: Any,
    upload_url: str,
    ingesting: tuple[Ingest, Ed25519PrivateKey],
    database: str,
    broker: tuple[str, int],
) -> None:
    _, key = ingesting
    network = RealNetwork("cam-harbour-1", "s3cret", upload_url, broker, key)
    try:
        cam = camera(network)
        cam.power_cycle()
        uploaded = [e["key"] for e in cam.log if e["event"] == "uploaded"]
        assert len(uploaded) == 1 and uploaded[0].startswith("quarantine/cam-harbour-1/")
        stat = minio[0].stat_object(BUCKET, uploaded[0])
        assert stat.metadata["x-amz-meta-trigger"] == "power"
        assert wait_until(lambda: readings(database) == 1, timeout_s=10)
    finally:
        network.close()


def test_with_the_broker_down_the_frame_still_arrives_and_the_failure_is_counted(
    minio: Any, upload_url: str, database: str, tmp_path: Path
) -> None:
    network = RealNetwork(
        "cam-harbour-1",
        "s3cret",
        upload_url,
        ("127.0.0.1", free_port()),
        Ed25519PrivateKey.generate(),
        publish_wait_s=0.2,
    )
    try:
        cam = camera(network)
        cam.power_cycle()
        assert [e for e in cam.log if e["event"] == "uploaded"]
        assert cam.retained.telemetry_failures == 1
    finally:
        network.close()
