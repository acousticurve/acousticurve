"""Whether to average a temperature, and for how long, so fans ignore its spikes."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from ..dsp.arrays import Floats
from ..measure.cooling_model import TemperatureLog
from .config import identifier, objects, section_of

SHORTEST_S = 2
LONGEST_S = 60
_TURN_C = 3.0
_RARE_PER_HOUR = 12.0
"""One turn in five minutes: nobody minds a fan that follows it."""
_LONGER = 1.5
_LITTLE = 0.15
"""Making the average longer by half must remove at least this share of the turns."""
_MOST_DELAY_C = 2.0

_SUDDEN_S = 5.0
_SUDDEN_C = 3.0
_CHIP_S = 10.0
"""After this a chip has followed its load, and only the cooler still warms."""
_SLOPE_S = 30.0
_LEFT_C = 1.0
"""Less than this does not tell how quickly a cooler warms."""

_ROOM_C = 5.0
"""So far below the limit a part has to stay while the fans do not react yet."""
_WARMER_START_C = 10.0
"""Everyday use may be this much warmer than the test was before the load started."""
_HOT_ROOM_C = 5.0
"""The room may be this much warmer than during the test."""
_CATCHES_UP = 1.5
"""The average has all of a jump after its own length. It then still lags behind the
cooler by half of it."""

type Why = Literal["jumps", "spikes", "calm", "no gain", "too quick", "not measured"]
"""Averaged because it is a chip, which jumps with its load, or because of spikes in
everyday use. Or not averaged because: it is calm enough; averaging removes too few
turns; it warms so quickly, or has so little room below its limit, that any delay
costs too much; there is no recording of a starting load, or of everyday use for a part
that does not jump."""


@dataclass(frozen=True)
class Averaging:
    """The choice for one temperature, and the numbers behind it."""

    seconds: int | None
    why: Why
    turns_per_hour: float = 0.0
    """How often it goes up or down by 3 degrees in everyday use."""
    averaged_turns_per_hour: float = 0.0
    warming_c_per_s: float = 0.0
    """After a load starts, without the first jump, which no fan can prevent."""
    delay_c: float = 0.0
    """How much warmer it gets before the fans react, because of the averaging."""
    longest_s: int = 0
    """A longer average could let it get too warm."""


@dataclass(frozen=True)
class FullLoad:
    """How warm a part gets in the end under the load that warms it most."""

    fast_c: float
    """With every fan at full speed."""
    quiet_c: float
    """With every fan at its quiet speed."""


@dataclass(frozen=True)
class ExistingSensor:
    identifier: str
    seconds: float


def choose_averaging(
    sensor: str,
    everyday: TemperatureLog,
    load_rises: Sequence[TemperatureLog],
    limit_c: float | None = None,
    full_load: FullLoad | None = None,
) -> Averaging:
    """A chip gets the longest average that is safe: the longer, the calmer the fans.
    Other parts get one only if everyday use showed that they need it."""
    values = _readings(everyday, sensor)
    warming = _warming(sensor, load_rises)
    if warming is None:
        return Averaging(None, "not measured")
    longest = LONGEST_S
    while longest >= SHORTEST_S and not _is_safe(
        longest, sensor, values, load_rises, warming, limit_c, full_load
    ):
        longest -= 1
    jumps = heats_suddenly(sensor, load_rises)
    if len(values) < 2 and not jumps:
        return Averaging(None, "not measured")
    hours = len(values) * everyday.interval_s / 3600

    def turns_after(seconds: float) -> float:
        if len(values) < 2:
            return 0.0
        window = max(1, round(seconds / everyday.interval_s))
        return count_turns(moving_average(values, window)) / hours

    before = turns_after(0)
    if jumps:
        if longest < SHORTEST_S:
            return Averaging(None, "too quick", before, before, warming)
        return Averaging(
            longest,
            "jumps",
            before,
            turns_after(longest),
            warming,
            warming * longest / 2,
            longest,
        )
    if before < _RARE_PER_HOUR:
        return Averaging(None, "calm", before, before, warming)

    wanted = LONGEST_S
    # From the longest down: a very short average may do nothing yet, which must not
    # look like the point from which a longer one gains little.
    while wanted > SHORTEST_S:
        turns = turns_after(wanted - 1)
        longer = turns_after((wanted - 1) * _LONGER)
        if turns >= _RARE_PER_HOUR and longer < turns * (1 - _LITTLE):
            break
        wanted -= 1
    seconds = min(wanted, longest)
    after = turns_after(seconds)
    if seconds < SHORTEST_S or after > before * (1 - _LITTLE):
        why = "no gain" if seconds == wanted else "too quick"
        return Averaging(None, why, before, before, warming)
    return Averaging(
        seconds, "spikes", before, after, warming, warming * seconds / 2, longest
    )


def _is_safe(
    seconds: int,
    sensor: str,
    everyday: Floats,
    load_rises: Sequence[TemperatureLog],
    warming: float,
    limit_c: float | None,
    full_load: FullLoad | None,
) -> bool:
    """Whether fans that react so late cost little, or the part stays cool meanwhile."""
    faster = 1.0
    if limit_c is not None and full_load is not None:
        faster = _faster_with_quiet_fans(sensor, load_rises, full_load)
        left = limit_c - _HOT_ROOM_C - full_load.fast_c
        if warming * faster * seconds / 2 > left:
            return False
    if warming * faster * seconds / 2 < _MOST_DELAY_C:
        return True
    if limit_c is None:
        return False
    return all(
        _warmest(seconds, _readings(rise, sensor), rise.interval_s, everyday, faster)
        <= limit_c - _ROOM_C
        for rise in load_rises
        if len(_readings(rise, sensor))
    )


def _faster_with_quiet_fans(
    sensor: str, load_rises: Sequence[TemperatureLog], full_load: FullLoad
) -> float:
    """The cooler has further to go with quiet fans than in the test, and gets there
    about as soon, so it warms so many times faster."""
    more = max(full_load.quiet_c - full_load.fast_c, 0.0)
    shares = [1.0]
    for rise in load_rises:
        values = _readings(rise, sensor)
        jump = _jump(values, rise.interval_s)
        if jump is None:
            continue
        followed = jump[0] + round((_SUDDEN_S + _CHIP_S) / rise.interval_s)
        cooler = float(np.max(values)) - float(values[min(followed, len(values) - 1)])
        shares.append(1 + more / max(cooler, _LEFT_C))
    return max(shares)


def _warmest(
    seconds: int, rise: Floats, interval_s: float, everyday: Floats, faster: float = 1.0
) -> float:
    """What the part reaches before the fans react, if its load starts in everyday use.

    faster: how many times faster than in the test its cooler warms.
    """
    jump = _jump(rise, interval_s)
    rate = _slow_rate(rise, interval_s)
    if jump is None or rate is None:
        return math.inf
    at, gain = jump
    followed = (
        at + round((_SUDDEN_S + _CHIP_S) / interval_s) if gain >= _SUDDEN_C else 0
    )
    if followed >= len(rise):
        return math.inf
    warmer = _WARMER_START_C
    if len(everyday):
        before = float(np.median(rise[: at + 1]))
        warmer = max(warmer, float(np.median(everyday)) - before)
    return float(rise[followed]) + warmer + rate * faster * seconds * _CATCHES_UP


def find_averaged_sensor(
    config: Mapping[str, object], sensor: str, choice: Averaging
) -> ExistingSensor | None:
    """The user's own averaged sensor that fits best, if any does."""
    if choice.seconds is None:
        return None
    fitting: list[ExistingSensor] = []
    for item in objects(section_of(config), "CustomSensors"):
        own = identifier(item)
        seconds = item.get("SelectedTime")
        if (
            own.startswith("Time/")
            and identifier(item.get("SelectedTempSource")) == sensor
            and isinstance(seconds, int | float)
            and choice.seconds / _LONGER <= seconds <= choice.seconds * _LONGER
            and seconds <= choice.longest_s
        ):
            fitting.append(ExistingSensor(own, seconds))
    wanted = choice.seconds
    return min(fitting, key=lambda s: abs(s.seconds - wanted), default=None)


