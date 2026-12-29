"""Whether the sensor that people named for their GPU can be relied on.

Another program writes such a sensor. If that program stops, FanControl goes on showing
the last value, and nothing says so.
"""

import math
from typing import Literal

type Wrong = tuple[Literal["lost", "wrong-sensor"], str]
"""What is wrong with it, and the same for the user."""

_DIFFERS_C = 15.0
_DIFFERS_S = 45.0
"""One of them can be some seconds late, while the chip warms by 20 degrees at once."""
_STANDS_STILL_S = 300.0
"""Under load. Some sensors report whole degrees, and keep one for minutes."""
TRIED_C = 3.0
"""The short load at the start warms every GPU chip by more than this at once. The air
in the case and the board need longer."""


class GpuSensor:
    def __init__(self, identifier: str, name: str) -> None:
        self.identifier = identifier
        self.name = name
        self._value = math.nan
        self._since = 0.0
        self._differs_since: float | None = None

    def look(
        self, celsius: float, card_c: float | None, now: float, *, loaded: bool
    ) -> Wrong | None:
        """Call it once a second.

        card_c: what the card says itself, where anything can ask it.
        """
        if celsius != self._value or not loaded or card_c is not None:
            self._value, self._since = celsius, now
        if now - self._since >= _STANDS_STILL_S:
            return "lost", (
                f"{self.name} has not changed for {_STANDS_STILL_S / 60:.0f} minutes "
                "while the GPU was under load. The program that supplies it may have "
                "stopped."
            )
        if card_c is None or abs(celsius - card_c) < _DIFFERS_C:
            self._differs_since = None
            return None
        if self._differs_since is None:
            self._differs_since = now
        if now - self._differs_since < _DIFFERS_S:
            return None
        return "wrong-sensor", (
            f"{self.name} does not match your GPU: it shows {celsius:.0f} °C, and the "
            f"GPU driver says {card_c:.0f} °C."
        )
