"""The camera's real network: a slot from the upload service, the frame posted straight into the
bucket with the signed form, and signed readings published to the broker.

Joining Wi-Fi and fetching the time are simulated (an access point that is up or down, a join
time, time servers that answer or not); everything after that is real traffic.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from typing import Any

import httpx
import paho.mqtt.client as mqtt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from paho.mqtt.enums import CallbackAPIVersion

from quietshelf.camera.device import Slot
from quietshelf.settings import Settings
from quietshelf.telemetry import sign


class RealNetwork:
    def __init__(
        self,
        device: str,
        secret: str,
        upload_url: str,
        broker: tuple[str, int],
        key: Ed25519PrivateKey,
        *,
        publish_wait_s: float = 5.0,
    ) -> None:
        self.device = device
        self._secret = secret.strip().encode()
        self._upload = upload_url.rstrip("/")
        self._key = key
        self._wait = publish_wait_s
        self.ap_up = True
        self.join_s = 4.0
        self.time_ok = True
        self.rssi = -61
        self._http = httpx.Client(timeout=5.0)
        self._mqtt = mqtt.Client(CallbackAPIVersion.VERSION2, client_id=f"camera-{device}")
        self._mqtt.reconnect_delay_set(1, 10)
        self._mqtt.connect_async(*broker, keepalive=30)
        self._mqtt.loop_start()

    def close(self) -> None:
        self._mqtt.loop_stop()
        self._mqtt.disconnect()
        self._http.close()

    def join(self, settings: Settings) -> float | None:
        return self.join_s if self.ap_up else None

    def sync_time(self) -> bool:
        return self.time_ok

    def mint(self, device: str, at: float, trigger: str, captured_at: int) -> Slot | None:
        t, nonce = str(int(at)), uuid.uuid4().hex
        message = f"{device}\n{t}\n{nonce}\nimage/jpeg".encode()
        headers = {
            "X-Device": device,
            "X-Time": t,
            "X-Nonce": nonce,
            "X-Signature": hmac.new(self._secret, message, hashlib.sha256).hexdigest(),
        }
        body = {"content_type": "image/jpeg", "trigger": trigger, "captured_at": str(captured_at)}
        try:
            reply = self._http.post(f"{self._upload}/v1/slots", json=body, headers=headers)
        except httpx.HTTPError:
            return None
        if reply.status_code != 200:
            return None
        got: dict[str, Any] = reply.json()
        return Slot(url=got["url"], key=got["key"], fields=tuple(got["fields"].items()))

    def put(self, slot: Slot, jpeg: bytes) -> bool:
        try:
            reply = self._http.post(
                slot.url, data=dict(slot.fields), files={"file": ("frame.jpg", jpeg, "image/jpeg")}
            )
        except httpx.HTTPError:
            return False
        return reply.status_code in (200, 201, 204)

    def publish(self, telemetry: dict[str, Any]) -> bool:
        # The camera's own retry waits are only accounted, not slept, so wait here, up to the
        # limit, for a connection that is still being made.
        deadline = time.monotonic() + self._wait
        while not self._mqtt.is_connected() and time.monotonic() < deadline:
            time.sleep(0.05)
        if not self._mqtt.is_connected():
            return False
        try:
            info = self._mqtt.publish(
                f"shelf/telemetry/{self.device}", json.dumps(sign(telemetry, self._key)), qos=1
            )
            info.wait_for_publish(timeout=self._wait)
            return info.is_published()
        except (RuntimeError, ValueError):
            return False
