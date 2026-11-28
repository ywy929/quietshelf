from datetime import UTC, datetime

import pytest

from quietshelf.camera.scheduler import (
    ALARM,
    MAX_SLEEP,
    MOTION,
    Retained,
    Sleep,
    after_blip,
    after_cycle,
    classify,
    next_tick,
)


def at(hh: int, mm: int) -> float:
    return datetime(2026, 7, 2, hh, mm, tzinfo=UTC).timestamp()


def test_no_bits_is_a_power_on_cycle() -> None:
    assert classify(0, Retained()) == ("cycle", "power")


@pytest.mark.parametrize(
    ("bits", "cooldown", "wake"),
    [
        (MOTION, False, ("cycle", "motion")),
        (ALARM, False, ("cycle", "timer")),
        (MOTION | ALARM, False, ("cycle", "motion")),
        (ALARM, True, ("blip", None)),
        (MOTION | ALARM, True, ("blip", None)),
    ],
)
def test_wake_bits_are_masked_and_a_cooldown_expiry_is_always_a_blip(
    bits: int, cooldown: bool, wake: tuple[str, str | None]
) -> None:
    assert classify(bits, Retained(cooldown_sleep=cooldown)) == wake


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (at(6, 0), at(8, 0)),  # 07:00 would be outside: wait for 08:00
        (at(7, 59), at(8, 59)),
        (at(21, 0), at(22, 0)),
        (at(21, 29), at(22, 29)),
        (at(21, 30), at(8, 0) + 86400),  # 22:30 is outside: wait for 08:00 tomorrow
        (at(22, 29), at(8, 0) + 86400),
    ],
)
def test_ticks_only_land_inside_eight_to_half_past_ten(now: float, expected: float) -> None:
    assert next_tick(now, tick_s=3600, clock_set=True, utc_offset_h=0) == expected


def test_before_the_clock_is_set_ticks_are_not_windowed() -> None:
    assert next_tick(at(23, 0), tick_s=3600, clock_set=False, utc_offset_h=0) == at(23, 0) + 3600


def test_with_the_tick_off_the_camera_still_wakes_within_a_day() -> None:
    assert next_tick(at(12, 0), tick_s=0, clock_set=True, utc_offset_h=0) == at(12, 0) + MAX_SLEEP


def test_the_window_follows_the_shops_offset() -> None:
    # 07:30 UTC is 15:30 at UTC+8: inside the window there.
    assert next_tick(at(7, 30), tick_s=3600, clock_set=True, utc_offset_h=8) == at(8, 30)


def test_after_a_cycle_that_reached_the_upload_comes_a_cooldown_without_motion() -> None:
    sleep = after_cycle(
        at(12, 0), reached_upload=True, cooldown_s=900, tick_s=3600, clock_set=True, utc_offset_h=0
    )
    assert sleep == Sleep(alarm_at=at(12, 15), motion=False, cooldown=True)


def test_a_cycle_that_failed_early_sleeps_armed_so_the_next_motion_retries() -> None:
    sleep = after_cycle(
        at(12, 0), reached_upload=False, cooldown_s=900, tick_s=3600, clock_set=True, utc_offset_h=0
    )
    assert sleep == Sleep(alarm_at=at(13, 0), motion=True, cooldown=False)


def test_demo_mode_skips_the_cooldown() -> None:
    sleep = after_cycle(
        at(12, 0), reached_upload=True, cooldown_s=0, tick_s=60, clock_set=True, utc_offset_h=0
    )
    assert sleep == Sleep(alarm_at=at(12, 1), motion=True, cooldown=False)


def test_after_a_blip_motion_and_the_next_tick_are_armed() -> None:
    assert after_blip(at(12, 15), tick_s=3600, clock_set=True, utc_offset_h=0) == Sleep(
        alarm_at=at(13, 15), motion=True, cooldown=False
    )


def test_the_boot_counter_wraps_at_14_bits_and_failures_stop_at_127() -> None:
    r = Retained(boots=16383, upload_failures=127, telemetry_failures=126)
    r = r.woke().failed_upload().failed_telemetry().failed_telemetry()
    assert (r.boots, r.upload_failures, r.telemetry_failures) == (0, 127, 127)
