import pytest

from quietshelf.settings import RecordRefused, Settings, clamp_cooldown, clamp_tick, parse_record


@pytest.mark.parametrize(
    ("given", "kept"), [(-5, 0), (0, 0), (900, 900), (3600, 3600), (9000, 3600)]
)
def test_the_cooldown_is_kept_between_0_and_3600(given: int, kept: int) -> None:
    assert clamp_cooldown(given) == kept


@pytest.mark.parametrize(
    ("given", "kept"), [(0, 0), (1, 60), (59, 60), (3600, 3600), (99999, 86400)]
)
def test_the_tick_is_off_or_between_60_and_86400(given: int, kept: int) -> None:
    assert clamp_tick(given) == kept


def test_a_record_with_crlf_endings_and_unknown_keys_is_read() -> None:
    lines = ["v=1", "ssid=Harbour Street", "pass=tins-and-loaves", "sec=psk", "colour=blue"]
    record = "\r\n".join([*lines, "cooldown=0", "tick=120", ""])
    assert parse_record(record) == Settings("Harbour Street", "tins-and-loaves", "psk", 0, 120)


def test_missing_scheduler_settings_take_the_defaults_and_odd_ones_are_clamped() -> None:
    assert parse_record("v=1\nssid=x\nsec=open\n") == Settings("x", "", "open", 900, 3600)
    assert parse_record("v=1\nssid=x\nsec=open\ncooldown=99999\ntick=5\n").cooldown_s == 3600
    assert parse_record("v=1\nssid=x\nsec=open\ncooldown=99999\ntick=5\n").tick_s == 60


@pytest.mark.parametrize(
    ("record", "why"),
    [
        ("v=1\nsec=open\n", "network name"),
        ("v=1\nssid=" + "x" * 33 + "\nsec=open\n", "network name"),
        ("v=1\nssid=x\nsec=psk\n", "passphrase"),
        ("v=1\nssid=x\nsec=psk\npass=" + "p" * 64 + "\n", "passphrase"),
        ("v=2\nssid=x\nsec=open\n", "newer"),
        ("v=1\nssid=x\nsec=enterprise\n", "security"),
        ("", "empty"),
    ],
)
def test_a_record_that_breaks_the_rules_is_refused_whole(record: str, why: str) -> None:
    with pytest.raises(RecordRefused, match=why):
        parse_record(record)


def test_a_cooldown_that_is_not_a_number_takes_the_default() -> None:
    assert parse_record("v=1\nssid=x\nsec=open\ncooldown=soon\n").cooldown_s == 900
