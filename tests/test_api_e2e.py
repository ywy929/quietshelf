import json
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from conftest import BUCKET
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_telemetry import body

from quietshelf.api.bucket import MinioBucket
from quietshelf.api.readings import Readings
from quietshelf.ingest.store import Store
from quietshelf.telemetry import check, sign

pytestmark = pytest.mark.filterwarnings("ignore:datetime.datetime.utcnow:DeprecationWarning")


@pytest.mark.e2e
def test_a_signed_link_fetches_the_masked_frame_for_sixty_seconds(minio: Any) -> None:
    from minio import Minio

    client, url, container = minio
    cfg = container.get_config()
    signer = Minio(
        cfg["endpoint"],
        access_key=cfg["access_key"],
        secret_key=cfg["secret_key"],
        secure=False,
        region="us-east-1",
    )
    bucket = MinioBucket(client, signer, BUCKET)
    key = "redacted/cam-harbour-1/20261129/" + "d" * 32 + ".jpg"
    import io

    client.put_object(BUCKET, key, io.BytesIO(b"masked"), 6, content_type="image/jpeg")
    assert key in [i.key for i in bucket.listing("redacted/cam-harbour-1/")]
    link = bucket.sign(key, 60)
    assert parse_qs(urlparse(link).query)["X-Amz-Expires"] == ["60"]
    got = httpx.get(link)
    assert (got.status_code, got.content) == (200, b"masked")
    assert bucket.read(key) == b"masked"
    assert bucket.read(key + ".verdict.json") is None


@pytest.mark.db
def test_readings_come_back_latest_first(database: str) -> None:
    key = Ed25519PrivateKey.generate()
    keys = {"cam-harbour-1": key.public_key()}
    with Store(database) as store:
        for at, pct in [(1_800_000_000, 90.0), (1_800_003_600, 89.5)]:
            reading = check(sign(body(captured_at=at, battery_pct=pct), key), keys)
            store.write(reading)  # type: ignore[arg-type]
    readings = Readings(database)
    latest = readings.latest("cam-harbour-1")
    assert latest is not None and (latest["captured_at"], latest["battery_pct"]) == (
        1_800_003_600.0,
        89.5,
    )
    assert [r["captured_at"] for r in readings.since("cam-harbour-1", 1_800_000_001)] == [
        1_800_003_600.0
    ]
    assert readings.latest("cam-nobody") is None
    json.dumps(latest)  # the API returns it as it is


@pytest.mark.e2e
def test_the_bucket_lists_day_folders_and_reads_the_capture_time(minio: Any) -> None:
    import io

    client, _, _ = minio
    bucket = MinioBucket(client, client, BUCKET)
    key = "redacted/cam-folders/20261127/" + "c" * 32 + ".jpg"
    client.put_object(
        BUCKET,
        key,
        io.BytesIO(b"masked"),
        6,
        content_type="image/jpeg",
        metadata={"captured-at": "1800000000"},
    )
    assert bucket.folders("redacted/cam-folders/") == ["redacted/cam-folders/20261127/"]
    (listed,) = bucket.listing("redacted/cam-folders/20261127/")
    assert (listed.key, listed.captured_at) == (key, 1_800_000_000.0)
