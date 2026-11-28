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

pytestmark = pytest.mark.e2e
KEY = Ed25519PrivateKey.generate()


def test_a_signed_reading_through_the_broker_is_stored_once(
    database: str, broker: tuple[str, int]
) -> None:
    store = Store(database)
    ingest = Ingest(store, {"cam-harbour-1": KEY.public_key()})
    subscriber = Subscriber(ingest, *broker, client_id="quietshelf-ingest-e2e")
    stop = threading.Event()
    thread = threading.Thread(target=subscriber.run, args=(stop,), daemon=True)
    thread.start()
    try:
        assert wait_until(lambda: subscriber.subscribed, timeout_s=10)
        publisher = mqtt.Client(CallbackAPIVersion.VERSION2, client_id="e2e-camera")
        publisher.connect(*broker)
        publisher.loop_start()
        payload = json.dumps(sign(body(), KEY))
        for _ in range(2):
            publisher.publish("shelf/telemetry/cam-harbour-1", payload, qos=1).wait_for_publish(5)
        publisher.loop_stop()
        publisher.disconnect()

        def count() -> int:
            with psycopg.connect(database) as conn:
                row = conn.execute("SELECT count(*) FROM readings").fetchone()
                return int(row[0]) if row else 0

        assert wait_until(lambda: ingest.counts["repeat"] == 1, timeout_s=10)
        assert count() == 1
    finally:
        stop.set()
        thread.join(timeout=10)
        store.close()
