"""The simulated camera: one pass from the top on every wake, then sleep, as the firmware does.

Capture and the change check come before any network, so a failed join never costs the frame's
readings or, at power-on, the baseline. Every failure ends in sleep; a frame that cannot be sent
is lost and counted.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Protocol

from quietshelf.camera.battery import Battery
from quietshelf.camera.scheduler import (
    ALARM,
    MOTION,
    Retained,
    Sleep,
    after_blip,
    after_cycle,
    classify,
)
from quietshelf.change import Signature, compare, signature
from quietshelf.settings import RecordRefused, Settings, parse_record

FIRMWARE = "qs-1.0"
LOCAL_S = 1.0 + 0.244 + 1.5 + 0.2  # boot, first frame, exposure settling, change check
BLIP_S = 0.3
JOIN_TIMEOUT_S = 30.0
TIME_TIMEOUT_S = 20.0
WAITS_S = (2, 4, 8, 16)  # between the five attempts
# What each network call costs on the device, which opens a fresh TLS session every time: the
# signed request, the frame sent in 4 KB pieces, and the broker's connect and publish. With a
# 4 s join they put a good cycle's network phase inside the measured 10–60 s.
MINT_S, PUT_S, PUBLISH_S = 2.0, 3.5, 2.0
MIN_FRAME_BYTES = 1000


def whole_jpeg(frame: bytes) -> bool:
    """What the firmware took as a valid frame: over 1,000 bytes, with both JPEG markers."""
    return len(frame) > MIN_FRAME_BYTES and frame[:2] == b"\xff\xd8" and frame[-2:] == b"\xff\xd9"


@dataclass(frozen=True)
class Slot:
    url: str
    key: str
    fields: tuple[tuple[str, str], ...] = ()  # the signed form, sent ahead of the file


class Network(Protocol):
    rssi: int

    def join(self, settings: Settings) -> float | None: ...
    def sync_time(self) -> bool: ...
    def mint(self, device: str, at: float, trigger: str, captured_at: int) -> Slot | None: ...
    def put(self, slot: Slot, jpeg: bytes) -> bool: ...
    def publish(self, telemetry: dict[str, Any]) -> bool: ...


class Camera:
    def __init__(
        self,
        *,
        device: str,
        scene: Callable[[], bytes],
        network: Network,
        battery: Battery,
        clock: Callable[[], float],
        utc_offset_h: float = 0.0,
        drift_per_sleep: float = 0.0,
    ) -> None:
        self.device = device
        self.scene = scene
        self.network = network
        self.battery = battery
        self.clock = clock
        self.utc_offset_h = utc_offset_h
        self.drift_per_sleep = drift_per_sleep
        self.tag: str | None = None
        self.flash_settings: Settings | None = None
        self.flash_baseline: Signature | None = None
        self.retained = Retained()
        self.sleep: Sleep | None = None
        self.powered = False
        self.log: list[dict[str, Any]] = []
        self.frames_lost = 0
        self.wakes_since_power = 0
        self.clock_offset = 0.0  # the device's clock minus true time

    # What a person does to it -------------------------------------------------------------

    def write_tag(self, record: str) -> None:
        self.tag = record

    def power_cycle(self) -> None:
        """A true power cut: the retained registers are lost, flash and the tag are not."""
        self.retained = Retained()
        self.sleep = None
        self.powered = True
        self.wakes_since_power = 0
        self.clock_offset = 0.0
        self._wake(0, self.clock())

    def drift(self, *, per_sleep_s: float, jump_s: float = 0.0) -> None:
        """The device clock loses `per_sleep_s` at every sleep from now on, and moves `jump_s`
        at once. Only a power cycle sets it right again (§11.6)."""
        self.drift_per_sleep = per_sleep_s
        self.clock_offset += jump_s

    def motion(self, at: float | None = None) -> None:
        """The sensor's line goes high, now or at the moment given (an input queued while the
        camera was busy keeps the moment it happened)."""
        now = self.clock() if at is None else at
        self._fire_alarms(now, inclusive=False)
        if not self.powered or self.sleep is None:
            return
        if now < self.retained.slept_at:
            # Still awake (or a clock gone backwards): the sensor's line is not a wake source
            # until the chip is asleep again.
            self._note(now, "motion-ignored")
            return
        if self.sleep.alarm_at is not None and self.sleep.alarm_at == now:
            # Both at once: the scheduler masks the bits, so a cooldown's end is still a blip.
            self._wake(ALARM | MOTION, now)
        elif self.sleep.motion:
            self._wake(MOTION, now)

    def run_until(self, t: float) -> None:
        """Lets every alarm due by `t` fire, in order."""
        self._fire_alarms(t, inclusive=True)

    def _fire_alarms(self, t: float, *, inclusive: bool) -> None:
        while (
            self.sleep is not None
            and self.sleep.alarm_at is not None
            and (self.sleep.alarm_at < t or (inclusive and self.sleep.alarm_at == t))
        ):
            self._wake(ALARM, self.sleep.alarm_at)

    # One pass -----------------------------------------------------------------------------

    def _note(self, at: float, event: str, **detail: Any) -> None:
        self.log.append({"t": round(at, 3), "event": event, **detail})

    def _go_to_sleep(self, sleep: Sleep, at: float) -> None:
        self.retained = replace(self.retained, cooldown_sleep=sleep.cooldown, slept_at=at)
        self.clock_offset -= self.drift_per_sleep
        self.sleep = sleep
        self._note(
            at, "sleep", alarm_at=sleep.alarm_at, motion=sleep.motion, cooldown=sleep.cooldown
        )

    def _schedule(self, settings: Settings | None, at: float, *, reached_upload: bool) -> Sleep:
        cooldown = settings.cooldown_s if settings else 0
        tick = settings.tick_s if settings else 0
        return after_cycle(
            at,
            reached_upload=reached_upload,
            cooldown_s=cooldown,
            tick_s=tick,
            clock_set=self.retained.clock_set,
            utc_offset_h=self.utc_offset_h,
        )

    def _wake(self, bits: int, now: float) -> None:
        if self.retained.slept_at:
            self.battery.asleep(now - self.retained.slept_at)
        self.retained = self.retained.woke()
        self.wakes_since_power += 1
        kind, trigger = classify(bits, self.retained)
        if kind == "blip":
            self.battery.awake_local(BLIP_S)
            self._note(now, "blip")
            settings = self.flash_settings
            self._go_to_sleep(
                after_blip(
                    now + BLIP_S,
                    tick_s=settings.tick_s if settings else 0,
                    clock_set=self.retained.clock_set,
                    utc_offset_h=self.utc_offset_h,
                ),
                now + BLIP_S,
            )
            return
        assert trigger is not None  # noqa: S101 - a cycle always has one
        self._cycle(trigger, now)

    def _provision(self, now: float) -> None:
        if self.tag is None:
            return
        try:
            self.flash_settings = parse_record(self.tag)
        except RecordRefused as e:
            self._note(now, "tag-refused", reason=str(e))
            return
        self.tag = None  # wiped once the record is cached
        self._note(now, "provisioned", ssid=self.flash_settings.ssid)

    def _cycle(self, trigger: str, now: float) -> None:
        if trigger == "power":
            self._provision(now)
        settings = self.flash_settings
        if settings is None:
            self._note(now, "unprovisioned")
            self._go_to_sleep(Sleep(alarm_at=None, motion=True, cooldown=False), now + BLIP_S)
            return
        jpeg = self.scene()
        self._note(now, "captured", trigger=trigger, bytes=len(jpeg))
        if not whole_jpeg(jpeg):
            self.battery.awake_local(LOCAL_S)
            self.retained = self.retained.failed_upload()
            self.frames_lost += 1
            self._note(now + LOCAL_S, "cycle-failed", reason="capture")
            self._go_to_sleep(
                self._schedule(settings, now + LOCAL_S, reached_upload=False), now + LOCAL_S
            )
            return
        sig = signature(jpeg)
        if trigger == "power" and sig is not None:
            self.flash_baseline = sig  # written at power-on only
            self._note(now, "baseline")
        reading = (
            compare(sig, self.flash_baseline, last_changed=self.retained.last_changed)
            if sig is not None and self.flash_baseline is not None
            else None
        )
        if reading is not None:
            self.retained = replace(self.retained, last_changed=reading.changed)
        self._note(now, "checked", changed=reading.changed if reading else None)
        self.battery.awake_local(LOCAL_S)
        captured_at = int(now + self.clock_offset)
        t = now + LOCAL_S
        net = 0.0

        def fail_early(reason: str) -> None:
            self.retained = self.retained.failed_upload()
            self.frames_lost += 1
            self.battery.awake_network(net)
            self._note(t + net, "cycle-failed", reason=reason)
            self._go_to_sleep(self._schedule(settings, t + net, reached_upload=False), t + net)

        joined = self.network.join(settings)
        if joined is None:
            net += JOIN_TIMEOUT_S
            fail_early("wifi")
            return
        net += joined
        self._note(t + net, "joined", join_ms=int(joined * 1000))
        if not self.retained.clock_set:
            if not self.network.sync_time():
                net += TIME_TIMEOUT_S
                fail_early("time")
                return
            net += 1.0
            self.clock_offset = 0.0
            self.retained = replace(self.retained, clock_set=True)
        uploaded, retries = False, 0
        for attempt in range(len(WAITS_S) + 1):
            # Signed with what the camera's clock reads as the request goes out. The waits inside
            # a cycle are accounted, not slept, so adding them would push the signed time ahead
            # of a server whose clock has not moved, and a slow clock would pass the window.
            slot = self.network.mint(
                self.device, self.clock() + self.clock_offset, trigger, captured_at
            )
            net += MINT_S
            if slot is not None:
                net += PUT_S
            if slot is not None and self.network.put(slot, jpeg):
                uploaded = True
                self._note(t + net, "uploaded", key=slot.key)
                break
            if attempt < len(WAITS_S):
                retries += 1
                net += WAITS_S[attempt]
                self._note(t + net, "upload-retry", wait_s=WAITS_S[attempt])
        if not uploaded:
            self.retained = self.retained.failed_upload()
            self.frames_lost += 1
            self._note(t + net, "upload-failed")
        else:
            telemetry = self._telemetry(
                trigger, captured_at, settings, reading, joined, net, retries
            )
            sent = False
            for attempt in range(len(WAITS_S) + 1):
                net += PUBLISH_S
                if self.network.publish(telemetry):
                    sent = True
                    break
                if attempt < len(WAITS_S):
                    net += WAITS_S[attempt]
            if not sent:
                self.retained = self.retained.failed_telemetry()
                self._note(t + net, "telemetry-failed")
        self.battery.awake_network(net)
        self._go_to_sleep(self._schedule(settings, t + net, reached_upload=True), t + net)

    def _telemetry(
        self,
        trigger: str,
        captured_at: int,
        settings: Settings,
        reading: Any,
        joined: float,
        net: float,
        retries: int,
    ) -> dict[str, Any]:
        telemetry: dict[str, Any] = {
            "device": self.device,
            "firmware": FIRMWARE,
            "trigger": trigger,
            "captured_at": captured_at,
            "boots": self.retained.boots,
            "awake_ms": int((LOCAL_S + net) * 1000),
            "join_ms": int(joined * 1000),
            "cooldown_s": settings.cooldown_s,
            "tick_s": settings.tick_s,
            "rssi": self.network.rssi,
            "retries": retries,
            "upload_failures": self.retained.upload_failures,
            "telemetry_failures": self.retained.telemetry_failures,
        }
        gauge = self.battery.gauge()
        if gauge is not None:
            telemetry["battery_mv"], telemetry["battery_pct"] = gauge
        if reading is not None:
            telemetry |= {
                "changed": reading.changed,
                "regions": reading.regions,
                "occluded": reading.occluded,
                "baseline_age": self.wakes_since_power,
                "strongest": reading.strongest,
                "strongest_region": reading.strongest_region,
                "flip": reading.flip,
            }
        return telemetry
