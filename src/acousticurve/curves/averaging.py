"""Whether to average a temperature, and for how long, so fans ignore its spikes."""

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

type Why = Literal["spikes", "calm", "no gain", "too quick", "not measured"]
"""Averaged because of spikes, or not averaged because: it is calm enough; averaging
removes too few turns; it warms so quickly that any delay costs too much; there is no
recording of everyday use or of a starting load."""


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


@dataclass(frozen=True)
class ExistingSensor:
    identifier: str
    seconds: float


def choose_averaging(
    sensor: str, everyday: TemperatureLog, load_rises: Sequence[TemperatureLog]
) -> Averaging:
    values = _readings(everyday, sensor)
    warming = _warming(sensor, load_rises)
    if len(values) < 2 or warming is None:
        return Averaging(None, "not measured")
    hours = len(values) * everyday.interval_s / 3600

    def turns_after(seconds: float) -> float:
        window = max(1, round(seconds / everyday.interval_s))
        return count_turns(moving_average(values, window)) / hours

    before = count_turns(values) / hours
    if before < _RARE_PER_HOUR:
        return Averaging(None, "calm", before, before, warming)

    seconds = LONGEST_S
    # From the longest down: a very short average may do nothing yet, which must not
    # look like the point from which a longer one gains little.
    while seconds > SHORTEST_S:
        turns = turns_after(seconds - 1)
        longer = turns_after((seconds - 1) * _LONGER)
        if turns >= _RARE_PER_HOUR and longer < turns * (1 - _LITTLE):
            break
        seconds -= 1
    wanted = seconds
    while seconds >= SHORTEST_S and warming * seconds / 2 >= _MOST_DELAY_C:
        seconds -= 1
    after = turns_after(seconds)
    if seconds < SHORTEST_S or after > before * (1 - _LITTLE):
        why = "no gain" if seconds == wanted else "too quick"
        return Averaging(None, why, before, before, warming)
    return Averaging(seconds, "spikes", before, after, warming, warming * seconds / 2)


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
            and choice.warming_c_per_s * seconds / 2 < _MOST_DELAY_C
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
    return max(0.0, float(np.max(smooth[span:] - smooth[:-span])) / _SLOPE_S)
