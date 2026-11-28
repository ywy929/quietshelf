"""The read broker: signed, 60-second links to a masked frame and its verdict, and nothing else.

It never signs a name it was given. It checks the parts it was given (a camera it knows, a day,
a frame's own name) and builds the redacted name itself, so a quarantine or poison name cannot
reach the signer however the request is shaped (§8.1 rule 7, §9.3).
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Any

from quietshelf.api.verdicts import Bucket, VerdictCache

DAY = re.compile(r"^\d{8}$")
NAME = re.compile(r"^[0-9a-f]{32}\.jpg$")
LINK_S = 60


class Broker:
    def __init__(self, bucket: Bucket, devices: Collection[str], verdicts: VerdictCache) -> None:
        self.bucket = bucket
        self.devices = set(devices)
        self.verdicts = verdicts

    def images(self, device: str) -> list[tuple[str, float]]:
        out = []
        for key, modified in self.bucket.listing(f"redacted/{device}/"):
            parts = key.split("/")
            if len(parts) == 4 and DAY.match(parts[2]) and NAME.match(parts[3]):
                out.append((key, modified))
        return out

    def snapshot(
        self, device: str, day: str | None = None, name: str | None = None
    ) -> dict[str, Any] | None:
        if device not in self.devices:
            return None
        if day is None and name is None:
            images = self.images(device)
            if not images:
                return None
            key = max(images, key=lambda kv: (kv[1], kv[0]))[0]
        else:
            if day is None or name is None or not DAY.match(day) or not NAME.match(name):
                return None
            key = f"redacted/{device}/{day}/{name}"
            if key not in {k for k, _ in self.bucket.listing(f"redacted/{device}/{day}/")}:
                return None
        return {
            "key": key,
            "image_url": self.bucket.sign(key, LINK_S),
            "verdict_url": self.bucket.sign(f"{key}.verdict.json", LINK_S),
            "verdict": self.verdicts.get(f"{key}.verdict.json"),
        }

    def verdicts_between(self, device: str, since: float, until: float) -> list[dict[str, Any]]:
        from datetime import UTC, datetime, timedelta

        days, day = set(), datetime.fromtimestamp(since, UTC).date()
        while day <= datetime.fromtimestamp(until, UTC).date():
            days.add(day.strftime("%Y%m%d"))
            day += timedelta(days=1)
        out = []
        for d in sorted(days):
            for key, _ in self.bucket.listing(f"redacted/{device}/{d}/"):
                if key.endswith(".verdict.json"):
                    body = self.verdicts.get(key)
                    if body is not None:
                        out.append(body)
        return out
