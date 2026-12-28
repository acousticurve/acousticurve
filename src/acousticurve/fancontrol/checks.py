"""What must stay as it is while the fans of a test are slow, or the test has to end."""

import math
from collections.abc import Collection, Mapping, Sequence
from typing import Protocol

from .guards import is_believable
from .model import Temperature
from .options import WHOLE_POWER, WHOLE_USAGE, is_graphics
from .rpc import Sensor
from .warmth import part_of, processors

LONGEST_GAP_S = 10.0
_COOL_C = 60.0
"""A graphics card that goes to sleep has not been warmer."""
_IDLE_PERCENT = 10.0
_IDLE_W = 40.0

type Shown = Mapping[str, Sensor]
"""By identifier, all that FanControl shows now."""


class Check(Protocol):
    def look(self, shown: Shown, now: float) -> str | None:
        """Why the test has to end, for the user. None if it can go on."""
        ...


class LastGood:
    """How long something has not been as it should."""

    def __init__(self, now: float) -> None:
        self._start = now
        self._at: dict[str, float] = {}

    def lost(self, what: str, now: float, *, good: bool) -> bool:
        if good:
            self._at[what] = now
        return now - self._at.get(what, self._start) >= LONGEST_GAP_S


class LostGuards:
    """A guard on a temperature without a value does nothing: FanControl leaves it out
    of the mix that sets the fans."""

    def __init__(
        self,
        guards: Sequence[Temperature],
        values: Mapping[str, float | None],
        now: float,
    ) -> None:
        """values: from before the test. One without a value then may stay without."""
        self._guards = guards
        self._needed = set(processors(guards))
        self._good = LastGood(now)
        self._last = {
            i: value
            for i, value in values.items()
            if value is not None and is_believable(value)
        }

    def look(self, shown: Shown, now: float) -> str | None:
        for guard in self._guards:
            identifier = guard.identifier
            sensor = shown.get(identifier)
            value = None if sensor is None else sensor.value
            good = is_believable(value)
            if good and value is not None:
                self._last[identifier] = value
            if not self._good.lost(identifier, now, good=good):
                continue
            if identifier in self._needed:
                return (
                    "The test ended, because FanControl no longer shows a CPU "
                    "temperature that can be right. Check there what the CPU shows, "
                    "then start again."
                )
            last = self._last.get(identifier)
            if last is None or _sleeps(identifier, last, shown.values()):
                continue
            return (
                "The test ended, because FanControl no longer shows the temperature of "
                f"{part_of(guard).in_text}. Check there what it shows, then start "
                "again."
            )
        return None


def _sleeps(identifier: str, last_c: float, shown: Collection[Sensor]) -> bool:
    """Whether this is a graphics card that Windows has switched off because nothing
    needs it. FanControl then shows no value for it."""
    if not is_graphics(identifier) or last_c > _COOL_C:
        return False
    own = [s for s in shown if s.identifier.startswith(card_of(identifier))]
    return not any(_is_at_work(sensor) for sensor in own)


def card_of(identifier: str) -> str:
    """What the identifiers of one device begin with, whichever source shows it."""
    return f"{identifier.rsplit('/', 2)[0]}/"


def _is_at_work(sensor: Sensor) -> bool:
    value = sensor.value if sensor.value is not None else -math.inf
    if sensor.kind == "UsagePercent":
        return sensor.name in WHOLE_USAGE and value > _IDLE_PERCENT
    return (
        sensor.kind == "Power" and sensor.name in WHOLE_POWER["gpu"] and value > _IDLE_W
    )
