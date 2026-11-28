"""Readings into Postgres, keyed by camera, capture time and boot count: a repeat is absorbed."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import TracebackType
from typing import Literal

import psycopg

from quietshelf.telemetry import Reading, Refused

KEPT = 4096
COLUMNS = (
    "device, captured_at, boots, trigger, firmware, awake_ms, join_ms, cooldown_s, tick_s, rssi,"
    " retries, upload_failures, telemetry_failures, battery_mv, battery_pct, changed, regions,"
    " occluded, baseline_age, strongest, strongest_region, flip, extra"
)


class Store:
    def __init__(self, url: str) -> None:
        self._url = url
        self._conn = psycopg.connect(url, autocommit=True, connect_timeout=10)

    def __enter__(self) -> Store:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()

    def close(self) -> None:
        self._conn.close()

    def reconnect(self) -> None:
        try:
            self._conn.close()
        finally:
            self._conn = psycopg.connect(self._url, autocommit=True, connect_timeout=10)

    def write(self, r: Reading) -> Literal["stored", "repeat"]:
        cur = self._conn.execute(
            f"INSERT INTO readings ({COLUMNS}) VALUES"  # noqa: S608 - fixed column list
            " (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
            " %s, %s, %s) ON CONFLICT (device, captured_at, boots) DO NOTHING",
            (
                r.device,
                datetime.fromtimestamp(r.captured_at, UTC),
                r.boots,
                r.trigger,
                r.firmware,
                r.awake_ms,
                r.join_ms,
                r.cooldown_s,
                r.tick_s,
                r.rssi,
                r.retries,
                r.upload_failures,
                r.telemetry_failures,
                r.battery_mv,
                r.battery_pct,
                r.changed,
                r.regions,
                r.occluded,
                r.baseline_age,
                r.strongest,
                r.strongest_region,
                r.flip,
                json.dumps(r.extra),
            ),
        )
        return "stored" if cur.rowcount == 1 else "repeat"

    def reject(self, topic: str, payload: bytes, refused: Refused) -> None:
        def clean(text: str) -> str:
            return text.encode("utf-8", "replace").decode("utf-8").replace("\x00", "\ufffd")

        text = clean(payload[:KEPT].decode("utf-8", errors="replace"))
        self._conn.execute(
            "INSERT INTO rejected (topic, reason, detail, payload) VALUES (%s, %s, %s, %s)",
            (clean(topic[:200]), refused.reason, clean(refused.detail), text),
        )
