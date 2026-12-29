"""The temperatures during a sound test, ready to draw."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ..measure.heat_history import HeatHistory, HeatPhase, PartHeat, PhaseKind
from ..units import format_temperature
from .pages import HeatBand, HeatChart, HeatKey, HeatLine
from .state import number_of


@dataclass(frozen=True)
class ChartWords:
    """What the bands behind the lines stand for."""

    phases: Mapping[PhaseKind, str] = field(
        default_factory=lambda: {
            "full speed": "Selected fans at full speed",
            "off": "Selected fans stopped",
            "slow": "Selected fans stopped or slow",
            "break": "Test resumed later",
        }
    )
    fan: str = "Fan name: the fan being measured"
    always: tuple[PhaseKind, ...] = ("full speed", "off", "fan")
    """In the key also before there is such a band."""


SOUND_TEST = ChartWords()
_WORDS_C = 8.0
"""Above where the guard starts, for the words there."""
_ENDS_MIN = (5, 10, 15, 20, 30, 45, 60, 90, 120)
"""Of the chart while it grows, so that it does not change its scale all the time."""
_BETWEEN_TIMES_MIN = (1, 2, 5, 10, 15, 30, 60, 120)
_MOST_TIMES = 6

NO_READING = HeatChart(
    minutes=(),
    lines=(),
    bands=(),
    present="",
    guards=(),
    speeds_up_from=None,
    limits=(0.0, 100.0),
    levels=(),
    unit="",
    until=1.0,
    times=(),
    key=(),
    spoken="Temperatures. No reading yet.",
)


def heat_chart(
    history: HeatHistory,
    *,
    fahrenheit: bool,
    live: bool = False,
    going: bool = False,
    spoken: str = "",
    words: ChartWords = SOUND_TEST,
    limit: tuple[str, float] | None = None,
) -> HeatChart:
    """live: the chart still grows. going: so does its last phase.

    limit: what to call a line at this temperature, instead of the one from which the
    overheat protection speeds up the fans.
    """
    parts = _read(history)
    if not parts:
        return NO_READING
    lines = tuple(
        HeatLine(
            part.name,
            format_temperature(part.celsius[-1], fahrenheit=fahrenheit),
            tuple(
                None if c is None else _degrees(c, fahrenheit=fahrenheit)
                for c in part.celsius
            ),
        )
        for part in parts
    )
    guard = next((p.guard_from_c for p in parts if p.name == "CPU"), None)
    line_text = HeatChart.line_text
    if limit is not None:
        line_text, guard = limit
    shown = [v for line in lines for v in line.values if v is not None]
    if guard is not None:
        shown.append(_degrees(guard + _WORDS_C, fahrenheit=fahrenheit))
    levels = _levels(shown, 20 if fahrenheit else 10)
    until = history.end_s / 60
    if live:
        until = next((float(end) for end in _ENDS_MIN if end >= until), _hours(until))
    bands = tuple(_band(phase, words) for phase in history.phases)
    return HeatChart(
        minutes=tuple(at / 60 for at in history.at_s),
        lines=lines,
        bands=bands,
        present=bands[-1].name if going and bands else "",
        guards=tuple(at / 60 for at in history.guards_s),
        speeds_up_from=None
        if guard is None
        else _degrees(guard, fahrenheit=fahrenheit),
        limits=(levels[0], levels[-1]),
        levels=levels,
        unit="°F" if fahrenheit else "°C",
        until=until or 1.0,
        times=_times(until),
        key=_key(history, words),
        spoken=spoken,
        line_text=line_text,
    )


def spoken_now(
    history: HeatHistory, *, fahrenheit: bool, words: ChartWords = SOUND_TEST
) -> str:
    phase = ""
    if history.phases:
        now = history.phases[-1]
        text = f"measuring {now.fan}"
        if now.kind != "fan":
            text = words.phases[now.kind]
            text = text[0].lower() + text[1:]
        phase = f" Now: {text}."
    readings = ", ".join(
        f"{p.name} {format_temperature(p.celsius[-1], fahrenheit=fahrenheit)}"
        for p in _read(history)
    )
    return f"Temperatures.{phase} {readings or 'No reading yet'}."


def spoken_whole(history: HeatHistory, *, fahrenheit: bool) -> str:
    ranges: list[str] = []
    for part in _read(history):
        known = [c for c in part.celsius if c is not None]
        low, high = (
            format_temperature(c, fahrenheit=fahrenheit)
            for c in (min(known), max(known))
        )
        least = "" if low == high else f"{low.split()[0]} to "
        ranges.append(f"{part.name} at {least}{high}")
    minutes = number_of(max(1, round(history.end_s / 60)), "minute")
    text = (
        f"Temperatures during the test, {minutes}. The chart shows {', '.join(ranges)}."
    )
    if times := len(history.guards_s):
        often = "once" if times == 1 else f"{times} times"
        text += f" The fans were sped up {often} because a part got too hot."
    return text


def _read(history: HeatHistory) -> list[PartHeat]:
    """A graphics card that sleeps through the test, for example, has no line."""
    return [p for p in history.parts if any(c is not None for c in p.celsius)]


def _band(phase: HeatPhase, words: ChartWords) -> HeatBand:
    return HeatBand(
        "off" if phase.kind == "slow" else phase.kind,
        phase.start_s / 60,
        phase.end_s / 60,
        phase.fan if phase.kind == "fan" else words.phases[phase.kind],
    )


def _key(history: HeatHistory, words: ChartWords) -> tuple[HeatKey, ...]:
    kinds = {phase.kind for phase in history.phases}
    shown = kinds.union(words.always)
    key: list[HeatKey] = []
    if "full speed" in shown:
        key.append(HeatKey("full speed", words.phases["full speed"]))
    if not shown.isdisjoint(("off", "slow")):
        key.append(HeatKey("off", words.phases["slow" if "slow" in kinds else "off"]))
    if "fan" in shown:
        key.append(HeatKey("fan", words.fan))
    if history.guards_s:
        key.append(HeatKey("guard", "Too hot: fans sped up"))
    if "break" in kinds:
        key.append(HeatKey("break", words.phases["break"]))
    return tuple(key)


def _degrees(celsius: float, *, fahrenheit: bool) -> float:
    return round(celsius * 9 / 5 + 32, 1) if fahrenheit else celsius


def _levels(values: Sequence[float], step: int) -> tuple[float, ...]:
    """Round ones, with no value on the lowest or the highest."""
    low = math.ceil(min(values) / step) - 1
    high = math.floor(max(values) / step) + 1
    return tuple(float(step * i) for i in range(low, high + 1))


def _hours(minutes: float) -> float:
    return math.ceil(minutes / 60) * 60.0


def _times(until: float) -> tuple[float, ...]:
    between = next(
        (b for b in _BETWEEN_TIMES_MIN if until / b <= _MOST_TIMES),
        _BETWEEN_TIMES_MIN[-1],
    )
    return tuple(float(between * i) for i in range(math.floor(until / between) + 1))
