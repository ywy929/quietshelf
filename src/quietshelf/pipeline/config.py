"""Each camera's clockwise rotation, found once per mount by looking at one output (§7.3)."""

from __future__ import annotations

import json
import re

DEVICE = re.compile(r"^[a-z0-9-]{1,40}$")
TURNS = (0, 90, 180, 270)


class ConfigRefused(ValueError):
    pass


def load_devices(text: str) -> dict[str, int]:
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as e:
        raise ConfigRefused(f"The device configuration is not JSON: {e}") from e
    if not isinstance(raw, dict) or not raw:
        raise ConfigRefused("The device configuration names no cameras.")
    devices: dict[str, int] = {}
    for device, rotation in raw.items():
        if not DEVICE.match(device):
            raise ConfigRefused(f"{device!r} is not a camera name.")
        if isinstance(rotation, bool) or rotation not in TURNS:
            raise ConfigRefused(f"{device}: a rotation is 0, 90, 180 or 270, not {rotation!r}.")
        devices[device] = int(rotation)
    return devices
