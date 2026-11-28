import json

import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_telemetry import body

from quietshelf.ingest.ingest import Ingest
from quietshelf.ingest.store import Store
from quietshelf.telemetry import sign

pytestmark = pytest.mark.db
KEY = Ed25519PrivateKey.generate()
KEYS = {"cam-harbour-1": KEY.public_key()}


def rows(url: str, sql: str) -> list[tuple[object, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(sql).fetchall()


def test_a_reading_is_stored_once_however_often_it_arrives(database: str) -> None:
    with Store(database) as store:
        ingest = Ingest(store, KEYS)
        payload = json.dumps(sign(body(), KEY)).encode()
        assert ingest.handle("shelf/telemetry/cam-harbour-1", payload) is True
        assert ingest.handle("shelf/telemetry/cam-harbour-1", payload) is True
    assert rows(database, "SELECT count(*), max(regions), max(battery_mv) FROM readings") == [
        (1, 4, 4150)
    ]
    assert ingest.counts == {"stored": 1, "repeat": 1}


def test_a_reading_with_extra_fields_keeps_them(database: str) -> None:
    with Store(database) as store:
        Ingest(store, KEYS).handle("t", json.dumps(sign(body(lux=310), KEY)).encode())
    assert rows(database, "SELECT extra->>'lux' FROM readings") == [("310",)]


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        (b"{not json", "not-json"),
        (json.dumps({"device": "cam-harbour-1"}).encode(), "unsigned"),
        (json.dumps(sign(body(), Ed25519PrivateKey.generate())).encode(), "bad-signature"),
        (json.dumps(sign(body(rssi=20), KEY)).encode(), "invalid"),
    ],
)
def test_what_cannot_be_used_is_rejected_on_the_record(
    database: str, payload: bytes, reason: str
) -> None:
    with Store(database) as store:
        assert Ingest(store, KEYS).handle("shelf/telemetry/cam-harbour-1", payload) is True
    assert rows(database, "SELECT reason FROM rejected") == [(reason,)]
    assert rows(database, "SELECT count(*) FROM readings") == [(0,)]
