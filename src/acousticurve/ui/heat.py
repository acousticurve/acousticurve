"""The temperatures: what people read, and whether they allow a test."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from ..fancontrol.model import Readings, Temperature
from ..fancontrol.warmth import (
    NO_CPU_HELP,
    Part,
    by_part,
    part_of,
    starts_below_c,
    too_warm,
    why_unprotected,
)
from ..units import format_temperature
from .pages import HeatRow

_LONG_S = 600.0
ON_BOARD = "Motherboard"
"""The group of its sensors."""
_BAR_ENDS_C = 100.0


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
    can_retry: bool = False
    """It goes only after a change in FanControl and a new look at it."""


def heat_rows(
    temperatures: Sequence[Temperature],
    now: Readings | None,
    *,
    fahrenheit: bool,
    limit_words: str = "Fans at full speed at",
) -> tuple[HeatRow, ...]:
    """limit_words: what happens at the limit, before the number."""
    rows: list[HeatRow] = []
    for part, sensors in by_part(temperatures):
        hottest = max(sensors, key=lambda t: _nearness(t, now))
        value = _value(hottest, now)
        limit = format_temperature(hottest.limit_c, fahrenheit=fahrenheit)
        rows.append(
            HeatRow(
                part.name,
                format_temperature(value, fahrenheit=fahrenheit),
                along_bar(value or 0.0),
                along_bar(hottest.limit_c),
                f"{limit_words} {limit}",
                ", ".join(t.name for t in sensors),
                too_warm(hottest, value),
                _group(part),
            )
        )
    return tuple(rows)


def _group(part: Part) -> str:
    if part.board is not None:
        return ON_BOARD
    return "" if part.known else "Others"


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
    for part, sensors in by_part(temperatures)[:2]:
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
    if (why := why_unprotected(temperatures, now.temperatures)) is not None:
        note = "The test needs a CPU temperature."
        return Obstacle(
            "No CPU temperature", why, NO_CPU_HELP, "", note, can_retry=True
        )
    worst = max(temperatures, key=lambda t: _nearness(t, now))
    if not too_warm(worst, _value(worst, now)):
        return None
    part = part_of(worst)
    reading = format_temperature(_value(worst, now), fahrenheit=fahrenheit)
    below = format_temperature(starts_below_c(worst), fahrenheit=fahrenheit)
    busy = " Something is keeping the PC under load. Check Task Manager."
    wrong = ""
    if part.board is not None and not worst.guarded:
        wrong = (
            " If the sensor cannot be right, press Remove the limit beside "
            f"{part.name} under Temperature limits."
        )
    return Obstacle(
        f"{part.short} too hot to test",
        f"{_start(part)} is at {reading}.",
        f"The test can start below {below}.",
        ("Close games and other demanding programs, then wait a few minutes.")
        + (busy if warm_for_s >= _LONG_S else "")
        + wrong,
        f"You can start once {part.in_text} is below {below}.",
    )


def _start(part: Part) -> str:
    return part.in_text[0].upper() + part.in_text[1:]


def _value(temperature: Temperature, now: Readings | None) -> float | None:
    return None if now is None else now.temperatures.get(temperature.identifier)


def _nearness(temperature: Temperature, now: Readings | None) -> float:
    """To the limit. Of like parts, which share a limit, the hottest is nearest."""
    value = _value(temperature, now)
    return -math.inf if value is None else value - temperature.limit_c


def along_bar(celsius: float) -> float:
    return min(max(celsius / _BAR_ENDS_C, 0.0), 1.0)
