"""The camera's readings from Postgres: the latest, and those since a time."""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

FIELDS = (
    "device, extract(epoch from captured_at)::float AS captured_at, trigger, firmware,"
    " battery_mv, battery_pct, rssi, cooldown_s, tick_s, upload_failures, telemetry_failures,"
    " boots, changed, flip, occluded, regions"
)


class Readings:
    def __init__(self, url: str) -> None:
        self._url = url

    def _query(self, sql: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
        with psycopg.connect(self._url, connect_timeout=3, row_factory=dict_row) as conn:
            return list(conn.execute(sql, args).fetchall())

    def latest(self, device: str) -> dict[str, Any] | None:
        rows = self._query(
            f"SELECT {FIELDS} FROM readings WHERE device = %s"  # noqa: S608 - fixed columns
            " ORDER BY captured_at DESC, boots DESC LIMIT 1",
            (device,),
        )
        return rows[0] if rows else None

    def since(self, device: str, since: float) -> list[dict[str, Any]]:
        return self._query(
            f"SELECT {FIELDS} FROM readings WHERE device = %s"  # noqa: S608
            " AND captured_at >= to_timestamp(%s) ORDER BY captured_at DESC LIMIT 2000",
            (device, since),
        )
