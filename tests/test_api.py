import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from web import TestClient

from quietshelf.api.app import create_app
from quietshelf.api.broker import Broker
from quietshelf.api.verdicts import Listed, VerdictCache

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC).timestamp()
A = "0" * 32 + ".jpg"
B = "b" * 32 + ".jpg"


def verdict(key: str, state: str = "stocked", at: str = "2026-11-29T08:59:00Z") -> bytes:
    return json.dumps(
        {
            "key": key,
            "state": state,
            "bare_pct": 11,
            "confidence": 0.9,
            "sentence": "s",
            "processed_at": at,
        }
    ).encode()


@dataclass
class FakeBucket:
    objects: dict[str, tuple[bytes, float]] = field(default_factory=dict)
    captured: dict[str, float] = field(default_factory=dict)
    listings: list[str] = field(default_factory=list)
    signed: list[tuple[str, int]] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    down: bool = False

    def listing(self, prefix: str) -> list[Listed]:
        if self.down:
            raise ConnectionError("the store is unreachable")
        self.listings.append(prefix)
        return [
            Listed(k, t, self.captured.get(k))
            for k, (_, t) in self.objects.items()
            if k.startswith(prefix)
        ]

    def folders(self, prefix: str) -> list[str]:
        if self.down:
            raise ConnectionError("the store is unreachable")
        return sorted(
            {
                prefix + k[len(prefix) :].split("/")[0] + "/"
                for k in self.objects
                if k.startswith(prefix) and "/" in k[len(prefix) :]
            }
        )

    def read(self, key: str) -> bytes | None:
        self.reads.append(key)
        got = self.objects.get(key)
        return got[0] if got else None

    def sign(self, key: str, seconds: int) -> str:
        self.signed.append((key, seconds))
        return f"http://127.0.0.1:8560/shelf/{key}?X-Amz-Expires={seconds}"


@dataclass
class FakeReadings:
    rows: list[dict[str, Any]] = field(default_factory=list)
    down: bool = False

    def latest(self, device: str) -> dict[str, Any] | None:
        if self.down:
            raise psycopg.OperationalError("connection refused")
        mine = [r for r in self.rows if r["device"] == device]
        return max(mine, key=lambda r: r["captured_at"]) if mine else None

    def since(self, device: str, since: float) -> list[dict[str, Any]]:
        if self.down:
            raise psycopg.OperationalError("connection refused")
        return [r for r in self.rows if r["device"] == device and r["captured_at"] >= since]


def reading(at: float, **over: Any) -> dict[str, Any]:
    base = {
        "device": "cam-harbour-1",
        "captured_at": at,
        "trigger": "timer",
        "battery_mv": 4100,
        "battery_pct": 91.0,
        "rssi": -61,
        "cooldown_s": 900,
        "tick_s": 3600,
        "upload_failures": 0,
        "telemetry_failures": 0,
        "boots": 3,
        "changed": False,
        "flip": False,
        "occluded": False,
        "regions": 0,
        "firmware": "qs-1.0",
    }
    return base | over


def rig() -> tuple[TestClient, FakeBucket, FakeReadings]:
    bucket, readings = FakeBucket(), FakeReadings()
    bucket.objects[f"redacted/cam-harbour-1/20261128/{A}"] = (b"jpeg", NOW - 86400)
    bucket.objects[f"redacted/cam-harbour-1/20261128/{A}.verdict.json"] = (
        verdict(f"redacted/cam-harbour-1/20261128/{A}", at="2026-11-28T09:00:00Z"),
        NOW - 86400,
    )
    bucket.objects[f"redacted/cam-harbour-1/20261129/{B}"] = (b"jpeg", NOW - 60)
    bucket.objects[f"quarantine/cam-harbour-1/20261129/{'c' * 32}.jpg"] = (b"raw", NOW - 5)
    broker = Broker(bucket, {"cam-harbour-1"}, VerdictCache(bucket))
    app = create_app(broker, readings, {"cam-harbour-1"}, now=lambda: NOW)
    return TestClient(app), bucket, readings


def test_the_latest_snapshot_is_the_newest_masked_image_across_days() -> None:
    c, bucket, _ = rig()
    body = c.get("/api/cameras/cam-harbour-1/snapshot").json()
    assert body["key"] == f"redacted/cam-harbour-1/20261129/{B}"
    assert body["image_url"].endswith("X-Amz-Expires=60")
    assert [k for k, _ in bucket.signed] == [body["key"], body["key"] + ".verdict.json"]
    assert all(seconds == 60 for _, seconds in bucket.signed)


def test_a_masked_image_with_no_verdict_yet_is_being_judged() -> None:
    c, _, _ = rig()
    assert c.get("/api/cameras/cam-harbour-1/snapshot").json()["verdict"] is None


def test_a_named_snapshot_comes_with_its_verdict() -> None:
    c, _, _ = rig()
    body = c.get(f"/api/cameras/cam-harbour-1/snapshot?day=20261128&name={A}").json()
    assert body["key"] == f"redacted/cam-harbour-1/20261128/{A}"
    assert body["verdict"]["state"] == "stocked"


