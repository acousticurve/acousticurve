"""A copy of the user's FanControl config, with the new curves in it."""

import copy
import math
from collections.abc import Container, Mapping
from dataclasses import replace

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

_HIGHEST_CURVE = 0
_HIGHEST_SENSOR = 1
"""FanControl numbers the functions of curves and of sensors differently: 0 would be the
average here. Others measured this on version 288; it is not documented."""


def export_config(
    plan: CurvePlan, config: Mapping[str, object], names_now: Mapping[str, str]
) -> dict[str, object]:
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
    chosen = {fan.identifier: curve_names[fan.curve] for fan in plan.fans}
    section["Controls"] = [
        _control(c, chosen[identifier(c)]) if identifier(c) in chosen else c
        for c in objects(section, "Controls")
    ]
    return copy.deepcopy({**config, where: section})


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


def _control(control: Mapping[str, object], curve: str) -> dict[str, object]:
    return {
        **control,
        "Enable": True,
        "ManualControl": False,
        "SelectedFanCurve": {"Name": curve},
        "SelectedCommandStepUp": STEP_UP,
        "SelectedCommandStepDown": STEP_DOWN,
    }


def _number(value: float) -> int | float:
    """Whole numbers without a decimal point, as FanControl writes them."""
    return int(value) if value == int(value) else value
