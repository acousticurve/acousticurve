"""A copy of the user's FanControl config, with the new curves in it."""

import copy
import math
from collections.abc import Container, Mapping
from dataclasses import dataclass, replace

from ..fancontrol.options import NVIDIA_SLOWEST, can_be_zero, is_nvidia
from .config import identifier, objects, section_name, section_of, text
from .plan import (
    AveragedSensor,
    Curve,
    CurveError,
    CurvePlan,
    FlatCurve,
    GraphCurve,
    HottestSensor,
    Sensor,
    unique_name,
)
from .shape import COLDEST_C

STEP_UP = 8
STEP_DOWN = 3
"""Percent a second: quick up, slow down."""
_HYSTERESIS_UP_C = 2
_HYSTERESIS_DOWN_C = 3

_NEUTRAL: Mapping[str, tuple[int, str]] = {
    "SelectedOffset": (0, "its offset of"),
    "MinimumPercent": (0, "its minimum of"),
    "MaximumPercent": (100, "its maximum of"),
    "SelectedStart": (0, "its start at"),
    "SelectedStop": (0, "its stop below"),
}
"""A fan's settings that change what a curve asks for. The tests ran with these values,
so the curves were worked out for them."""

_HIGHEST_CURVE = 0
_HIGHEST_SENSOR = 1
"""FanControl numbers the functions of curves and of sensors differently: 0 would be the
average here. Others measured this on version 288; it is not documented."""


@dataclass(frozen=True)
class Export:
    config: dict[str, object]
    notes: tuple[str, ...]
    """For the user: which of their own settings the new config does without."""


def export_config(
    plan: CurvePlan, config: Mapping[str, object], names_now: Mapping[str, str]
) -> Export:
    """names_now: what FanControl calls each temperature today, by identifier.

    Raises CurveError when the plan does not fit this FanControl any more.
    """
    where = section_name(config)
    if where is None:
        raise CurveError(
            "This does not look like a FanControl config. "
            "Please choose the one FanControl uses now."
        )
    section = section_of(config)
    _check_names(plan, names_now)
    _check_fans(plan, section)
    _check_cards(plan, config)

    old_sensors = objects(section, "CustomSensors")
    old_curves = objects(section, "FanCurves")
    sensor_names = _names_for(
        [s.name for s in plan.sensors],
        {text(s, key).lower() for s in old_sensors for key in ("NickName", "Name")}
        | {identifier(s).partition("/")[2].lower() for s in old_sensors},
    )
    identifiers = {
        s.identifier: replace(s, name=sensor_names[s.name]).identifier
        for s in plan.sensors
    }
    _check_sources(plan, identifiers, {identifier(s) for s in old_sensors})
    curve_names = _names_for(
        [c.name for c in plan.curves], {text(c, "Name").lower() for c in old_curves}
    )

    section["CustomSensors"] = [
        *old_sensors,
        *(_sensor(s, sensor_names[s.name], identifiers) for s in plan.sensors),
    ]
    section["FanCurves"] = [
        *old_curves,
        *(_curve(c, curve_names, identifiers) for c in plan.curves),
    ]
    controls = {identifier(c): c for c in objects(section, "Controls")}
    neutral = {fan.identifier: _neutral(config, fan.identifier) for fan in plan.fans}
    notes = [
        _reset_note(fan.name, controls[fan.identifier], neutral[fan.identifier])
        for fan in plan.fans
    ]
    chosen = {fan.identifier: curve_names[fan.curve] for fan in plan.fans}
    section["Controls"] = [
        _control(c, chosen[identifier(c)], neutral[identifier(c)])
        if identifier(c) in chosen
        else c
        for c in objects(section, "Controls")
    ]
    return Export(
        copy.deepcopy({**config, where: section}), tuple(note for note in notes if note)
    )


def _neutral(config: Mapping[str, object], fan: str) -> dict[str, int]:
    values = {key: value for key, (value, _) in _NEUTRAL.items()}
    if is_nvidia(fan) and can_be_zero(config, fan):
        # Between two points of a curve, FanControl would ask for the speeds that the
        # card refuses. With these it goes straight from 30 to 0 %.
        values |= dict.fromkeys(("SelectedStart", "SelectedStop"), int(NVIDIA_SLOWEST))
    return values


def _reset_note(
    fan: str, control: Mapping[str, object], neutral: Mapping[str, int]
) -> str:
    """Empty if the new curve changes none of these settings."""
    reset = [
        f"{words} {value:g} %"
        for key, (_, words) in _NEUTRAL.items()
        if isinstance(value := control.get(key), int | float) and value != neutral[key]
    ]
    if control.get("Calibration") != _without_skips(control).get("Calibration"):
        reset.append("its speeds to skip")
    if not reset:
        return ""
    *others, last = reset
    listed = f"{', '.join(others)} and {last}" if others else last
    return (
        f"{fan}: the new config does without {listed}, because the new curve was "
        "worked out without that."
    )


def _without_skips(control: Mapping[str, object]) -> dict[str, object]:
    """The third value of a point marks a speed that FanControl should skip."""
    points = control.get("Calibration")
    if not isinstance(points, list):
        return {**control}
    kept = [
        [*p[:2], False] if isinstance(p, list) and len(p) == 3 else p for p in points
    ]
    return {**control, "Calibration": kept}


