"""The camera's settings: Wi-Fi, and the two scheduler numbers, as an installer writes them to
the camera's tag. Out-of-range numbers are clamped, never refused; a record that breaks a rule is
refused whole, so a half-applied tag cannot happen."""

from __future__ import annotations

from dataclasses import dataclass

FORMAT_VERSION = 1
COOLDOWN_DEFAULT, COOLDOWN_MAX = 900, 3600
TICK_DEFAULT, TICK_MIN, TICK_MAX = 3600, 60, 86400
SECURITY = ("open", "psk")


class RecordRefused(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    ssid: str
    passphrase: str
    security: str
    cooldown_s: int
    tick_s: int


def clamp_cooldown(seconds: int) -> int:
    """0 is demo mode: every wave of a hand makes a cycle."""
    return min(max(seconds, 0), COOLDOWN_MAX)


def clamp_tick(seconds: int) -> int:
    """0 turns the timer off."""
    if seconds <= 0:
        return 0
    return min(max(seconds, TICK_MIN), TICK_MAX)


def _number(text: str | None, default: int) -> int:
    try:
        return int(text) if text is not None else default
    except ValueError:
        return default


def parse_record(record: str) -> Settings:
    values: dict[str, str] = {}
    for line in record.replace("\r\n", "\n").split("\n"):
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip()
    if not values:
        raise RecordRefused("The record is empty.")
    if _number(values.get("v"), FORMAT_VERSION) > FORMAT_VERSION:
        raise RecordRefused("The record is from a newer format than this camera reads.")
    ssid = values.get("ssid", "")
    if not 1 <= len(ssid) <= 32:
        raise RecordRefused("A network name of 1 to 32 characters is needed.")
    security = values.get("sec", "psk")
    if security not in SECURITY:
        raise RecordRefused("The security mode is open or psk.")
    passphrase = values.get("pass", "")
    if security == "psk" and not 1 <= len(passphrase) <= 63:
        raise RecordRefused("A passphrase of 1 to 63 characters is needed.")
    return Settings(
        ssid=ssid,
        passphrase=passphrase,
        security=security,
        cooldown_s=clamp_cooldown(_number(values.get("cooldown"), COOLDOWN_DEFAULT)),
        tick_s=clamp_tick(_number(values.get("tick"), TICK_DEFAULT)),
    )
