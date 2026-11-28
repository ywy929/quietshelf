"""quietshelf upload | ingest | camera | migrate. Settings come from the environment."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import threading
import time
from pathlib import Path

import uvicorn
from minio import Minio


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _stop_on_signals() -> threading.Event:
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    return stop


def _minio() -> Minio:

    return Minio(
        _env("QUIETSHELF_STORE", "minio:9000"),
        access_key=_env("QUIETSHELF_STORE_USER", "quietshelf"),
        secret_key=_env("QUIETSHELF_STORE_PASSWORD", "quietshelf-local"),
        secure=False,
    )


def upload() -> None:
    from quietshelf.upload.app import create_app
    from quietshelf.upload.signer import MinioSigner

    client = _minio()
    bucket = _env("QUIETSHELF_BUCKET", "shelf")
    for _ in range(30):
        try:
            if not client.bucket_exists(bucket):
                client.make_bucket(bucket)
            break
        except Exception:  # the store may still be starting
            time.sleep(1)
    secrets = {_env("QUIETSHELF_DEVICE", "cam-harbour-1"): _env("QUIETSHELF_DEVICE_SECRET", "")}
    public = _env("QUIETSHELF_STORE_URL", "http://minio:9000")
    uvicorn.run(
        create_app(secrets, MinioSigner(client, bucket, public)),
        host=_env("QUIETSHELF_BIND", "0.0.0.0"),  # noqa: S104
        port=8510,
        log_level="warning",
    )


def _public_keys(folder: Path) -> dict[str, object]:
    from cryptography.hazmat.primitives import serialization

    keys: dict[str, object] = {}
    for pub in folder.glob("*.pub"):
        keys[pub.stem] = serialization.load_pem_public_key(pub.read_bytes())
    return keys


class _KeyFolder(dict):  # type: ignore[type-arg]
    """Public keys read from a folder, read again when an unknown camera speaks."""

    def __init__(self, folder: Path) -> None:
        super().__init__(_public_keys(folder))
        self._folder = folder

    def get(self, device, default=None):  # type: ignore[no-untyped-def]
        if device not in self:
            self.update(_public_keys(self._folder))
        return super().get(device, default)


def ingest() -> None:
    from quietshelf.db.migrate import migrate
    from quietshelf.ingest.ingest import Ingest
    from quietshelf.ingest.store import Store
    from quietshelf.ingest.subscriber import Subscriber

    url = _env("QUIETSHELF_DATABASE_URL", "postgresql://quietshelf:quietshelf-local@db/quietshelf")
    migrate(url)
    keys = _KeyFolder(Path(_env("QUIETSHELF_KEYS", "/keys")))
    ready = os.environ.get("QUIETSHELF_READY_FILE")
    subscriber = Subscriber(
        Ingest(Store(url), keys),
        _env("QUIETSHELF_BROKER_HOST", "broker"),
        int(_env("QUIETSHELF_BROKER_PORT", "1883")),
        ready_file=Path(ready) if ready else None,
    )
    subscriber.run(_stop_on_signals())


def camera() -> None:
    from quietshelf.camera.battery import Battery
    from quietshelf.camera.device import Camera
    from quietshelf.camera.net import RealNetwork
    from quietshelf.camera.service import Floor, create_app, device_key
    from quietshelf.scene import render

    device = _env("QUIETSHELF_DEVICE", "cam-harbour-1")
    key = device_key(Path(_env("QUIETSHELF_KEYS", "/keys")), device)
    network = RealNetwork(
        device,
        _env("QUIETSHELF_DEVICE_SECRET", ""),
        _env("QUIETSHELF_UPLOAD_URL", "http://upload:8510"),
        (_env("QUIETSHELF_BROKER_HOST", "broker"), int(_env("QUIETSHELF_BROKER_PORT", "1883"))),
        key,
    )
    scene = {"kind": "stocked"}
    seed = {"n": 0}

    def frame() -> bytes:
        seed["n"] += 1
        return render(scene["kind"], seed=1).jpeg

    cam = Camera(
        device=device,
        scene=frame,
        network=network,
        battery=Battery(
            profile=_env("QUIETSHELF_POWER", "production"),
            speed=float(_env("QUIETSHELF_BATTERY_SPEED", "1")),
        ),
        clock=time.time,
        utc_offset_h=float(_env("QUIETSHELF_UTC_OFFSET_H", "0")),
    )
    floor = Floor(cam, scene)
    tag = os.environ.get("QUIETSHELF_INSTALL_TAG")
    if tag:
        cam.write_tag(tag.replace("\\n", "\n"))
    with floor.lock:
        cam.power_cycle()
    stop = threading.Event()
    threading.Thread(target=floor.tick_forever, args=(stop,), daemon=True).start()
    try:
        uvicorn.run(
            create_app(floor),
            host=_env("QUIETSHELF_BIND", "0.0.0.0"),  # noqa: S104
            port=8520,
            log_level="warning",
        )
    finally:
        stop.set()
        network.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(prog="quietshelf")
    parser.add_argument("command", choices=["upload", "ingest", "camera", "migrate"])
    command = parser.parse_args().command
    if command == "migrate":
        from quietshelf.db.migrate import migrate

        print(migrate(_env("QUIETSHELF_DATABASE_URL", "")))
    else:
        {"upload": upload, "ingest": ingest, "camera": camera}[command]()
