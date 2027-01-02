"""What must stay as it is while the fans of a test are slow, or the test has to end."""

import math
import re
from collections import deque
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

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
_TURNS_AFTER_S = 12.0
"""At full speed, for a fan to start and to get to a steady speed."""
_FIND_OUT_S = 60.0
"""The longest that a fan may stand still before somebody has found out why."""
_SAME_RPM = 0.03
"""Two readings of one fan, by two chips, differ by less than this share."""
_FASTER = 1.15
"""A fan that follows the tested ones to full speed gets at least this much faster."""
_FROZEN_S = 60.0
_SAMPLES = 10
"""One a second. A level counts when it has lasted as long as this."""
_SHOULD_WARM = {"Power": 15.0, "UsagePercent": 25.0, "Temperature": 5.0}
"""When a processor's power, usage or another of its temperatures has risen by this
much, its own temperature cannot stay the same, not even one in whole degrees."""
_HELD_BELOW_C = 15.0
"""So far below its limit a processor can hold itself at one temperature under load, by
using less power. The limit of its maker is not known, and people can lower it."""
_MORE_USAGE = 10.0
"""Percent. The power and the temperature of a single core of such a processor also rise
without more to do: when a faster fan lets it use more power, or when a program moves to
another core."""

CPU_COOLER = re.compile(r"cpu|\baio|water|liquid|cooler", re.IGNORECASE)

type Danger = Literal["pump", "cooler", ""]
"""By name, it could be a pump, or what a water cooler's pump is connected to."""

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
                    "The test stopped because FanControl no longer shows a valid "
                    "CPU temperature. Check the CPU temperature in FanControl, "
                    "then start again."
                )
            last = self._last.get(identifier)
            if last is None or _sleeps(identifier, last, shown.values()):
                continue
            return (
                "The test stopped because FanControl no longer shows the "
                f"temperature of {part_of(guard).in_text}. Check it in "
                "FanControl, then start again."
            )
        return None


@dataclass(frozen=True)
class Unticked:
    """A fan that is not in the test, as it was before."""

    name: str
    control: str | None
    """None for a speed that FanControl only shows."""
    percent: float | None
    speed_sensor: str | None
    """Of one that turned. None if nobody can tell."""
    rpm: float
    held: bool
    """The test's config keeps it at least as fast as this percent."""
    danger: Danger = ""
    paired: bool = False
    """People have told FanControl that this is its sensor."""


def names_a_pump(shown: Sensor) -> bool:
    """Of a speed that nothing in FanControl is known to drive."""
    return "pump" in f"{shown.origin} {shown.name}".lower()


def shown_only(sensor: Sensor, rpm: float, *, air_cooled: bool) -> Unticked:
    """A speed that nothing in FanControl is known to drive. rpm: before the test.
    air_cooled: there is no pump, whatever the name."""
    danger: Danger = ""
    if not air_cooled and names_a_pump(sensor):
        danger = "pump"
    elif not air_cooled and CPU_COOLER.search(sensor.name):
        danger = "cooler"
    return Unticked(
        f"{sensor.origin} {sensor.name}".strip(),
        None,
        None,
        sensor.identifier,
        rpm,
        held=False,
        danger=danger,
    )