def heats_suddenly(sensor: str, load_rises: Sequence[TemperatureLog]) -> bool:
    """True for chips, False for parts such as memory and drives. Unknown is True."""
    jumps = [
        jump[1]
        for rise in load_rises
        if (jump := _jump(_readings(rise, sensor), rise.interval_s)) is not None
    ]
    return not jumps or max(jumps) >= _SUDDEN_C


def count_turns(values: Floats, by: float = _TURN_C) -> int:
    """How often it changes direction, ignoring changes smaller than by."""
    turns = 0
    direction = 0
    low = high = float(values[0])
    for value in values.tolist():
        low, high = min(low, value), max(high, value)
        if direction >= 0 and value <= high - by:
            turns += direction != 0
            direction, low = -1, value
        elif direction <= 0 and value >= low + by:
            turns += direction != 0
            direction, high = 1, value
    return turns


def moving_average(values: Floats, window: int) -> Floats:
    """Over the last readings, as FanControl does it; shorter at the start."""
    total = np.concatenate([[0.0], np.cumsum(values)])
    end = np.arange(1, len(values) + 1)
    start = np.maximum(end - window, 0)
    averaged: Floats = (total[end] - total[start]) / (end - start)
    return averaged


def _readings(log: TemperatureLog, sensor: str) -> Floats:
    values: Floats = log.values.get(sensor, np.zeros(0))
    return values[np.isfinite(values)]


