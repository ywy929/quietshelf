"""The API behind the dashboard: cameras with their latest reading and snapshot, a snapshot by
name, and a timeline. No alerts: the original had none on stock state (§9.2)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Collection
from datetime import datetime
from typing import Any, Protocol

import psycopg
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from quietshelf.api.broker import Broker

log = logging.getLogger(__name__)
NOT_FOUND = {"error": "Not found."}
RECORDS_DOWN = {"error": "The shop's records cannot be reached."}
STORE_DOWN = {"error": "The image store cannot be reached."}
QUIET_GRACE_S = 600
NO_TICK_S = 86_340  # a camera with the tick off still wakes daily


class Readings(Protocol):
    def latest(self, device: str) -> dict[str, Any] | None: ...
    def since(self, device: str, since: float) -> list[dict[str, Any]]: ...


def _epoch(iso: object) -> float | None:
    if not isinstance(iso, str):
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def create_app(
    broker: Broker,
    readings: Readings,
    devices: Collection[str],
    *,
    now: Callable[[], float] = time.time,
) -> FastAPI:
    app = FastAPI(title="quietshelf api")

    def quiet_since(r: dict[str, Any] | None) -> float | None:
        if r is None:
            return None
        tick = r.get("tick_s") or NO_TICK_S
        last = float(r["captured_at"])
        return last if now() - last > 2 * tick + QUIET_GRACE_S else None

    @app.get("/api/cameras", response_model=None)
    def cameras() -> list[dict[str, Any]] | JSONResponse:
        out = []
        for device in sorted(devices):
            try:
                latest = readings.latest(device)
            except psycopg.Error:
                log.exception("Readings unavailable.")
                return JSONResponse(RECORDS_DOWN, 503)
            try:
                snap = broker.snapshot(device)
            except Exception:
                log.exception("The store is unavailable.")
                snap = None
            out.append(
                {
                    "device": device,
                    "reading": latest,
                    "quiet_since": quiet_since(latest),
                    "snapshot": snap,
                }
            )
        return out

    @app.get("/api/cameras/{device}/snapshot", response_model=None)
    def snapshot(device: str, day: str | None = None, name: str | None = None) -> Any:
        try:
            snap = broker.snapshot(device, day, name)
        except Exception:
            log.exception("The store is unavailable.")
            return JSONResponse(STORE_DOWN, 503)
        return snap if snap is not None else JSONResponse(NOT_FOUND, 404)

    @app.get("/api/cameras/{device}/timeline", response_model=None)
    def timeline(device: str, hours: int = 24) -> Any:
        if device not in devices:
            return JSONResponse(NOT_FOUND, 404)
        since = now() - max(1, min(72, hours)) * 3600
        events: list[dict[str, Any]] = []
        try:
            for r in readings.since(device, since):
                events.append(
                    {
                        "kind": "reading",
                        "at": float(r["captured_at"]),
                        **{
                            k: r.get(k)
                            for k in (
                                "trigger",
                                "changed",
                                "flip",
                                "occluded",
                                "regions",
                                "battery_pct",
                            )
                        },
                    }
                )
        except psycopg.Error:
            log.exception("Readings unavailable.")
            return JSONResponse(RECORDS_DOWN, 503)
        try:
            for v in broker.verdicts_between(device, since, now()):
                at = _epoch(v.get("processed_at"))
                if at is not None and at >= since:
                    events.append(
                        {
                            "kind": "verdict",
                            "at": at,
                            **{k: v.get(k) for k in ("state", "bare_pct", "confidence", "key")},
                        }
                    )
        except Exception:
            log.exception("The store is unavailable.")
            return JSONResponse(STORE_DOWN, 503)
        events.sort(key=lambda e: e["at"], reverse=True)
        return events

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
