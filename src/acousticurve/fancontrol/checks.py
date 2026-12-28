"""What must stay as it is while the fans of a test are slow, or the test has to end."""

import math
from collections import deque
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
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
_SLOWER_PERCENT = 5.0
"""Less than this can be a board that shows other numbers than it is asked for."""
_FROZEN_S = 60.0
_SAMPLES = 10
"""One a second. A level counts when it has lasted as long as this."""
_SHOULD_WARM = {"Power": 15.0, "UsagePercent": 25.0, "Temperature": 5.0}
"""When a processor's power, usage or another of its temperatures has risen by this
much, its own temperature cannot stay the same, not even one in whole degrees."""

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


@dataclass(frozen=True)
class Unticked:
    """A fan that is not in the test, as it was before."""

    name: str
    control: str | None
    """None for a pump that FanControl only shows."""
    percent: float | None
    speed_sensor: str | None
    """Of one that turned. None if nobody can tell."""
    held: bool
    """The test's config keeps it at least as fast as this percent."""


class OthersSlowDown:
    """Fans and pumps that nobody ticked, but that slow down with the test.

    A fan can share its connector with a ticked one, and a board can drive two alike.
    No config says so.
    """

    def __init__(self, others: Sequence[Unticked], now: float) -> None:
        self._others = others
        self._good = LastGood(now)

    def look(self, shown: Shown, now: float) -> str | None:
        for number, other in enumerate(self._others):
            percent = _value(shown, other.control)
            before = other.percent
            slower = before is not None and (percent or 0.0) < before - _SLOWER_PERCENT
            if other.held and self._good.lost(
                f"percent {number}", now, good=not slower
            ):
                return _ran_along(other, "ran slower than before")
            # A curve of its own may well stop it.
            stopped = _value(shown, other.speed_sensor) == 0 and not slower
            if self._good.lost(f"speed {number}", now, good=not stopped):
                return _ran_along(other, "stood still")
        return None


def _value(shown: Shown, identifier: str | None) -> float | None:
    sensor = None if identifier is None else shown.get(identifier)
    return None if sensor is None else sensor.value


def _ran_along(other: Unticked, what: str) -> str:
    return (
        f"The test ended, because {other.name} {what}. It is not ticked, but seems to "
        "run along with a ticked fan. Test fewer fans at a time to find out which one, "
        "and leave that one out."
    )


class _Level:
    """How far a reading has risen and stayed, above the lowest where it has stayed."""

    def __init__(self) -> None:
        self._latest: deque[float] = deque(maxlen=_SAMPLES)
        self._lowest = math.inf

    def rise(self, value: float) -> float:
        self._latest.append(value)
        if len(self._latest) < _SAMPLES:
            return 0.0
        self._lowest = min(self._lowest, max(self._latest))
        return min(self._latest) - self._lowest


class FrozenProcessor:
    """A temperature that stands still although the processor has got more to do.

    Standing still alone is no fault: some sensors report whole degrees, and an idle PC
    can keep one of them for minutes.
    """

    def __init__(self, guards: Sequence[Temperature], now: float) -> None:
        self._processors = processors(guards)
        self._looked_at = -math.inf
        self._value: dict[str, float | None] = {}
        self._since = dict.fromkeys(self._processors, now)
        self._levels: dict[str, dict[str, _Level]] = {p: {} for p in self._processors}

    def look(self, shown: Shown, now: float) -> str | None:
        if now - self._looked_at < 1:
            return None
        self._looked_at = now
        for processor in self._processors:
            sensor = shown.get(processor)
            value = None if sensor is None else sensor.value
            if self._value.get(processor) != value:
                self._value[processor], self._since[processor] = value, now
                self._levels[processor].clear()
            risen = self._has_more_to_do(processor, shown)
            if risen and now - self._since[processor] >= _FROZEN_S:
                return (
                    "The test ended, because the CPU temperature in FanControl stands "
                    "still while the CPU has more to do. Restart FanControl, look if "
                    "the temperature changes, then start again."
                )
        return None

    def _has_more_to_do(self, processor: str, shown: Shown) -> bool:
        levels = self._levels[processor]
        risen = False
        for sensor in shown.values():
            identifier, value = sensor.identifier, sensor.value
            if identifier == processor or value is None:
                continue
            if not identifier.startswith(device_part(processor)) or (
                sensor.kind in ("Power", "UsagePercent")
                and sensor.name not in _WHOLE_PROCESSOR
            ):
                continue
            enough = _SHOULD_WARM.get(sensor.kind, math.inf)
            rise = levels.setdefault(identifier, _Level()).rise(value)
            risen = risen or rise >= enough
        return risen


_WHOLE_PROCESSOR = {*WHOLE_POWER["cpu"], "CPU Total"}


def _sleeps(identifier: str, last_c: float, shown: Collection[Sensor]) -> bool:
    """Whether this is a graphics card that Windows has switched off because nothing
    needs it. FanControl then shows no value for it."""
    if not is_graphics(identifier) or last_c > _COOL_C:
        return False
    own = [s for s in shown if s.identifier.startswith(device_part(identifier))]
    return not any(_is_at_work(sensor) for sensor in own)


def device_part(identifier: str) -> str:
    """What the identifiers of one device begin with, whichever source shows it."""
    return f"{identifier.rsplit('/', 2)[0]}/"


def _is_at_work(sensor: Sensor) -> bool:
    value = sensor.value if sensor.value is not None else -math.inf
    if sensor.kind == "UsagePercent":
        return sensor.name in WHOLE_USAGE and value > _IDLE_PERCENT
    return (
        sensor.kind == "Power" and sensor.name in WHOLE_POWER["gpu"] and value > _IDLE_W
    )
