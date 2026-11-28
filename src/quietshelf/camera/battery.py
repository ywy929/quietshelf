"""One lithium-ion cell and the gauge that reads it from the cell side.

The drain has three terms: asleep, awake on local work, awake on the network. The numbers are
the original's budget figures (estimated, never measured at a realistic duty cycle); the voltage
curve is a straight line, a placeholder for a real discharge curve. A speed factor lets a demo
watch a month go by.
"""

from __future__ import annotations

CELL_MAH = 3450.0
USABLE = 0.80
CONVERSION = 0.90
SLEEP_MA = {"production": 0.041, "board": 4.74}  # production-class module, development board
LOCAL_MA = 100.0
NETWORK_MA = 250.0
FULL_MV, EMPTY_MV = 4200.0, 3000.0
VOLT_STEP_UV = 78.125
PERCENT_STEP = 1 / 256


class Battery:
    def __init__(
        self, *, profile: str = "production", cell: bool = True, speed: float = 1.0
    ) -> None:
        if profile not in SLEEP_MA:
            raise ValueError(f"There is no power profile called {profile}.")
        self.profile = profile
        self.cell = cell
        self.speed = speed
        self.used_mah = 0.0

    def _draw(self, milliamps: float, seconds: float) -> None:
        self.used_mah += milliamps * seconds / 3600 * self.speed / CONVERSION

    def asleep(self, seconds: float) -> None:
        self._draw(SLEEP_MA[self.profile], max(seconds, 0.0))

    def awake_local(self, seconds: float) -> None:
        self._draw(LOCAL_MA, seconds)

    def awake_network(self, seconds: float) -> None:
        self._draw(NETWORK_MA, seconds)

    @property
    def charge_pct(self) -> float:
        usable = CELL_MAH * USABLE
        return max(0.0, 100.0 * (usable - self.used_mah) / usable)

    def gauge(self) -> tuple[int, float] | None:
        """(millivolts, percent) in the gauge's own steps; nothing at all with no cell fitted."""
        if not self.cell:
            return None
        pct = self.charge_pct
        microvolts = (EMPTY_MV + (FULL_MV - EMPTY_MV) * pct / 100) * 1000
        stepped_uv = round(microvolts / VOLT_STEP_UV) * VOLT_STEP_UV
        return int(round(stepped_uv / 1000)), round(pct / PERCENT_STEP) * PERCENT_STEP
