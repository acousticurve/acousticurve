"""What people can do about a part that came too close to its limit."""

from collections.abc import Mapping, Sequence

from ..fancontrol.model import Temperature
from ..measure.cooling import NEAR_LIMIT
from ..measure.cooling_model import CoolingResult
from ..measure.cooling_together import is_shared
from ..units import format_temperature
from .cooling_limits import highest_limit
from .cooling_results import why_unconfirmed

_COOL_BETTER = (
    "Clean the dust filters and coolers, check that the coolers are mounted firmly, "
    "and test in a cooler room."
)


def too_close(text: str, names: Mapping[str, str]) -> tuple[str, ...] | None:
    """The sensors that such a text of the test is about. None if it is about something
    else, and empty if nobody knows the name in it."""
    if NEAR_LIMIT not in text:
        return None
    named = [sensor for sensor, name in names.items() if name in text]
    # The name of one can be a part of another's.
    longest = max((len(names[sensor]) for sensor in named), default=0)
    return tuple(sensor for sensor in named if len(names[sensor]) == longest)


def can_rise(
    sensors: Sequence[str] | None,
    limits: Mapping[str, float],
    temperatures: Sequence[Temperature],
) -> bool | None:
    """Whether the page lets people set a higher limit for one of these than the test
    had. None if that is not known.

    temperatures: those that FanControl shows now."""
    if sensors is None or not temperatures:
        return None
    highest = {t.identifier: highest_limit(t) for t in temperatures}

    def may(sensor: str) -> bool:
        most = highest.get(sensor)
        return most is not None and limits.get(sensor, most) < most

    if sensors:
        return any(map(may, sensors))
    return None if any(map(may, limits)) else False


def heat_advice(rises: bool | None, then: str = "") -> str:
    """then: how the sentence about a higher limit goes on."""
    if rises:
        return f"Set a higher limit if the part allows it{then}."
    if rises is None:
        return _COOL_BETTER
    return f"AcoustiCurve cannot set its limit any higher. {_COOL_BETTER}"


def limits_help(result: CoolingResult, temperatures: Sequence[Temperature]) -> bool:
    """The new speeds are not confirmed, and a higher limit could change that."""
    sensors = too_close(why_unconfirmed(result), result.names)
    return bool(can_rise(sensors, result.limits, temperatures))


def unconfirmed_advice(
    result: CoolingResult, temperatures: Sequence[Temperature], *, fahrenheit: bool
) -> str:
    """Empty if the check did not end like that."""
    if not (why := why_unconfirmed(result)):
        return ""
    sensors = too_close(why, result.names)
    rises = can_rise(sensors, result.limits, temperatures)
    text = heat_advice(rises, ", then check again")
    if rises or not sensors:
        return text
    return f"{_at_full_speed(result, sensors[0], fahrenheit=fahrenheit)} {text}".strip()


def _at_full_speed(result: CoolingResult, sensor: str, *, fahrenheit: bool) -> str:
    """How much the fans can do for it at all."""
    known = [
        step.temperatures[sensor]
        for step in result.steps
        if step.fan is None and not is_shared(step) and sensor in step.temperatures
    ]
    if not known or sensor not in result.limits:
        return ""
    reached = format_temperature(max(known), fahrenheit=fahrenheit)
    limit = format_temperature(result.limits[sensor], fahrenheit=fahrenheit)
    return f"With all fans at 100%, it reached {reached}. Its limit is {limit}."
