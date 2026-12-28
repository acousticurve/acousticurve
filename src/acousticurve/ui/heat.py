"""The temperatures: what people read, and whether they allow a test."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from ..fancontrol.model import Readings, Temperature
from ..fancontrol.warmth import (
    NO_TEMPERATURE,
    Part,
    part_of,
    starts_below_c,
    too_warm,
)
from ..units import format_temperature
from .pages import HeatRow

_LONG_S = 600.0
_BAR_ENDS_C = 100.0
_ORDER = ("CPU", "Graphics card", "Memory")


@dataclass(frozen=True)
class Obstacle:
    """Why the temperatures do not allow a test now."""

    short: str
    """For the lower left corner."""
    fact: str
    text: str
    help: str
    note: str
    """For beside a button that waits."""


def heat_rows(
    temperatures: Sequence[Temperature], now: Readings | None, *, fahrenheit: bool
) -> tuple[HeatRow, ...]:
    rows: list[HeatRow] = []
    for part, sensors in _parts(temperatures):
        hottest = max(sensors, key=lambda t: _nearness(t, now))
        value = _value(hottest, now)
        limit = format_temperature(hottest.limit_c, fahrenheit=fahrenheit)
        rows.append(
            HeatRow(
                part.name,
                format_temperature(value, fahrenheit=fahrenheit),
                _along_bar(value or 0.0),
                _along_bar(hottest.limit_c),
                f"Fans at full speed from {limit}",
                ", ".join(t.name for t in sensors),
                too_warm(hottest, value),
                "" if part.known else "Others",
            )
        )
    return tuple(rows)


def heat_text(
    temperatures: Sequence[Temperature],
    now: Readings | None,
    *,
    fahrenheit: bool,
    long: bool = False,
) -> str:
    """Two of them, such as "CPU 45 °C · Graphics 40 °C"."""
    if now is None:
        return ""
    found: list[str] = []
    for part, sensors in _parts(temperatures)[:2]:
        value = _value(max(sensors, key=lambda t: _nearness(t, now)), now)
        reading = format_temperature(value, fahrenheit=fahrenheit)
        name = part.short
        if long:
            name = part.in_text.removeprefix("the ") if found else part.name
        found.append(f"{name} {reading}")
    return (", " if long else " · ").join(found)


def obstacle(
    temperatures: Sequence[Temperature],
    now: Readings | None,
    fahrenheit: bool,
    warm_for_s: float,
) -> Obstacle | None:
    """By the test's own rule. warm_for_s: how long it has been too warm already."""
    if now is None:
        return None
    if not temperatures:
        return _no_reading(NO_TEMPERATURE)
    for temperature in temperatures:
        if _value(temperature, now) is None:
            return _no_reading(
                f"{_start(part_of(temperature))} shows no temperature right now, "
                "so the fans cannot be slowed safely."
            )
    worst = max(temperatures, key=lambda t: _nearness(t, now))
    if not too_warm(worst, _value(worst, now)):
        return None
    part = part_of(worst)
    reading = format_temperature(_value(worst, now), fahrenheit=fahrenheit)
    below = format_temperature(starts_below_c(worst), fahrenheit=fahrenheit)
    busy = " Something keeps the PC busy. Task Manager shows what."
    return Obstacle(
        f"{part.short} too warm to test",
        f"{_start(part)} is at {reading}.",
        f"The test starts below {below}.",
        "Close games and other heavy programs, then wait a few minutes."
        + (busy if warm_for_s >= _LONG_S else ""),
        f"You can start once {part.in_text} is below {below}.",
    )


def _no_reading(text: str) -> Obstacle:
    return Obstacle(
        "No temperature to watch",
        "",
        text,
        "",
        "The test needs a temperature to watch.",
    )


def _start(part: Part) -> str:
    return part.in_text[0].upper() + part.in_text[1:]


def _parts(temperatures: Sequence[Temperature]) -> list[tuple[Part, list[Temperature]]]:
    groups: dict[Part, list[Temperature]] = {}
    for temperature in temperatures:
        groups.setdefault(part_of(temperature), []).append(temperature)

    def place(part: Part) -> int:
        return _ORDER.index(part.name) if part.known else len(_ORDER)

    return [(part, groups[part]) for part in sorted(groups, key=place)]


def _value(temperature: Temperature, now: Readings | None) -> float | None:
    return None if now is None else now.temperatures.get(temperature.identifier)


def _nearness(temperature: Temperature, now: Readings | None) -> float:
    """To the limit. Of like parts, which share a limit, the hottest is nearest."""
    value = _value(temperature, now)
    return -math.inf if value is None else value - temperature.limit_c


def _along_bar(celsius: float) -> float:
    return min(max(celsius / _BAR_ENDS_C, 0.0), 1.0)
