"""The camera's readings, signed by the camera and checked by ingest.

Each message is the camera's telemetry plus `sig`, an Ed25519 signature over the canonical JSON
(sorted keys, no spaces) of everything else. Ingest refuses a message that is not signed by the
camera it names; it keeps fields it does not know instead of dropping them.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field, ValidationError


def canonical(body: Mapping[str, Any]) -> bytes:
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def sign(body: Mapping[str, Any], key: Ed25519PrivateKey) -> dict[str, Any]:
    return dict(body) | {"sig": base64.b64encode(key.sign(canonical(body))).decode()}


class _Known(BaseModel):
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)

    device: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9-]+$")
    firmware: str = Field(min_length=1, max_length=20)
    trigger: str = Field(pattern=r"^(motion|timer|power)$")
    captured_at: int = Field(ge=946_684_800, le=4_102_444_800)
    boots: int = Field(ge=0, le=16_383)
    awake_ms: int = Field(ge=0, le=600_000)
    join_ms: int = Field(ge=0, le=60_000)
    cooldown_s: int = Field(ge=0, le=3_600)
    tick_s: int = Field(ge=0, le=86_400)
    rssi: int = Field(ge=-120, le=0)
    retries: int = Field(ge=0, le=10)
    upload_failures: int = Field(ge=0, le=127)
    telemetry_failures: int = Field(ge=0, le=127)
    battery_mv: int | None = Field(default=None, ge=2_500, le=4_500)
    battery_pct: float | None = Field(default=None, ge=0, le=100)
    changed: bool | None = None
    regions: int | None = Field(default=None, ge=0, le=192)
    occluded: bool | None = None
    baseline_age: int | None = Field(default=None, ge=0, le=16_383)
    strongest: int | None = Field(default=None, ge=0, le=255)
    strongest_region: int | None = Field(default=None, ge=0, le=191)
    flip: bool | None = None


@dataclass(frozen=True)
class Reading:
    device: str
    firmware: str
    trigger: str
    captured_at: int
    boots: int
    awake_ms: int
    join_ms: int
    cooldown_s: int
    tick_s: int
    rssi: int
    retries: int
    upload_failures: int
    telemetry_failures: int
    battery_mv: int | None
    battery_pct: float | None
    changed: bool | None
    regions: int | None
    occluded: bool | None
    baseline_age: int | None
    strongest: int | None
    strongest_region: int | None
    flip: bool | None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Refused:
    reason: str
    detail: str


class KeyLookup(Protocol):
    def get(self, key: str, /) -> Ed25519PublicKey | None: ...


def check(message: object, keys: KeyLookup) -> Reading | Refused:
    if not isinstance(message, dict):
        return Refused("not-an-object", type(message).__name__)
    signature = message.get("sig")
    if not isinstance(signature, str):
        return Refused("unsigned", "no signature")
    device = message.get("device")
    key = keys.get(device) if isinstance(device, str) else None
    if key is None:
        return Refused("unknown-device", repr(device)[:60])
    body = {k: v for k, v in message.items() if k != "sig"}
    try:
        key.verify(base64.b64decode(signature, validate=True), canonical(body))
    except (InvalidSignature, binascii.Error, ValueError):
        return Refused("bad-signature", "the signature does not match the message")
    try:
        known = _Known.model_validate(body)
    except ValidationError as e:
        first = e.errors()[0]
        return Refused("invalid", f"{'.'.join(map(str, first['loc']))}: {first['msg']}"[:200])
    values = known.model_dump()
    extra = dict(known.model_extra or {})
    return Reading(**{k: values[k] for k in _Known.model_fields}, extra=extra)
