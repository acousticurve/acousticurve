"""The curve that a fan has now, to show beside its new one."""

from collections.abc import Collection, Mapping

import numpy as np

from .config import as_object, identifier, number, objects, section_of, text
from .plan import Point
from .shape import COLDEST_C
from .speeds import FULL

_HOTTEST_C = 100.0
_HIGHEST_CURVE = 0
_AVERAGE_SENSOR, _HIGHEST_SENSOR = 0, 1


def current_curve(config: Mapping[str, object], fan: str) -> tuple[Point, ...] | None:
    """Its speed at each temperature with the user's own curve.

    Where it follows several parts, as if all of them had that temperature. None where
    the config does not tell, as with a Sync or a Trigger curve.
    """
    section = section_of(config)
    controls = {identifier(c): c for c in objects(section, "Controls")}
    control = controls.get(fan, {})
    if control.get("Enable") is not True:
        return None
    if control.get("ManualControl") is True:
        by_hand = number(control, "ManualControlValue", FULL)
        return (COLDEST_C, by_hand), (_HOTTEST_C, by_hand)
    name = text(as_object(control.get("SelectedFanCurve")), "Name")
    graphs = _graphs(section, name, ())
    if not graphs:
        return None
    corners = {x for graph in graphs for x, _ in graph if x > COLDEST_C}
    steps = np.arange(COLDEST_C, _HOTTEST_C + 1).tolist()
    degrees = sorted({*steps, *corners})
    speeds = [
        np.interp(degrees, [x for x, _ in graph], [y for _, y in graph])
        for graph in graphs
    ]
    highest = np.max(speeds, axis=0)
    percents = np.clip(
        highest + number(control, "SelectedOffset"),
        number(control, "MinimumPercent"),
        number(control, "MaximumPercent", FULL),
    )
    return tuple(zip(degrees, np.clip(percents, 0, FULL).tolist(), strict=True))


def _graphs(
    section: Mapping[str, object], name: str, seen: Collection[str]
) -> list[list[Point]] | None:
    """The curve is the highest of these. None if it is anything else."""
    curves = {text(c, "Name"): c for c in objects(section, "FanCurves")}
    curve = curves.get(name, {})
    # A curve can also ask for an RPM.
    if name in seen or curve.get("CommandMode") not in (None, 0):
        return None
    if "SelectedFanCurves" in curve:
        if curve.get("SelectedMixFunction") != _HIGHEST_CURVE:
            return None
        joined: list[list[Point]] = []
        for part in objects(curve, "SelectedFanCurves"):
            found = _graphs(section, text(part, "Name"), (*seen, name))
            if found is None:
                return None
            joined += found
        return joined
    if "Percent" in curve:
        return [[(COLDEST_C, number(curve, "Percent"))]]
    source = identifier(curve.get("SelectedTempSource"))
    if not _is_temperature(section, source, ()):
        return None
    points = _points(curve)
    return [points] if points else None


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
    custom = {identifier(s): s for s in objects(section, "CustomSensors")}
    if source not in custom:
        return True
    sensor = custom[source]
    if "SelectedTime" in sensor:
        sources = [identifier(sensor.get("SelectedTempSource"))]
    elif sensor.get("SelectedMixFunction") in (_AVERAGE_SENSOR, _HIGHEST_SENSOR):
        sources = [identifier(s) for s in objects(sensor, "SelectedSensors")]
    else:
        return False
    return bool(sources) and all(
        _is_temperature(section, one, (*seen, source)) for one in sources
    )
