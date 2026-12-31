"""The curve that a fan has now, to show beside its new one."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from .config import as_object, identifier, number, objects, section_of, text
from .plan import Point
from .shape import COLDEST_C
from .speeds import FULL

_HOTTEST_C = 100.0
_USUAL_HYSTERESIS_C = 2.0
_MEASURED_C = 1.0
"""An average may be this much off the temperature that a curve had."""
_HIGHEST_CURVE = 0
_AVERAGE_SENSOR, _HIGHEST_SENSOR = 0, 1


@dataclass(frozen=True)
class _Line:
    """A curve that goes from corner to corner."""

    points: Sequence[Point]
    source: str = ""
    """The temperature that it follows, if any."""
    waits_c: float = 0.0
    """It gets slower only after so much less."""


def current_curve(config: Mapping[str, object], fan: str) -> tuple[Point, ...] | None:
    """Its speed at each temperature with the user's own curve.

    Where it follows several parts, as if all of them had that temperature. None where
    the config does not tell, as with a Sync or a Trigger curve.
    """
    section = section_of(config)
    control = _control(section, fan)
    lines = _lines_of(section, control)
    if not lines:
        return None
    if control.get("ManualControl") is True:
        ((_, by_hand),) = lines[0].points
        return (COLDEST_C, by_hand), (_HOTTEST_C, by_hand)
    corners = {x for line in lines for x, _ in line.points if x > COLDEST_C}
    steps = np.arange(COLDEST_C, _HOTTEST_C + 1).tolist()
    return tuple(
        (x, _allowed(control, max(_at(line, x) for line in lines)))
        for x in sorted({*steps, *corners})
    )


def most_at(
    config: Mapping[str, object], fan: str, temperatures: Mapping[str, float]
) -> float | None:
    """The fastest that the user's own curve may run it at these temperatures. Where one
    of them is missing, at any. None where the config does not tell."""
    section = section_of(config)
    control = _control(section, fan)
    lines = _lines_of(section, control)
    if not lines:
        return None
    speeds: list[float] = []
    for line in lines:
        degrees = _hottest_behind(section, line.source, temperatures)
        speeds.append(
            max(percent for _, percent in line.points)
            if degrees is None
            else _at(line, degrees + line.waits_c + _MEASURED_C)
        )
    by_hand = control.get("ManualControl") is True
    return max(speeds) if by_hand else _allowed(control, max(speeds))


def steady_at(
    config: Mapping[str, object],
    fan: str,
    coolest: Mapping[str, float],
    warmest: Mapping[str, float],
) -> float | None:
    """The speed that the user's own curve gives it at all temperatures from the coolest
    to the warmest. None if that changes, or if the config does not tell."""
    section = section_of(config)
    control = _control(section, fan)
    lines = _lines_of(section, control)
    if not lines:
        return None
    by_hand = control.get("ManualControl") is True
    ends: list[float] = []
    for temperatures, of_unknown in ((coolest, min), (warmest, max)):
        speeds = [
            of_unknown(percent for _, percent in line.points)
            if degrees is None
            else _at(line, degrees)
            for line in lines
            for degrees in (_hottest_behind(section, line.source, temperatures),)
        ]
        ends.append(max(speeds) if by_hand else _allowed(control, max(speeds)))
    return ends[0] if ends[0] == ends[1] else None


def _control(section: Mapping[str, object], fan: str) -> Mapping[str, object]:
    controls = {identifier(c): c for c in objects(section, "Controls")}
    return controls.get(fan, {})


def _lines_of(
    section: Mapping[str, object], control: Mapping[str, object]
) -> list[_Line] | None:
    if control.get("Enable") is not True:
        return None
    if control.get("ManualControl") is True:
        by_hand = number(control, "ManualControlValue", FULL)
        return [_Line([(COLDEST_C, by_hand)])]
    return _lines(section, text(as_object(control.get("SelectedFanCurve")), "Name"), ())


def _at(line: _Line, degrees: float) -> float:
    xs, ys = zip(*line.points, strict=True)
    return float(np.interp(degrees, xs, ys))


def _allowed(control: Mapping[str, object], percent: float) -> float:
    """With the fan's own settings."""
    percent += number(control, "SelectedOffset")
    percent = max(percent, number(control, "MinimumPercent"))
    return min(max(min(percent, number(control, "MaximumPercent", FULL)), 0.0), FULL)


def _lines(
    section: Mapping[str, object], name: str, seen: Collection[str]
) -> list[_Line] | None:
    """The curve is the highest of these. None if it is anything else."""
    curves = {text(c, "Name"): c for c in objects(section, "FanCurves")}
    curve = curves.get(name, {})
    # A curve can also ask for an RPM.
    if name in seen or curve.get("CommandMode") not in (None, 0):
        return None
    if "SelectedFanCurves" in curve:
        if curve.get("SelectedMixFunction") != _HIGHEST_CURVE:
            return None
        joined: list[_Line] = []
        for part in objects(curve, "SelectedFanCurves"):
            found = _lines(section, text(part, "Name"), (*seen, name))
            if found is None:
                return None
            joined += found
        return joined
    if "Percent" in curve:
        return [_Line([(COLDEST_C, number(curve, "Percent"))])]
    source = identifier(curve.get("SelectedTempSource"))
    if not _is_temperature(section, source, ()):
        return None
    timing = as_object(curve.get("HysteresisConfig"))
    waits_c = number(timing, "HysteresisValueDown", _USUAL_HYSTERESIS_C)
    points = _points(curve)
    return [_Line(points, source, waits_c)] if points else None


def _points(curve: Mapping[str, object]) -> list[Point]:
    saved = curve.get("Points")
    if isinstance(saved, list):
        try:
            pairs = [str(point).split(",") for point in saved]
            return sorted((float(x), float(y)) for x, y in pairs)
        except ValueError:
            return []
    linear = (
        ("MinimumTemperature", "MinimumCommand"),
        ("MaximumTemperature", "MaximumCommand"),
    )
    if not all(key in curve for corner in linear for key in corner):
        return []
    return sorted((number(curve, x), number(curve, y)) for x, y in linear)


def _is_temperature(
    section: Mapping[str, object], source: str, seen: Collection[str]
) -> bool:
    """A part's own, or one made of several without changing the degrees."""
    if not source or source in seen or "/fan/" in source or "/control/" in source:
        return False
    sources = _made_of(section, source)
    if sources is None:
        return False
    return all(_is_temperature(section, one, (*seen, source)) for one in sources)


def _made_of(section: Mapping[str, object], source: str) -> list[str] | None:
    """Empty for a part's own. None for one that changes the degrees."""
    custom = {identifier(s): s for s in objects(section, "CustomSensors")}
    if source not in custom:
        return []
    sensor = custom[source]
    if "SelectedTime" in sensor:
        return [identifier(sensor.get("SelectedTempSource"))]
    if sensor.get("SelectedMixFunction") in (_AVERAGE_SENSOR, _HIGHEST_SENSOR):
        return [identifier(s) for s in objects(sensor, "SelectedSensors")] or None
    return None


def _hottest_behind(
    section: Mapping[str, object], source: str, temperatures: Mapping[str, float]
) -> float | None:
    """Of an average too, as this is about the fastest that a fan may run. None if one
    of them is not known."""
    if not (sources := _made_of(section, source)):
        return temperatures.get(source)
    found = [_hottest_behind(section, one, temperatures) for one in sources]
    known = [degrees for degrees in found if degrees is not None]
    return max(known) if len(known) == len(found) else None