@pytest.mark.parametrize(
    "query",
    [
        f"day=20261129&name={'c' * 32}.jpg",  # exists, but only in quarantine
        "day=20261129&name=../quarantine/x.jpg",
        f"day=2026112&name={A}",
        f"day=20261128&name={A.upper()}",
        f"day=20261128&name={'0' * 31}.jpg",
        f"day=20261128&name=quarantine%2F{A}",
        f"day=20261128&name={A}.verdict.json",
        "day=20261128",
    ],
)
def test_anything_but_a_masked_frame_s_own_name_is_not_found_and_nothing_is_signed(
    query: str,
) -> None:
    c, bucket, _ = rig()
    reply = c.get(f"/api/cameras/cam-harbour-1/snapshot?{query}")
    assert (reply.status_code, reply.json()) == (404, {"error": "Not found."})
    assert bucket.signed == []


def test_an_unknown_camera_is_not_found_either() -> None:
    c, bucket, _ = rig()
    assert c.get("/api/cameras/cam-nobody/snapshot").status_code == 404
    assert c.get("/api/cameras/quarantine/snapshot").status_code == 404
    assert bucket.signed == []


def test_the_cameras_list_carries_the_latest_reading_and_snapshot() -> None:
    c, _, readings = rig()
    readings.rows = [reading(NOW - 4000), reading(NOW - 300, battery_pct=88.5)]
    (cam,) = c.get("/api/cameras").json()
    assert cam["device"] == "cam-harbour-1"
    assert cam["reading"]["battery_pct"] == 88.5
    assert cam["quiet_since"] is None
    assert cam["snapshot"]["key"].endswith(B)


def test_a_camera_silent_for_two_ticks_and_ten_minutes_is_quiet() -> None:
    c, _, readings = rig()
    readings.rows = [reading(NOW - 2 * 3600 - 601)]
    assert c.get("/api/cameras").json()[0]["quiet_since"] == NOW - 2 * 3600 - 601


def test_with_the_database_down_the_cameras_list_says_so() -> None:
    c, _, readings = rig()
    readings.down = True
    reply = c.get("/api/cameras")
    assert reply.status_code == 503
    assert reply.json() == {"error": "The shop's records cannot be reached."}


def test_with_the_store_down_a_snapshot_says_so() -> None:
    c, bucket, _ = rig()
    bucket.down = True
    assert c.get("/api/cameras/cam-harbour-1/snapshot").status_code == 503


def test_the_timeline_merges_readings_and_verdicts_newest_first() -> None:
    c, bucket, readings = rig()
    readings.rows = [reading(NOW - 7200, changed=True, flip=True), reading(NOW - 30 * 3600)]
    events = c.get("/api/cameras/cam-harbour-1/timeline?hours=24").json()
    # The reading 30 h ago is outside the window; the verdict 24 h ago is just inside it.
    assert [(e["kind"], e["at"]) for e in events] == [
        ("reading", NOW - 7200),
        ("verdict", NOW - 86400),
    ]
    assert events[0]["flip"] is True
    assert events[1]["state"] == "stocked"


@pytest.mark.parametrize(("hours", "window"), [(0, 1), (200, 72), (5, 5)])
def test_the_timeline_window_is_kept_between_one_hour_and_three_days(
    hours: int, window: int
) -> None:
    c, _, readings = rig()
    readings.rows = [reading(NOW - window * 3600 + 1), reading(NOW - window * 3600 - 1)]
    events = c.get(f"/api/cameras/cam-harbour-1/timeline?hours={hours}").json()
    assert len([e for e in events if e["kind"] == "reading"]) == 1


def test_each_verdict_file_is_read_once() -> None:
    c, bucket, _ = rig()
    for _ in range(3):
        c.get("/api/cameras/cam-harbour-1/timeline?hours=48")
    assert bucket.reads.count(f"redacted/cam-harbour-1/20261128/{A}.verdict.json") == 1


def test_the_latest_snapshot_lists_only_the_newest_days() -> None:
    c, bucket, _ = rig()
    for day in ("20261101", "20261102", "20261103"):
        bucket.objects[f"redacted/cam-harbour-1/{day}/{'e' * 32}.jpg"] = (b"jpeg", NOW - 90 * 86400)
    c.get("/api/cameras/cam-harbour-1/snapshot")
    assert bucket.listings == [
        "redacted/cam-harbour-1/20261129/",
        "redacted/cam-harbour-1/20261128/",
    ]


def test_the_latest_snapshot_is_the_last_captured_not_the_last_written() -> None:
    # A frame retried by the sweep is written after a newer one; it must not replace it.
    c, bucket, _ = rig()
    older = f"redacted/cam-harbour-1/20261129/{'f' * 32}.jpg"
    newer = f"redacted/cam-harbour-1/20261129/{B}"
    bucket.objects[older] = (b"jpeg", NOW - 10)
    bucket.captured.update({older: NOW - 400, newer: NOW - 100})
    body = c.get("/api/cameras/cam-harbour-1/snapshot").json()
    assert (body["key"], body["captured_at"]) == (newer, NOW - 100)


@pytest.mark.parametrize(
    ("day", "name"), [("20261128\n", A), ("20261128", A + "\n"), ("٢٠٢٦١١٢٨", A)]
)
def test_a_name_is_checked_whole_and_in_ascii_before_anything_is_listed(
    day: str, name: str
) -> None:
    c, bucket, _ = rig()
    from quietshelf.api.broker import Broker

    broker = Broker(bucket, {"cam-harbour-1"}, VerdictCache(bucket))
    assert broker.snapshot("cam-harbour-1", day, name) is None
    assert bucket.listings == [] and bucket.signed == []