class OthersSlowDown:
    """Fans and pumps that nobody ticked, but that slow down with the test.

    A fan can share its connector with a ticked one, and a board can drive two alike.
    No config says so. What could be a pump ends the test as soon as it stands still.
    Any other can have stopped by itself, so it is only reported as standing. The test
    then has to run all of its fans at full speed: if the other turns too, it runs
    along.

    Where nobody has paired a tested fan with its sensor, that has most likely the same
    number. If all tested fans begin at full speed, this shows if it is another.
    """

    def __init__(
        self,
        others: Sequence[Unticked],
        tested: Mapping[str, float],
        unpaired: Mapping[str, str],
        now: float,
        *,
        air_cooled: bool,
    ) -> None:
        """tested: the speeds of the tested fans before the test, by sensor.
        unpaired: the sensors that are only a guess, by the fan's name."""
        self._others = list(others)
        self._tested = dict(tested)
        self._unpaired = unpaired
        self._air_cooled = air_cooled
        self._looks_for_sensors = bool(unpaired)
        self._fast: Shown | None = None
        """At full speed, until that has shown whose sensor is whose."""
        self._good = LastGood(now)
        self._full_since: float | None = None
        self._standing: dict[int, float] = {}
        self._let_be: dict[int, Literal["rests", "along"]] = {}
        """Stopped by itself, or goes with a tested fan and may well be that one."""

    def begin(self, now: float) -> None:
        """The test's config is loaded."""
        self._good = LastGood(now)

    @property
    def standing(self) -> tuple[str, ...]:
        return tuple(self._others[number].name for number in list(self._standing))

    @property
    def let_be(self) -> tuple[str, ...]:
        return self._names("rests")

    @property
    def along(self) -> tuple[str, ...]:
        return self._names("along")

    def _names(self, why: str) -> tuple[str, ...]:
        found = [number for number, it in list(self._let_be.items()) if it == why]
        return tuple(self._others[number].name for number in found)

    def tested_run_at(self, percents: Iterable[float], now: float) -> None:
        """What the test asks of its fans now."""
        if min(percents) < 100:
            self._full_since = None
        elif self._full_since is None:
            self._full_since = now

    def look(self, shown: Shown, now: float) -> str | None:
        full = self._full_since
        if (
            self._looks_for_sensors
            and full is not None
            and now - full >= _TURNS_AFTER_S
        ):
            self._fast = shown
        elif self._fast is not None and full is None:
            self._find_sensors(self._fast, now)
            self._fast, self._looks_for_sensors = None, False
        for number, other in enumerate(self._others):
            percent = _value(shown, other.control)
            before = other.percent
            slower = before is not None and (percent or 0.0) < before - _SLOWER_PERCENT
            if other.held and self._good.lost(
                f"percent {number}", now, good=not slower
            ):
                return self._ran_along(other, "slowed down")
            if number in self._let_be:
                continue
            # A curve of its own may well stop it, but nothing may stop a pump.
            may_stop = slower and other.danger != "pump"
            stopped = _value(shown, other.speed_sensor) == 0 and not may_stop
            lost = self._good.lost(f"speed {number}", now, good=not stopped)
            if lost and other.danger:
                return self._ran_along(other, "stopped")
            if lost:
                self._standing.setdefault(number, now)
            if number in self._standing and self._judge(number, shown, now):
                return self._ran_along(other, "stopped")
        return None

    def _find_sensors(self, fast: Shown, now: float) -> None:
        """Of the tested fans that nobody paired and whose guessed sensor did not get
        faster with them. Others did: if not more than these fans, they are theirs."""

        def got_faster(sensor: str | None, before: float) -> bool:
            return (_value(fast, sensor) or 0.0) > max(before, 1.0) * _FASTER

        wrong = {
            name: sensor
            for name, sensor in self._unpaired.items()
            if not got_faster(sensor, self._tested.get(sensor, 0.0))
        }
        found = [
            number
            for number, other in enumerate(self._others)
            if not (other.danger or other.paired)
            and got_faster(other.speed_sensor, other.rpm)
            and (_value(fast, other.control) or 0.0)
            <= (other.percent or 0.0) + _SLOWER_PERCENT
        ]
        if not 0 < len(found) <= len(wrong):
            return
        for number in found:
            other = self._others[number]
            self._let_be[number] = "along"
            if other.speed_sensor is not None:
                self._tested[other.speed_sensor] = other.rpm
        for sensor in wrong.values():
            rpm = self._tested.pop(sensor, 0.0)
            if (seen := fast.get(sensor)) is not None and rpm:
                # Somebody else's, whose number nobody knows.
                self._others.append(shown_only(seen, rpm, air_cooled=self._air_cooled))
                self._good.lost(f"speed {len(self._others) - 1}", now, good=True)

    def _judge(self, number: int, shown: Shown, now: float) -> bool:
        """Whether it runs along, or nobody has found out for too long."""
        full = self._full_since
        if full is None or now - full < _TURNS_AFTER_S:
            return now - self._standing[number] >= _FIND_OUT_S
        other = self._others[number]
        rpm = _value(shown, other.speed_sensor) or 0.0
        same = any(
            _alike(other.rpm, before) and _alike(rpm, _value(shown, sensor) or 0.0)
            for sensor, before in self._tested.items()
        )
        if rpm and not same:
            return True
        # A board can show one fan twice, through two of its chips. Nothing tells that
        # from a second fan of the same kind on the same connector.
        self._let_be[number] = "along" if rpm else "rests"
        del self._standing[number]
        return False

    def _ran_along(self, other: Unticked, what: str) -> str:
        text = (
            f"The test stopped because {other.name} {what}. You did not "
            "select it, but it seems to be linked to a fan that you did "
            "select. Test fewer fans at a time to find out which one, "
            "then leave that fan out."
        )
        if other.danger or not self._unpaired:
            return text
        listed = " or ".join(self._unpaired)
        return (
            f"{text} If it is actually {listed}, pair that fan with its "
            "speed sensor in FanControl."
        )


def _alike(one: float, other: float) -> bool:
    return abs(one - other) <= _SAME_RPM * max(one, other)


def _value(shown: Shown, identifier: str | None) -> float | None:
    sensor = None if identifier is None else shown.get(identifier)
    return None if sensor is None else sensor.value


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

    def __init__(
        self,
        guards: Sequence[Temperature],
        now: float,
        limits_under_load: Mapping[str, float],
    ) -> None:
        """limits_under_load: in a test that runs a load, the usual limits. Empty in any
        other, where a processor has no reason to hold itself."""
        self._processors = processors(guards)
        self._limits = limits_under_load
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
                    "The test stopped because the CPU temperature in FanControl "
                    "is stuck: the CPU load went up but the temperature did not "
                    "change. Restart FanControl, check that the temperature "
                    "changes, then start again."
                )
        return None

    def _has_more_to_do(self, processor: str, shown: Shown) -> bool:
        """A processor under load and near its limit has that by its usage, where
        FanControl shows it. The other signs then only add to a smaller rise of it."""
        celsius = self._value.get(processor)
        held_from = self._limits.get(processor, math.inf) - _HELD_BELOW_C
        held = celsius is not None and celsius >= held_from
        levels = self._levels[processor]
        risen = False
        usage: float | None = None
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
            if sensor.kind == "UsagePercent":
                usage = max(rise, usage or 0.0)
        return risen and (not held or usage is None or usage >= _MORE_USAGE)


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
