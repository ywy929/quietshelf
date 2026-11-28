import base64

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from quietshelf.telemetry import Reading, Refused, check, sign

KEY = Ed25519PrivateKey.generate()
KEYS = {"cam-harbour-1": KEY.public_key()}


def body(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "device": "cam-harbour-1",
        "firmware": "qs-1.0",
        "trigger": "motion",
        "captured_at": 1_800_000_000,
        "boots": 7,
        "awake_ms": 9000,
        "join_ms": 4000,
        "cooldown_s": 900,
        "tick_s": 3600,
        "rssi": -61,
        "retries": 0,
        "upload_failures": 0,
        "telemetry_failures": 0,
        "battery_mv": 4150,
        "battery_pct": 95.5,
        "changed": True,
        "regions": 4,
        "occluded": False,
        "baseline_age": 7,
        "strongest": 61,
        "strongest_region": 40,
        "flip": True,
    }
    base.update(over)
    return base


def test_a_signed_message_checks_out_as_a_reading() -> None:
    reading = check(sign(body(), KEY), KEYS)
    assert isinstance(reading, Reading)
    assert (reading.device, reading.boots, reading.regions, reading.extra) == (
        "cam-harbour-1",
        7,
        4,
        {},
    )


def test_a_field_altered_after_signing_is_a_bad_signature() -> None:
    message = sign(body(), KEY)
    message["regions"] = 0
    result = check(message, KEYS)
    assert isinstance(result, Refused) and result.reason == "bad-signature"


def test_a_message_signed_by_another_key_is_a_bad_signature() -> None:
    result = check(sign(body(), Ed25519PrivateKey.generate()), KEYS)
    assert isinstance(result, Refused) and result.reason == "bad-signature"


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ([1, 2], "not-an-object"),
        ({"device": "cam-harbour-1"}, "unsigned"),
        ({"device": "cam-nobody", "sig": base64.b64encode(b"x" * 64).decode()}, "unknown-device"),
    ],
)
def test_malformed_and_unknown_messages_are_refused_with_a_reason(
    message: object, reason: str
) -> None:
    result = check(message, KEYS)
    assert isinstance(result, Refused) and result.reason == reason


@pytest.mark.parametrize(
    "field", [("battery_pct", 150.0), ("rssi", 20), ("boots", 99999), ("regions", 300)]
)
def test_a_known_field_out_of_range_is_refused_not_stored(field: tuple[str, object]) -> None:
    result = check(sign(body(**{field[0]: field[1]}), KEY), KEYS)
    assert isinstance(result, Refused) and result.reason == "invalid"


def test_fields_this_ingest_does_not_know_are_kept_not_dropped() -> None:
    reading = check(sign(body(lux=310, mood="calm"), KEY), KEYS)
    assert isinstance(reading, Reading)
    assert reading.extra == {"lux": 310, "mood": "calm"}


def test_a_camera_with_no_cell_and_no_baseline_sends_less_and_that_is_fine() -> None:
    lean = {
        k: v
        for k, v in body().items()
        if k
        not in {
            "battery_mv",
            "battery_pct",
            "changed",
            "regions",
            "occluded",
            "baseline_age",
            "strongest",
            "strongest_region",
            "flip",
        }
    }
    reading = check(sign(lean, KEY), KEYS)
    assert isinstance(reading, Reading)
    assert reading.battery_mv is None and reading.changed is None
