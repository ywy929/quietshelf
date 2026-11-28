"""The camera as a service: the simulated device ticking on real time, and a small API to wave
at it, change what it sees, write its tag and cut its power. The floor page arrives later."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from quietshelf.camera.device import Camera
from quietshelf.scene import KINDS


def device_key(keys: Path, device: str) -> Ed25519PrivateKey:
    """The camera's signing key, made on first start. Its public half goes beside it, where
    ingest reads it: a shared folder stands in for registering a camera."""
    keys.mkdir(parents=True, exist_ok=True)
    private = keys / f"{device}.key"
    if private.exists():
        key = serialization.load_pem_private_key(private.read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError("The camera's key is not an Ed25519 key.")
        return key
    key = Ed25519PrivateKey.generate()
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    private.chmod(0o600)
    (keys / f"{device}.pub").write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    return key


class SceneBody(BaseModel):
    kind: str


class TagBody(BaseModel):
    record: str


class Floor:
    """The camera, its scene, and a lock: the tick thread and the API both touch it."""

    def __init__(self, camera: Camera, scene: dict[str, str]) -> None:
        self.camera = camera
        self.scene = scene
        self.lock = threading.Lock()

    def tick_forever(self, stop: threading.Event, every: float = 0.5) -> None:
        while not stop.is_set():
            with self.lock:
                self.camera.run_until(time.time())
            stop.wait(every)


def create_app(floor: Floor) -> FastAPI:
    app = FastAPI(title="quietshelf camera")
    cam = floor.camera

    def state() -> dict[str, Any]:
        r = cam.retained
        gauge = cam.battery.gauge()
        return {
            "device": cam.device,
            "scene": floor.scene["kind"],
            "powered": cam.powered,
            "provisioned": cam.flash_settings is not None,
            "settings": None
            if cam.flash_settings is None
            else {"cooldown_s": cam.flash_settings.cooldown_s, "tick_s": cam.flash_settings.tick_s},
            "sleep": None
            if cam.sleep is None
            else {
                "alarmAt": cam.sleep.alarm_at,
                "motion": cam.sleep.motion,
                "cooldown": cam.sleep.cooldown,
            },
            "boots": r.boots,
            "uploadFailures": r.upload_failures,
            "telemetryFailures": r.telemetry_failures,
            "framesLost": cam.frames_lost,
            "battery": None if gauge is None else {"mv": gauge[0], "pct": gauge[1]},
        }

    @app.get("/camera/state")
    def get_state() -> dict[str, Any]:
        with floor.lock:
            return state()

    @app.get("/camera/log")
    def get_log(limit: int = 100) -> list[dict[str, Any]]:
        with floor.lock:
            return cam.log[-max(1, min(limit, 1000)) :]

    @app.post("/camera/motion")
    def motion() -> dict[str, Any]:
        with floor.lock:
            cam.motion()
            return state()

    @app.post("/camera/scene", response_model=None)
    def scene(body: SceneBody) -> dict[str, Any] | JSONResponse:
        if body.kind not in KINDS:
            return JSONResponse({"error": f"There is no scene called {body.kind}."}, 400)
        with floor.lock:
            floor.scene["kind"] = body.kind
            return state()

    @app.post("/camera/tag")
    def tag(body: TagBody) -> dict[str, Any]:
        with floor.lock:
            cam.write_tag(body.record[:160])
            return state()

    @app.post("/camera/power")
    def power() -> dict[str, Any]:
        with floor.lock:
            cam.power_cycle()
            return state()

    return app
