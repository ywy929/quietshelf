"""The pipeline against a real MinIO that notifies it by webhook, as Compose runs it."""

import json
import socket
import threading
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import uvicorn
from conftest import MINIO_IMAGE, wait_until

from quietshelf.pipeline.detect import SceneDetector
from quietshelf.pipeline.process import Pipeline
from quietshelf.pipeline.service import Sweeper, create_app, set_up_bucket
from quietshelf.pipeline.store import MinioStore
from quietshelf.pipeline.vision import LocalEstimator
from quietshelf.scene import render

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.filterwarnings("ignore:datetime.datetime.utcnow:DeprecationWarning"),
]
BUCKET = "shelf-notified"
TOKEN = "pipeline-test-token"
DEVICES = {"cam-harbour-1": 270}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def notified() -> Iterator[tuple[MinioStore, Any, str]]:
    from minio import Minio
    from testcontainers.community.minio import MinioContainer

    port = free_port()
    container = (
        MinioContainer(MINIO_IMAGE)
        .with_env("MINIO_NOTIFY_WEBHOOK_ENABLE_PIPELINE", "on")
        .with_env(
            "MINIO_NOTIFY_WEBHOOK_ENDPOINT_PIPELINE", f"http://host.docker.internal:{port}/events"
        )
        .with_env("MINIO_NOTIFY_WEBHOOK_AUTH_TOKEN_PIPELINE", TOKEN)
        .with_env("MINIO_NOTIFY_WEBHOOK_QUEUE_DIR_PIPELINE", "/tmp/events")  # noqa: S108 - inside the container
        .with_kwargs(extra_hosts={"host.docker.internal": "host-gateway"})
    )
    with container:
        cfg = container.get_config()
        client = Minio(
            cfg["endpoint"],
            access_key=cfg["access_key"],
            secret_key=cfg["secret_key"],
            secure=False,
        )
        store = MinioStore(client, BUCKET)
        pipeline = Pipeline(store, DEVICES, SceneDetector(), LocalEstimator())
        app = create_app(pipeline, DEVICES, TOKEN)
        server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=port, log_level="warning"))  # noqa: S104
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        assert wait_until(lambda: server.started, timeout_s=10)
        set_up_bucket(client, BUCKET)
        yield store, app, f"http://127.0.0.1:{port}"
        server.should_exit = True
        thread.join(timeout=5)


def upload(store: MinioStore, name: str, kind: str = "person") -> str:
    key = f"quarantine/cam-harbour-1/20261129/{name}.jpg"
    store.put(
        key,
        render(kind, seed=2).jpeg,
        "image/jpeg",
        {"trigger": "motion", "captured-at": "1800000000"},
    )
    return key


def test_an_upload_is_masked_judged_and_its_raw_removed(notified: Any) -> None:
    store, app, _ = notified
    raw = upload(store, "e2e-first")
    verdict_key = raw.replace("quarantine/", "redacted/") + ".verdict.json"
    assert wait_until(lambda: store.get(verdict_key) is not None, timeout_s=30, every_s=0.5)
    assert wait_until(lambda: store.get(raw) is None, timeout_s=10, every_s=0.5)
    got = store.get(verdict_key)
    assert got is not None
    assert json.loads(got.data)["masked_regions"] == 1


def test_its_own_writes_and_a_repeated_event_are_acknowledged_and_ignored(notified: Any) -> None:
    store, app, url = notified
    counts = app.state.counts
    before = counts["ignored"]
    raw = upload(store, "e2e-second", kind="half")
    verdict_key = raw.replace("quarantine/", "redacted/") + ".verdict.json"
    assert wait_until(lambda: store.get(verdict_key) is not None, timeout_s=30, every_s=0.5)
    # The masked frame and the verdict each raised an event of their own; the filter let neither in.
    assert wait_until(lambda: counts["ignored"] >= before + 2, timeout_s=10, every_s=0.5)
    first = store.get(verdict_key)
    event = {"Records": [{"s3": {"bucket": {"name": BUCKET}, "object": {"key": raw}}}]}
    reply = httpx.post(f"{url}/events", json=event, headers={"Authorization": f"Bearer {TOKEN}"})
    assert reply.status_code == 200 and reply.json()["duplicate"] == 1
    assert store.get(verdict_key) == first


def test_an_event_without_the_token_is_refused(notified: Any) -> None:
    _, _, url = notified
    assert httpx.post(f"{url}/events", json={"Records": []}).status_code == 401


def test_quarantine_clears_itself_after_a_day(notified: Any) -> None:
    store, _, _ = notified
    rules = store.client.get_bucket_lifecycle(BUCKET).rules
    assert [(r.rule_filter.prefix, r.expiration.days) for r in rules] == [("quarantine/", 1)]


def test_the_sweep_picks_up_a_frame_whose_event_never_came(minio: Any) -> None:
    from conftest import BUCKET as PLAIN

    store = MinioStore(minio[0], PLAIN)  # this bucket sends no events at all
    key = upload(store, "e2e-lost")
    pipeline = Pipeline(store, DEVICES, SceneDetector(), LocalEstimator())
    # Other tests leave frames in this shared bucket; the sweep takes them all, this one included.
    assert Sweeper(store, pipeline, min_age_s=0).sweep_once() >= 1
    assert store.get(key) is None
    assert store.get(key.replace("quarantine/", "redacted/") + ".verdict.json") is not None
