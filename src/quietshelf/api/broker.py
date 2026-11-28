"""The read broker: signed, 60-second links to a masked frame and its verdict, and nothing else.

It never signs a name it was given. It checks the parts it was given (a camera it knows, a day,
a frame's own name) and builds the redacted name itself, so a quarantine or poison name cannot
reach the signer however the request is shaped (§8.1 rule 7, §9.3).
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Any

from quietshelf.api.verdicts import Bucket, Listed, VerdictCache

# Checked whole and in ASCII: "$" alone lets a trailing newline through, "\d" other digits.
DAY = re.compile(r"[0-9]{8}", re.ASCII)
NAME = re.compile(r"[0-9a-f]{32}\.jpg", re.ASCII)
NEWEST_DAYS = 2  # a frame captured just before midnight may land in yesterday's folder
LINK_S = 60


class Broker:
    def __init__(self, bucket: Bucket, devices: Collection[str], verdicts: VerdictCache) -> None:
        self.bucket = bucket
        self.devices = set(devices)
        self.verdicts = verdicts

    def images(self, device: str) -> list[Listed]:
        """Masked frames from the newest day folders only: the zone keeps every day's frames,
        and listing all of them on every poll grows without end."""
        root = f"redacted/{device}/"
        days = sorted(
            (f for f in self.bucket.folders(root) if DAY.fullmatch(f[len(root) :].rstrip("/"))),
            reverse=True,
        )[:NEWEST_DAYS]
        out = []
        for day in days:
            for item in self.bucket.listing(day):
                parts = item.key.split("/")
                if len(parts) == 4 and DAY.fullmatch(parts[2]) and NAME.fullmatch(parts[3]):
                    out.append(item)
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
            # The last captured, not the last written: a frame retried later by the sweep is
            # written after newer ones.
            chosen = max(images, key=lambda i: (i.captured_at or i.modified, i.modified, i.key))
        else:
            if day is None or name is None or not DAY.fullmatch(day) or not NAME.fullmatch(name):
                return None
            key = f"redacted/{device}/{day}/{name}"
            found = [i for i in self.bucket.listing(f"redacted/{device}/{day}/") if i.key == key]
            if not found:
                return None
            chosen = found[0]
        key = chosen.key
        return {
            "key": key,
            "captured_at": chosen.captured_at,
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
            for item in self.bucket.listing(f"redacted/{device}/{d}/"):
                if item.key.endswith(".verdict.json"):
                    body = self.verdicts.get(item.key)
                    if body is not None:
                        out.append(body)
        return out
