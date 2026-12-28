"""One fan's result as a sentence, a chart and notes."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from ..advice import header_advice
from ..analysis import FanResult, StepResult
from ..dsp.badspeeds import BadRange
from ..dsp.thresholds import Thresholds
from ..fancontrol.model import UnusedHeader
from .state import level_unit

_NO_SIGNAL_DB = -150.0
"""Lower than any microphone's own noise: that step was muted."""


@dataclass(frozen=True)
class FanView:
    name: str
    sentence: str
    percent: list[float]
    level_db: list[float]
    hidden_percent: list[float]
    """Speeds the background hides: the fan is at most as loud as shown."""
    hidden_level_db: list[float]
    hums: list[tuple[float, float]]
    """From and to, in percent, for shading."""
    level_limits: tuple[float, float]
    notes: list[str]
    worth_trying: list[str]


def fan_view(
    fan: FanResult,
    unused: Sequence[UnusedHeader] = (),
    offset_db: float | None = None,
) -> FanView:
    offset = offset_db or 0.0
    steps = [s for s in fan.steps if s.level_db > _NO_SIGNAL_DB]
    heard = [s for s in steps if not s.at_background]
    hidden = [s for s in steps if s.at_background]
    return FanView(
        fan.name,
        _sentence(fan),
        [s.percent for s in heard],
        [s.level_db + offset for s in heard],
        [s.percent for s in hidden],
        [s.level_db + offset for s in hidden],
        [_shaded(b, [s.percent for s in fan.steps]) for b in fan.bad],
        _limits([s.level_db + offset for s in steps]),
        _notes(fan),
        header_advice(fan, unused),
    )


def loudness_label(offset_db: float | None) -> str:
    return f"Loudness, {level_unit(offset_db)}"


def _sentence(fan: FanResult) -> str:
    if fan.bad:
        speeds = _speeds([(b.low_percent, b.high_percent) for b in fan.bad])
        return f"{fan.name} hums at {speeds}"
    if len(_turning(fan.steps)) < Thresholds().min_trend_steps:
        return f"Too few speeds to tell if {fan.name} hums"
    return "No humming speeds found"


def _turning(steps: Sequence[StepResult]) -> list[StepResult]:
    """The steps the analysis could judge: without those where the fan stood still."""
    has_rpm = any(s.rpm for s in steps)
    return [s for s in steps if s.rpm or not has_rpm]


def _speeds(ranges: Sequence[tuple[float, float]]) -> str:
    *others, last = [
        f"{low:g} %" if low == high else f"{low:g}-{high:g} %" for low, high in ranges
    ]
    return f"{', '.join(others)} and {last}" if others else last


def _pulsing(steps: Sequence[StepResult]) -> list[tuple[float, float]]:
    ranges: list[tuple[float, float]] = []
    previous = False
    for step in steps:
        if step.pulses:
            start = ranges.pop()[0] if previous else step.percent
            ranges.append((start, step.percent))
        previous = bool(step.pulses)
    return ranges


def _shaded(bad: BadRange, percents: Sequence[float]) -> tuple[float, float]:
    """Halfway to the neighbouring speeds, so that a single one can be seen."""
    below = max((p for p in percents if p < bad.low_percent), default=bad.low_percent)
    above = min((p for p in percents if p > bad.high_percent), default=bad.high_percent)
    return (below + bad.low_percent) / 2, (above + bad.high_percent) / 2


def _limits(levels: Sequence[float]) -> tuple[float, float]:
    if not levels:
        return -100.0, 0.0
    low = math.floor((min(levels) - 2) / 5) * 5
    return float(low), float(math.ceil((max(levels) + 2) / 5) * 5)


def _notes(fan: FanResult) -> list[str]:
    notes = list(fan.notes)
    if 2 * sum(s.at_background for s in fan.steps) > len(fan.steps):
        notes.append(
            "The room was louder than this fan at most speeds, so a hum can be missed."
        )
    notes += [
        f"A tone at {t.freq_hz:.0f} Hz was heard once. "
        "It may be something else in the room."
        for t in fan.fixed
        if not t.confirmed
    ]
    notes += [
        f"A tone at {t.freq_hz:.0f} Hz is there at most speeds, so no speed avoids it."
        for t in fan.unavoidable
    ]
    if pulsing := _pulsing(fan.steps):
        notes.append(
            f"Two fans on this header pulse against each other at {_speeds(pulsing)}."
        )
    return notes
