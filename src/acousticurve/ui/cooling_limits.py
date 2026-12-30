"""How hot the parts of the PC may get in the cooling test, and with the new curves."""

import math
from collections.abc import Mapping, Sequence

from ..fancontrol.model import Readings, Temperature
from ..fancontrol.warmth import Part, by_part, part_of
from ..units import format_temperature
from .pages import LimitRow

_USUAL_C: Mapping[str, int] = {"CPU": 85, "GPU": 85, "RAM": 65, "Drive": 70}
"""Or the highest that the part allows, which is lower for most GPUs."""
BELOW_PROTECTION_C = 5
"""Where the overheat protection has the fans at full speed, a curve comes too late."""
_LOWEST_C = 40


class PartLimits:
    """One for each part. Parts of a part, such as a GPU's hot spot, may be hotter by as
    much as the overheat protection lets them."""

    def __init__(self) -> None:
        self._chosen: dict[str, int] = {}
        self._earlier: Mapping[str, float] = {}

    def choose(self, part: str, degrees: int) -> None:
        self._chosen[part] = degrees

    def remember(self, limits: Mapping[str, float]) -> None:
        """Those of an earlier test, by temperature."""
        self._earlier = limits

    def rows(
        self,
        temperatures: Sequence[Temperature],
        now: Readings | None,
        *,
        fahrenheit: bool,
    ) -> tuple[LimitRow, ...]:
        rows: list[LimitRow] = []
        for part, sensors in _parts(temperatures):
            limit, highest = self._limit(part, sensors), _highest(sensors)
            known: list[float] = []
            if now is not None:
                values = (now.temperatures.get(t.identifier) for t in sensors)
                known = [value for value in values if value is not None]
            reading = format_temperature(
                max(known, default=None), fahrenheit=fahrenheit
            )
            rows.append(
                LimitRow(
                    part.name,
                    limit,
                    min(_LOWEST_C, highest),
                    highest,
                    format_temperature(limit, fahrenheit=fahrenheit),
                    f"Now {reading}" if known else "No reading now",
                )
            )
        return tuple(rows)

    def by_sensor(self, temperatures: Sequence[Temperature]) -> dict[str, float]:
        """Not for those of an unknown part, which the user's own curves follow: people
        could not change that limit here, so the overheat protection's own counts."""
        limits: dict[str, float] = {}
        for part, sensors in _parts(temperatures):
            lower = _highest(sensors) - self._limit(part, sensors)
            for one in sensors:
                own = math.floor(one.limit_c - BELOW_PROTECTION_C)
                limits[one.identifier] = float(own - lower)
        return limits

    def lowered(
        self, limits_c: Mapping[str, int], temperatures: Sequence[Temperature]
    ) -> PartLimits:
        """A copy with lower limits for some parts. A higher one than now has no effect:
        only people at the window may raise a limit."""
        copy = PartLimits()
        copy._chosen, copy._earlier = dict(self._chosen), self._earlier
        for part, sensors in _parts(temperatures):
            if (wanted := limits_c.get(part.name)) is not None:
                copy._chosen[part.name] = min(wanted, self._limit(part, sensors))
        return copy

    def _limit(self, part: Part, sensors: Sequence[Temperature]) -> int:
        coolest = min(sensors, key=lambda t: t.limit_c).identifier
        wanted = self._chosen.get(part.name)
        if wanted is None:
            earlier = self._earlier.get(coolest)
            wanted = _USUAL_C[part.name] if earlier is None else round(earlier)
        highest = _highest(sensors)
        return max(min(wanted, highest), min(_LOWEST_C, highest))


def highest_limit(temperature: Temperature) -> float | None:
    """What the page allows for this one. None for a part without a row there."""
    if not part_of(temperature).known:
        return None
    return float(math.floor(temperature.limit_c - BELOW_PROTECTION_C))


def _parts(
    temperatures: Sequence[Temperature],
) -> list[tuple[Part, list[Temperature]]]:
    return [(part, found) for part, found in by_part(temperatures) if part.known]


def _highest(sensors: Sequence[Temperature]) -> int:
    return math.floor(min(t.limit_c for t in sensors) - BELOW_PROTECTION_C)
