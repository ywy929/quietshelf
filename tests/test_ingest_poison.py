"""Messages that once stopped ingest for good: each is now rejected on the record."""

import json
import threading

import paho.mqtt.client as mqtt
import psycopg
import pytest
from conftest import wait_until
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from paho.mqtt.enums import CallbackAPIVersion
from test_telemetry import body

from quietshelf.ingest.ingest import Ingest
from quietshelf.ingest.store import Store
from quietshelf.ingest.subscriber import Subscriber
from quietshelf.telemetry import sign

KEY = Ed25519PrivateKey.generate()
KEYS = {"cam-harbour-1": KEY.public_key()}
HUGE_NUMBER = ('{"n": 1' + "1" * 5000 + "}").encode()


def rows(url: str, sql: str) -> list[tuple[object, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(sql).fetchall()


class BrokenKeys(dict):  # type: ignore[type-arg]
    def get(self, device, default=None):  # type: ignore[no-untyped-def]
        raise ValueError("a public key file that is not an Ed25519 key")


@pytest.mark.db
@pytest.mark.parametrize(
    ("payload", "keys", "reason"),
    [
        (HUGE_NUMBER, KEYS, "not-json"),
        (json.dumps(sign(body(), KEY)).encode(), BrokenKeys(), "unusable"),
        (json.dumps(sign(body(firmware="qs-\ud800"), KEY)).encode(), KEYS, "invalid"),
        (json.dumps(sign(body(note="\ud800"), KEY)).encode(), KEYS, "unstorable"),
    ],
)
def test_a_message_that_once_stalled_ingest_is_rejected_on_the_record(
    database: str, payload: bytes, keys: object, reason: str
) -> None:
    with Store(database) as store:
        assert Ingest(store, keys).handle("shelf/telemetry/x", payload) is True  # type: ignore[arg-type]
    assert rows(database, "SELECT reason FROM rejected") == [(reason,)]


@pytest.mark.e2e
def test_a_poison_message_through_the_broker_does_not_stop_the_good_one_behind_it(
    database: str, broker: tuple[str, int]
) -> None:
    store = Store(database)
    ingest = Ingest(store, KEYS)
    subscriber = Subscriber(ingest, *broker, client_id="quietshelf-ingest-poison")
    stop = threading.Event()
    thread = threading.Thread(target=subscriber.run, args=(stop,), daemon=True)
    thread.start()
    try:
        assert wait_until(lambda: subscriber.subscribed, timeout_s=10)
        publisher = mqtt.Client(CallbackAPIVersion.VERSION2, client_id="e2e-poisoner")
        publisher.connect(*broker)
        publisher.loop_start()
        publisher.publish("shelf/telemetry/x", HUGE_NUMBER, qos=1).wait_for_publish(5)
        publisher.publish(
            "shelf/telemetry/cam-harbour-1", json.dumps(sign(body(), KEY)), qos=1
        ).wait_for_publish(5)
        publisher.loop_stop()
        publisher.disconnect()
        assert wait_until(
            lambda: rows(database, "SELECT count(*) FROM readings") == [(1,)], timeout_s=15
        )
        assert rows(database, "SELECT reason FROM rejected") == [("not-json",)]
    finally:
        stop.set()
        thread.join(timeout=10)
        store.close()