def _warming(sensor: str, load_rises: Sequence[TemperatureLog]) -> float | None:
    """The fastest that any load warms it, in degrees a second."""
    rates = [
        rate
        for rise in load_rises
        if (rate := _slow_rate(_readings(rise, sensor), rise.interval_s)) is not None
    ]
    return max(rates, default=None)


def _jump(values: Floats, interval_s: float) -> tuple[int, float] | None:
    """Where it rises most within a few seconds, and by how much."""
    span = max(1, round(_SUDDEN_S / interval_s))
    if len(values) <= span:
        return None
    gains = values[span:] - values[:-span]
    at = int(np.argmax(gains))
    return at, float(gains[at])


def _slow_rate(values: Floats, interval_s: float) -> float | None:
    jump = _jump(values, interval_s)
    if jump is None:
        return None
    at, gain = jump
    if gain >= _SUDDEN_C:
        values = values[at + round((_SUDDEN_S + _CHIP_S) / interval_s) :]
    span = round(_SLOPE_S / interval_s)
    smooth = moving_average(values, max(1, round(_SUDDEN_S / interval_s)))
    if len(smooth) <= span:
        return None
    seen = max(0.0, float(np.max(smooth[span:] - smooth[:-span])) / _SLOPE_S)
    return max(seen, _rate_at_start(smooth, interval_s) if gain >= _SUDDEN_C else 0.0)


def _rate_at_start(smooth: Floats, interval_s: float) -> float:
    """How quickly the cooler warmed when the load started. A small one is nearly done
    by the time that the chip has followed, so this is worked out from what was left."""
    ends_at = float(np.median(smooth[-round(_SLOPE_S / interval_s) :]))
    left = ends_at - float(smooth[0])
    if left < _LEFT_C:
        return 0.0
    half = int(np.argmax(smooth >= smooth[0] + left / 2)) * interval_s
    lasts_s = max(half, 1.0) / math.log(2)
    return left / lasts_s * math.exp((_SUDDEN_S + _CHIP_S) / lasts_s)
