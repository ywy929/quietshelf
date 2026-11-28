"""Which storage events are work. The bucket's trigger fires for every object written, the
pipeline's own outputs included, so this filter is the only thing between the pipeline and
triggering itself (§7.2)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import unquote_plus

QUARANTINE = "quarantine"


@dataclass
class Parsed:
    keys: list[str] = field(default_factory=list)
    ignored: int = 0
    dropped: int = 0


def is_raw_frame(key: str, devices: Mapping[str, int]) -> bool:
    parts = key.split("/")
    return (
        len(parts) == 4
        and parts[0] == QUARANTINE
        and parts[1] in devices
        and parts[3].lower().endswith((".jpg", ".jpeg"))
    )


def parse_event(body: bytes, devices: Mapping[str, int]) -> Parsed:
    """An event that cannot be read is dropped and acknowledged: refusing it would only have it
    delivered again, unchanged, for a day."""
    out = Parsed()
    try:
        message = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        out.dropped += 1
        return out
    records = message.get("Records") if isinstance(message, dict) else None
    if not isinstance(records, list):
        out.dropped += 1
        return out
    for record in records:
        s3 = record.get("s3") if isinstance(record, dict) else None
        bucket = s3.get("bucket", {}).get("name") if isinstance(s3, dict) else None
        obj = s3.get("object", {}).get("key") if isinstance(s3, dict) else None
        if not isinstance(bucket, str) or not bucket or not isinstance(obj, str) or not obj:
            out.dropped += 1
            continue
        key = unquote_plus(obj)
        if is_raw_frame(key, devices):
            out.keys.append(key)
        else:
            out.ignored += 1
    return out
