"""A scripted network and a controllable clock for the camera's tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from quietshelf.camera.battery import Battery
from quietshelf.camera.device import Camera, Slot
from quietshelf.scene import render
from quietshelf.settings import Settings


@dataclass
class Clock:
    t: float

    def __call__(self) -> float:
        return self.t


@dataclass
class FakeNetwork:
    ap_up: bool = True
    join_s: float = 4.0
    time_ok: bool = True
    put_failures: int = 0
    publish_failures: int = 0
    rssi: int = -61
    calls: list[str] = field(default_factory=list)
    uploads: list[dict[str, Any]] = field(default_factory=list)
    published: list[dict[str, Any]] = field(default_factory=list)

    def join(self, settings: Settings) -> float | None:
        self.calls.append("join")
        return self.join_s if self.ap_up else None

    def sync_time(self) -> bool:
        self.calls.append("time")
        return self.time_ok

    def mint(self, device: str, at: float, trigger: str, captured_at: int) -> Slot | None:
        self.calls.append("mint")
        return Slot(
            url=f"slot-{len(self.calls)}", key=f"quarantine/t/{device}/{len(self.calls)}.jpg"
        )

    def put(self, slot: Slot, jpeg: bytes) -> bool:
        self.calls.append("put")
        if self.put_failures:
            self.put_failures -= 1
            return False
        self.uploads.append({"key": slot.key, "bytes": len(jpeg)})
        return True

    def publish(self, telemetry: dict[str, Any]) -> bool:
        self.calls.append("publish")
        if self.publish_failures:
            self.publish_failures -= 1
            return False
        self.published.append(telemetry)
        return True


GOOD_TAG = "v=1\nssid=Harbour Street\npass=tins-and-loaves\nsec=psk\n"


def at(hh: int, mm: int, day: int = 2) -> float:
    return datetime(2026, 7, day, hh, mm, tzinfo=UTC).timestamp()


def make(
    start: float = 0.0, scene: str = "stocked", **net: Any
) -> tuple[Camera, FakeNetwork, Clock]:
    clock = Clock(start or at(9, 0))
    network = FakeNetwork(**net)
    current = {"kind": scene}
    camera = Camera(
        device="cam-harbour-1",
        scene=lambda: render(current["kind"], seed=1).jpeg,
        network=network,
        battery=Battery(profile="production"),
        clock=clock,
    )
    camera.scene_kind = current  # type: ignore[attr-defined]
    return camera, network, clock
