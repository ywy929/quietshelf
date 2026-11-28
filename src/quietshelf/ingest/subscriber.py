"""The broker side of ingest: a persistent session, QoS 1, and acknowledgement only after a
message is stored or rejected on the record. When ingest cannot store a message, the subscriber
drops the connection without acknowledging it, and the broker sends it again on reconnection."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from quietshelf.ingest.ingest import Ingest

log = logging.getLogger(__name__)
TOPIC = "shelf/telemetry/#"
BACK_OFF = 2.0


class Subscriber:
    def __init__(
        self,
        ingest: Ingest,
        host: str,
        port: int,
        *,
        client_id: str = "quietshelf-ingest",
        ready_file: Path | None = None,
    ) -> None:
        self._ingest = ingest
        self._host = host
        self._port = port
        self._failed = False
        self._ready_file = ready_file
        self.connected = False
        self.subscribed = False
        self._client = mqtt.Client(
            CallbackAPIVersion.VERSION2,
            client_id=client_id,
            clean_session=False,
            manual_ack=True,
        )
        self._client.enable_logger(logging.getLogger("quietshelf.ingest.mqtt"))
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._client.on_subscribe = self._on_subscribe

    def _on_connect(self, client: mqtt.Client, _u: Any, _f: Any, reason: Any, _p: Any) -> None:
        if reason.is_failure:
            log.warning("The broker refused the connection: %s", reason)
            return
        client.subscribe(TOPIC, qos=1)
        self.connected = True
        log.info("Subscribed to %s.", TOPIC)

    def _on_subscribe(self, _c: mqtt.Client, _u: Any, _mid: int, codes: Any, _p: Any) -> None:
        if any(code.is_failure for code in codes):
            log.error("The broker refused the subscription: %s", codes)
            return
        self.subscribed = True
        if self._ready_file is not None:
            # Compose starts the gateway only once this exists: nothing it sends is missed.
            self._ready_file.touch()

    def _on_disconnect(self, _c: mqtt.Client, _u: Any, _f: Any, _r: Any, _p: Any) -> None:
        self.connected = False

    def _on_message(self, client: mqtt.Client, _u: Any, message: mqtt.MQTTMessage) -> None:
        if self._failed:
            return  # leave it for redelivery; the connection is about to drop
        try:
            stored = self._ingest.handle(message.topic, bytes(message.payload))
        except Exception:  # never expected; the loop must survive it
            log.exception("Ingest failed on a message; it is left for redelivery.")
            stored = False
        if stored:
            client.ack(message.mid, message.qos)
        else:
            self._failed = True

    def _connect(self, stop: threading.Event) -> bool:
        """Connects and waits up to 10 s for the broker's answer; one attempt at a time."""
        try:
            self._client.connect(self._host, self._port, keepalive=30)
        except OSError as e:
            log.warning("Broker unreachable (%s); trying again.", e)
            return False
        deadline = time.monotonic() + 10
        while not self.connected and time.monotonic() < deadline and not stop.is_set():
            if self._client.loop(timeout=0.5) != mqtt.MQTT_ERR_SUCCESS:
                return False
        return self.connected

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            if not self.connected and not self._connect(stop):
                time.sleep(BACK_OFF)
                continue
            if self._client.loop(timeout=0.5) != mqtt.MQTT_ERR_SUCCESS:
                self.connected = False
                time.sleep(BACK_OFF)
                continue
            if self._failed:
                self._client.disconnect()
                self.connected = False
                time.sleep(BACK_OFF)
                self._failed = False
        if self.connected:
            self._client.disconnect()
