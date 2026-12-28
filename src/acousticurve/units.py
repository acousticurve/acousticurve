"""Temperatures for people to read. Everywhere else in the app they are Celsius."""

from typing import Literal

type TemperatureUnit = Literal["same", "celsius", "fahrenheit"]
"""What the user chose; "same" is whatever FanControl shows."""


def shows_fahrenheit(unit: TemperatureUnit, *, fancontrol: bool) -> bool:
    """fancontrol: whether FanControl itself shows Fahrenheit."""
    return fancontrol if unit == "same" else unit == "fahrenheit"


def format_temperature(celsius: float | None, *, fahrenheit: bool) -> str:
    if celsius is None:
        return "no reading"
    if fahrenheit:
        return f"{round(celsius * 9 / 5 + 32)} °F"
    return f"{round(celsius)} °C"
