"""When the camera wakes, what that wake is, and how it goes back to sleep.

A wake is one pass from the top: the reason bits say why. A timer alarm at the end of a cooldown
is a blip whatever else is set, since motion during a cooldown is ignored on purpose. Ticks only
land between 08:00 and 22:30 at the shop's local time; motion is never windowed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

ALARM = 1
MOTION = 2
MAX_SLEEP = 23 * 3600 + 59 * 60  # one alarm cannot be set a full day ahead
WINDOW = (8 * 3600, 22 * 3600 + 30 * 60)  # seconds after local midnight
BOOTS_WRAP = 1 << 14
FAILURES_MAX = 127


@dataclass(frozen=True)
class Retained:
    """What survives sleep in the two retained registers. A power cut zeroes it."""

    clock_set: bool = False
    cooldown_sleep: bool = False
    last_changed: bool = False
    boots: int = 0
    upload_failures: int = 0
    telemetry_failures: int = 0
    slept_at: float = 0.0

    def woke(self) -> Retained:
        return replace(self, boots=(self.boots + 1) % BOOTS_WRAP)

    def failed_upload(self) -> Retained:
        return replace(self, upload_failures=min(self.upload_failures + 1, FAILURES_MAX))

    def failed_telemetry(self) -> Retained:
        return replace(self, telemetry_failures=min(self.telemetry_failures + 1, FAILURES_MAX))


@dataclass(frozen=True)
class Sleep:
    alarm_at: float | None
    motion: bool
    cooldown: bool


def classify(bits: int, retained: Retained) -> tuple[str, str | None]:
    """("blip", None) or ("cycle", trigger), with trigger power, motion or timer."""
    if bits & ALARM and retained.cooldown_sleep:
        return ("blip", None)
    if bits & MOTION:
        return ("cycle", "motion")
    if bits & ALARM:
        return ("cycle", "timer")
    return ("cycle", "power")


def _in_window(t: float, utc_offset_h: float) -> bool:
    local = (t + utc_offset_h * 3600) % 86400
    return WINDOW[0] <= local < WINDOW[1]


def _next_opening(now: float, utc_offset_h: float) -> float:
    offset = utc_offset_h * 3600
    midnight = math.floor((now + offset) / 86400) * 86400 - offset
    opening = midnight + WINDOW[0]
    return opening if opening > now else opening + 86400


def next_tick(now: float, *, tick_s: int, clock_set: bool, utc_offset_h: float) -> float:
    if tick_s <= 0:
        return now + MAX_SLEEP
    t = now + tick_s
    if clock_set and not _in_window(t, utc_offset_h):
        t = _next_opening(now, utc_offset_h)
    return min(t, now + MAX_SLEEP)


def after_cycle(
    now: float,
    *,
    reached_upload: bool,
    cooldown_s: int,
    tick_s: int,
    clock_set: bool,
    utc_offset_h: float,
) -> Sleep:
    """A cycle that reached the upload cools down, worked or not; one that failed earlier sleeps
    armed, so the next motion retries at once. A cooldown of 0 is demo mode: no cooldown."""
    if reached_upload and cooldown_s > 0:
        return Sleep(alarm_at=min(now + cooldown_s, now + MAX_SLEEP), motion=False, cooldown=True)
    return after_blip(now, tick_s=tick_s, clock_set=clock_set, utc_offset_h=utc_offset_h)


def after_blip(now: float, *, tick_s: int, clock_set: bool, utc_offset_h: float) -> Sleep:
    tick = next_tick(now, tick_s=tick_s, clock_set=clock_set, utc_offset_h=utc_offset_h)
    return Sleep(alarm_at=tick, motion=True, cooldown=False)
