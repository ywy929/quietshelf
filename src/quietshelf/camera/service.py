"""The camera as a service: the simulated device ticking on real time, and a small API to wave
at it, change what it sees, write its tag and cut its power. The floor page arrives later."""

from __future__ import annotations

import logging
import os
import queue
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

log = logging.getLogger(__name__)


def device_key(private_dir: Path, public_dir: Path, device: str) -> Ed25519PrivateKey:
    """The camera's signing key, made on first start in a folder only the camera mounts. Its
    public half goes to the shared folder ingest reads, which stands in for registering a
    camera; it is checked, and written again if it no longer matches, at every start."""
    private_dir.mkdir(parents=True, exist_ok=True)
    public_dir.mkdir(parents=True, exist_ok=True)
    private = private_dir / f"{device}.key"
    if private.exists():
        loaded = serialization.load_pem_private_key(private.read_bytes(), password=None)
        if not isinstance(loaded, Ed25519PrivateKey):
            raise ValueError("The camera's key is not an Ed25519 key.")
        key = loaded
    else:
        key = Ed25519PrivateKey.generate()
        pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        fd = os.open(private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(pem)
    pub = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    public = public_dir / f"{device}.pub"
    if not public.exists() or public.read_bytes() != pub:
        public.write_bytes(pub)
    return key


class SceneBody(BaseModel):
    kind: str


class TagBody(BaseModel):
    record: str


def state_of(cam: Camera, scene: dict[str, str]) -> dict[str, Any]:
    r = cam.retained
    gauge = cam.battery.gauge()
    return {
        "device": cam.device,
        "scene": scene["kind"],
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


class Floor:
    """The camera on its own worker thread. A cycle can wait on the network for tens of seconds,
    so the API never touches the camera: it queues inputs, each stamped with the moment it
    arrived, and reads a snapshot the worker refreshes after every step."""

    def __init__(self, camera: Camera, scene: dict[str, str], every: float = 0.5) -> None:
        self.camera = camera
        self.scene = scene
        self._every = every
        self._inputs: queue.Queue[tuple[str, float, str]] = queue.Queue()
        self._snap_lock = threading.Lock()
        self._snapshot = state_of(camera, scene)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="camera", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)

    def submit(self, action: str, detail: str = "") -> None:
        self._inputs.put((action, time.time(), detail))

    def state(self) -> dict[str, Any]:
        with self._snap_lock:
            return dict(self._snapshot)

    def log(self, limit: int) -> list[dict[str, Any]]:
        return list(self.camera.log[-limit:])

    def _apply(self, action: str, at: float, detail: str) -> None:
        if action == "motion":
            self.camera.motion(at)
        elif action == "power":
            self.camera.power_cycle()
        elif action == "tag":
            self.camera.write_tag(detail)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._apply(*self._inputs.get(timeout=self._every))
            except queue.Empty:
                pass
            except Exception:
                log.exception("The camera's input failed.")
            try:
                self.camera.run_until(time.time())
            except Exception:
                log.exception("The camera's tick failed.")
            snapshot = state_of(self.camera, self.scene)
            with self._snap_lock:
                self._snapshot = snapshot


def create_app(floor: Floor) -> FastAPI:
    app = FastAPI(title="quietshelf camera")

    @app.get("/camera/state")
    def get_state() -> dict[str, Any]:
        return floor.state()

    @app.get("/camera/log")
    def get_log(limit: int = 100) -> list[dict[str, Any]]:
        return floor.log(max(1, min(limit, 1000)))

    def queued(action: str, detail: str = "") -> JSONResponse:
        floor.submit(action, detail)
        return JSONResponse({"queued": action, "state": floor.state()}, 202)

    @app.post("/camera/motion")
    def motion() -> JSONResponse:
        return queued("motion")

    @app.post("/camera/scene", response_model=None)
    def scene(body: SceneBody) -> dict[str, Any] | JSONResponse:
        if body.kind not in KINDS:
            return JSONResponse({"error": f"There is no scene called {body.kind}."}, 400)
        floor.scene["kind"] = body.kind  # read by the next capture
        return floor.state() | {"scene": body.kind}

    @app.post("/camera/tag")
    def tag(body: TagBody) -> JSONResponse:
        return queued("tag", body.record[:160])

    @app.post("/camera/power")
    def power() -> JSONResponse:
        return queued("power")

    return app
