from camera_rig import GOOD_TAG, at, make

from quietshelf.camera.scheduler import Sleep


def powered(**net):  # type: ignore[no-untyped-def]
    camera, network, clock = make(**net)
    camera.write_tag(GOOD_TAG)
    camera.power_cycle()
    return camera, network, clock


def test_power_on_with_a_good_tag_saves_it_wipes_it_and_takes_a_baseline_frame() -> None:
    camera, network, _ = powered()
    assert camera.flash_settings is not None and camera.flash_settings.ssid == "Harbour Street"
    assert camera.tag is None
    assert camera.flash_baseline is not None
    assert [u["key"].startswith("quarantine/") for u in network.uploads] == [True]
    (telemetry,) = network.published
    assert telemetry["trigger"] == "power"
    assert (telemetry["cooldown_s"], telemetry["tick_s"]) == (900, 3600)


def test_a_refused_tag_keeps_the_flash_copy() -> None:
    camera, network, _ = powered()
    camera.write_tag("v=9\nssid=x\nsec=open\n")
    camera.power_cycle()
    assert camera.flash_settings is not None and camera.flash_settings.ssid == "Harbour Street"
    assert camera.tag is not None  # not wiped: it was not taken


def test_with_no_settings_anywhere_the_camera_says_so_and_sleeps_on_motion_only() -> None:
    camera, network, _ = make()
    camera.power_cycle()
    assert network.calls == []
    assert camera.sleep == Sleep(alarm_at=None, motion=True, cooldown=False)
    assert "unprovisioned" in [e["event"] for e in camera.log]


def test_the_baseline_is_written_once_at_power_on_only() -> None:
    camera, _, clock = powered()
    first = camera.flash_baseline
    camera.scene_kind["kind"] = "half"  # type: ignore[attr-defined]
    clock.t += 1000
    camera.run_until(clock.t)
    camera.motion()
    assert camera.flash_baseline == first


def test_the_frame_is_captured_and_checked_before_any_network() -> None:
    camera, network, _ = powered()
    events = [e["event"] for e in camera.log]
    assert events.index("captured") < events.index("joined")
    assert events.index("checked") < events.index("joined")


def test_with_the_access_point_down_the_frame_is_lost_and_motion_retries_at_once() -> None:
    camera, network, clock = powered(ap_up=False)
    assert network.uploads == []
    assert camera.retained.upload_failures == 1
    assert camera.sleep is not None and camera.sleep.motion and not camera.sleep.cooldown
    assert camera.frames_lost == 1
    clock.t += 40  # once the 30 s join timeout has ended the cycle
    network.ap_up = True
    camera.motion()
    assert len(network.uploads) == 1


def test_time_servers_down_fail_the_first_cycle_though_the_frame_was_captured() -> None:
    camera, network, _ = powered(time_ok=False)
    assert "captured" in [e["event"] for e in camera.log]
    assert network.uploads == [] and camera.retained.upload_failures == 1


def test_uploads_are_retried_with_a_fresh_slot_after_2_4_and_8_seconds() -> None:
    camera, network, _ = powered(put_failures=3)
    assert network.calls.count("mint") == 4
    assert [e["wait_s"] for e in camera.log if e["event"] == "upload-retry"] == [2, 4, 8]
    assert len(network.uploads) == 1


def test_five_failed_uploads_lose_the_frame_send_no_telemetry_and_still_cool_down() -> None:
    camera, network, _ = powered(put_failures=99)
    assert network.calls.count("put") == 5
    assert network.published == []
    assert camera.retained.upload_failures == 1
    assert camera.sleep is not None and camera.sleep.cooldown


def test_failed_telemetry_is_counted_and_shows_on_the_next_good_cycle() -> None:
    camera, network, clock = powered(publish_failures=5)
    assert network.uploads and network.published == []
    assert camera.retained.telemetry_failures == 1
    clock.t += 1000  # past the cooldown, which starts after the cycle's own 30-odd seconds
    camera.run_until(clock.t)
    clock.t += 10
    camera.motion()
    assert network.published[-1]["telemetry_failures"] == 1


def test_motion_during_a_cooldown_does_nothing() -> None:
    camera, network, clock = powered()
    clock.t += 60
    camera.motion()
    assert len(network.uploads) == 1


def test_a_crowd_for_an_hour_costs_at_most_four_cycles() -> None:
    camera, network, clock = powered()
    start = clock.t
    while clock.t < start + 3600:
        clock.t += 30
        camera.run_until(clock.t)
        camera.motion()
    assert len(network.uploads) - 1 <= 4


def test_a_quiet_day_has_timer_frames_only_in_the_window_and_night_motion_counts() -> None:
    camera, network, clock = make(start=at(7, 0))
    camera.write_tag(GOOD_TAG)
    camera.power_cycle()
    camera.run_until(at(23, 0))
    timers = [p for p in network.published if p["trigger"] == "timer"]
    times = [p["captured_at"] for p in timers]
    assert 10 <= len(timers) <= 13
    assert all(at(8, 0) <= t < at(22, 30) for t in times)
    clock.t = at(23, 0)
    camera.motion()
    assert network.published[-1]["trigger"] == "motion"


def test_telemetry_carries_the_change_check_and_health() -> None:
    camera, network, clock = powered()
    camera.scene_kind["kind"] = "one-taken"  # type: ignore[attr-defined]
    clock.t += 1000
    camera.run_until(clock.t)
    clock.t += 5
    camera.motion()
    t = network.published[-1]
    assert t["changed"] is True and t["flip"] is True and t["occluded"] is False
    assert t["regions"] >= 1 and t["baseline_age"] >= 1
    assert {
        "firmware",
        "boots",
        "awake_ms",
        "join_ms",
        "rssi",
        "retries",
        "battery_mv",
        "battery_pct",
    } <= set(t)


def test_motion_at_the_instant_a_cooldown_ends_is_a_blip_not_a_cycle() -> None:
    camera, network, clock = powered()
    assert camera.sleep is not None and camera.sleep.cooldown
    assert camera.sleep.alarm_at is not None
    clock.t = camera.sleep.alarm_at
    camera.motion()
    assert len(network.uploads) == 1
    assert [e["event"] for e in camera.log].count("blip") == 1
    assert camera.sleep.motion and not camera.sleep.cooldown


def test_motion_while_the_camera_is_still_awake_is_ignored() -> None:
    camera, network, clock = powered(ap_up=False)  # awake for the whole 30 s join timeout
    clock.t += 5
    network.ap_up = True
    camera.motion()
    assert network.uploads == [] and camera.frames_lost == 1
    assert camera.log[-1]["event"] == "motion-ignored"


def test_a_frame_that_is_not_a_whole_jpeg_fails_the_cycle_before_any_network() -> None:
    camera, network, clock = make()
    camera.scene = lambda: b"\xff\xd8" + b"\x00" * 400  # type: ignore[method-assign]
    camera.write_tag(GOOD_TAG)
    camera.power_cycle()
    assert network.calls == []
    assert camera.flash_baseline is None
    assert camera.retained.upload_failures == 1 and camera.frames_lost == 1
    assert camera.sleep is not None and camera.sleep.motion and not camera.sleep.cooldown
    assert [e["reason"] for e in camera.log if e["event"] == "cycle-failed"] == ["capture"]


def test_a_good_cycle_spends_10_to_60_seconds_on_the_network() -> None:
    camera, network, clock = powered()
    start = at(9, 0)
    network_s = camera.retained.slept_at - start - 2.944
    assert 10 <= network_s <= 60
    assert network.published[0]["awake_ms"] >= 10_000