def _check_names(plan: CurvePlan, names_now: Mapping[str, str]) -> None:
    for sensor, measured in plan.names.items():
        now = names_now.get(sensor)
        if now == measured:
            continue
        found = "can no longer find it" if now is None else f'now calls it "{now}"'
        raise CurveError(
            f'We measured "{measured}", but FanControl {found}. This can happen after '
            "an update of FanControl. Please run the cooling test again."
        )


def _check_fans(plan: CurvePlan, section: Mapping[str, object]) -> None:
    present = {identifier(c) for c in objects(section, "Controls")}
    missing = [fan.name for fan in plan.fans if fan.identifier not in present]
    if missing:
        raise CurveError(
            f"This FanControl config has no {' and no '.join(missing)}. "
            "Please choose the config you used for the tests."
        )


def _check_cards(plan: CurvePlan, config: Mapping[str, object]) -> None:
    """NVIDIA's do not run every speed that a curve can ask for."""
    curves = {curve.name: curve for curve in plan.curves}
    for fan in plan.fans:
        if not is_nvidia(fan.identifier):
            continue
        slow = [p for p in _percents(curves, fan.curve) if p < NVIDIA_SLOWEST]
        if any(slow):
            raise CurveError(
                f"{fan.name} is on an NVIDIA card, which does not run its fans slower "
                f"than {NVIDIA_SLOWEST:g} %. Please make the curves again."
            )
        if slow and not can_be_zero(config, fan.identifier):
            raise CurveError(
                f"The new curve stops {fan.name} at times. For an NVIDIA card, "
                'FanControl only does that with its setting "0 % hardware curve '
                'override". Please turn it on, or make the curves again.'
            )


def _percents(curves: Mapping[str, Curve], name: str) -> list[float]:
    """At the points of this curve and of those that feed it."""
    curve = curves[name]
    if isinstance(curve, FlatCurve):
        return [curve.percent]
    if isinstance(curve, GraphCurve):
        return [percent for _, percent in curve.points]
    return [p for part in curve.curves for p in _percents(curves, part)]


def _check_sources(
    plan: CurvePlan, new: Container[str], existing: Container[str]
) -> None:
    sources = [c.sensor for c in plan.curves if isinstance(c, GraphCurve)]
    sources += [
        s for h in plan.sensors if isinstance(h, HottestSensor) for s in h.sources
    ]
    for source in sources:
        if source not in plan.names and source not in new and source not in existing:
            raise CurveError(
                f'The sensor "{source.partition("/")[2]}" is no longer in your '
                "FanControl config. Please make the curves again."
            )


def _names_for(wanted: list[str], taken: set[str]) -> dict[str, str]:
    names: dict[str, str] = {}
    for name in wanted:
        names[name] = unique_name(name, taken | {n.lower() for n in names.values()})
    return names


def _sensor(
    sensor: Sensor, name: str, identifiers: Mapping[str, str]
) -> dict[str, object]:
    new = identifiers[sensor.identifier]
    if isinstance(sensor, AveragedSensor):
        return {
            "SelectedTempSource": {"Identifier": sensor.source},
            "NickName": name,
            "Identifier": new,
            "IsHidden": False,
            "SelectedTime": sensor.seconds,
        }
    return {
        "NickName": name,
        "Identifier": new,
        "IsHidden": False,
        "AllowMissingSensor": False,
        "SelectedMixFunction": _HIGHEST_SENSOR,
        "SelectedSensors": [
            {"Identifier": identifiers.get(s, s)} for s in sensor.sources
        ],
    }


def _curve(
    curve: Curve, names: Mapping[str, str], identifiers: Mapping[str, str]
) -> dict[str, object]:
    common: dict[str, object] = {
        "Name": names[curve.name],
        "IsHidden": False,
        "CommandMode": 0,
    }
    if isinstance(curve, FlatCurve):
        return {**common, "Percent": _number(curve.percent)}
    if not isinstance(curve, GraphCurve):
        return {
            **common,
            "SelectedFanCurves": [{"Name": names[name]} for name in curve.curves],
            "SelectedMixFunction": _HIGHEST_CURVE,
        }
    warmest = curve.points[-1][0]
    return {
        **common,
        "SelectedTempSource": {
            "Identifier": identifiers.get(curve.sensor, curve.sensor)
        },
        "Points": [f"{x:g},{y:g}" for x, y in curve.points],
        "MaximumTemperature": max(100, math.ceil(warmest)),
        "MinimumTemperature": _number(COLDEST_C),
        "MaximumCommand": 100,
        "HysteresisConfig": {
            "ResponseTimeUp": _number(curve.response_up_s),
            "ResponseTimeDown": _number(curve.response_down_s),
            "HysteresisValueUp": _HYSTERESIS_UP_C,
            "HysteresisValueDown": _HYSTERESIS_DOWN_C,
            "IgnoreHysteresisAtLimits": True,
        },
    }


def _control(
    control: Mapping[str, object], curve: str, neutral: Mapping[str, int]
) -> dict[str, object]:
    return {
        **_without_skips(control),
        **neutral,
        "Enable": True,
        "ManualControl": False,
        "SelectedFanCurve": {"Name": curve},
        "SelectedCommandStepUp": STEP_UP,
        "SelectedCommandStepDown": STEP_DOWN,
    }


def _number(value: float) -> int | float:
    """Whole numbers without a decimal point, as FanControl writes them."""
    return int(value) if value == int(value) else value
