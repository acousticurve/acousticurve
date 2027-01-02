"""A copy of the user's FanControl config, with the new curves in it."""

import copy
import math
from collections.abc import Collection, Container, Mapping
from dataclasses import dataclass, replace

from ..fancontrol.options import NVIDIA_SLOWEST, can_be_zero, is_nvidia
from .basis import skipped_speeds
from .config import (
    as_object,
    identifier,
    number,
    objects,
    section_name,
    section_of,
    text,
)
from .explain import listed
from .fewer import with_fewer_cards
from .followers import Kept, keep_speeds
from .plan import (
    AveragedSensor,
    Curve,
    CurveError,
    CurvePlan,
    GraphCurve,
    HighestCurve,
    HottestSensor,
    Sensor,
    unique_name,
)
from .shape import COLDEST_C
from .speeds import FULL
from .unused import unused_sensors, used_curves

STEP_UP = 8
STEP_DOWN = 3
"""Percent a second: quick up, slow down."""
_HYSTERESIS_UP_C = 2

_NEUTRAL: Mapping[str, tuple[int, str]] = {
    "SelectedOffset": (0, "its offset of"),
    "MinimumPercent": (0, "its minimum of"),
    "MaximumPercent": (100, "its maximum of"),
    "SelectedStop": (0, "its stop below"),
}
"""A fan's settings that change what a curve asks for. The tests ran with these values,
so the curves were worked out for them. Its Start % stays: it only helps a fan that is
stopped, and no new curve goes below it."""

_HIGHEST_CURVE = 0
_HIGHEST_SENSOR = 1
"""FanControl numbers the functions of curves and of sensors differently: 0 would be the
average here. Others measured this on version 288; it is not documented."""


@dataclass(frozen=True)
class Export:
    config: dict[str, object]
    notes: tuple[str, ...]
    """For the user: which of their own settings the new config does without."""
    left_out: tuple[str, ...] = ()
    """The curves of the earlier config that no running fan needs any more."""
    left_out_sensors: tuple[str, ...] = ()
    """The same of the user's own sensors, by name."""
    sensors: tuple[str, ...] = ()
    """Those that the app has added, now or before, by identifier."""
    hides: bool = False
    """Whether any of the new curves and sensors are hidden."""


def about_cards(
    curves: int, sensors: int, base: str, *, hides: bool
) -> tuple[str, ...]:
    """For the user. curves, sensors: so many are left out. base: the name of the config
    that still has them. hides: whether some of the new ones are hidden."""
    notes: list[str] = []
    counted = ((curves, "curve"), (sensors, "sensor"))
    if left_out := [f"{n} {what}{'s' * (n > 1)}" for n, what in counted if n]:
        they_are = "It is" if curves + sensors == 1 else "They are"
        notes.append(
            f"The new config leaves out {listed(left_out)} that no running fan needs. "
            f'{they_are} still in "{base}".'
        )
    if hides:
        notes.append(
            "New curves and sensors that only feed another curve are hidden in "
            'FanControl. To see them, turn on "Show hidden cards" there.'
        )
    return tuple(notes)


def export_config(
    plan: CurvePlan,
    config: Mapping[str, object],
    names_now: Mapping[str, str],
    of_app: Collection[str] = (),
) -> Export:
    """names_now: what FanControl calls each temperature and each fan today, by
    identifier.
    of_app: the sensors that the app has added to this config before, by identifier.

    Raises CurveError when the plan does not fit this FanControl any more.
    """
    where = section_name(config)
    if where is None:
        raise CurveError(
            "This does not look like a FanControl config. Choose the one "
            "FanControl is using now."
        )
    section = section_of(config)
    plan = with_fewer_cards(plan)
    _check_names(plan, names_now)
    _check_fans(plan, section)
    _check_cards(plan, config)

    followers = keep_speeds(section, {fan.identifier for fan in plan.fans})
    before = objects(section, "FanCurves")
    sensors_before = objects(section, "CustomSensors")
    old_curves, old_sensors = _what_stays(plan, config, followers)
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
    of_fans = {fan.curve for fan in plan.fans}
    curve_names = _names_for(
        [c.name for c in plan.curves], {text(c, "Name").lower() for c in old_curves}
    )

    section["CustomSensors"] = [
        *old_sensors,
        *(_sensor(s, sensor_names[s.name], identifiers) for s in plan.sensors),
    ]
    section["FanCurves"] = [
        *old_curves,
        *(
            _curve(c, curve_names, identifiers, hidden=c.name not in of_fans)
            for c in plan.curves
        ),
    ]
    controls = {identifier(c): c for c in objects(section, "Controls")}
    neutral = {fan.identifier: _neutral(config, fan.identifier) for fan in plan.fans}
    curves = {curve.name: curve for curve in plan.curves}
    notes = [
        _reset_note(
            fan.name,
            controls[fan.identifier],
            neutral[fan.identifier],
            _percents(curves, fan.curve),
        )
        for fan in plan.fans
    ]
    changed = {
        fan.identifier: _control(
            controls[fan.identifier],
            curve_names[fan.curve],
            neutral[fan.identifier],
        )
        for fan in plan.fans
    }
    names = {fan.identifier: fan.name for fan in plan.fans}
    for kept in followers:
        control = controls[kept.fan]
        name = text(control, "NickName") or names_now.get(kept.fan) or kept.fan
        notes.append(_kept_note(name, [names[fan] for fan in kept.follows], kept))
        joined = _joined(name, kept, objects(section, "FanCurves"))
        section["FanCurves"] = [*objects(section, "FanCurves"), *joined]
        curve = text(joined[0], "Name") if joined else "".join(kept.curves)
        changed[kept.fan] = _keep(control, curve, kept.least)
    stays = {text(c, "Name").lower() for c in old_curves}
    section["Controls"] = [
        changed.get(identifier(c)) or _without_lost_curve(c, stays)
        for c in objects(section, "Controls")
    ]
    here = {identifier(s) for s in old_sensors}
    return Export(
        copy.deepcopy({**config, where: section}),
        tuple(note for note in notes if note),
        tuple(text(c, "Name") for c in before if c not in old_curves),
        tuple(
            text(s, "NickName") or identifier(s)
            for s in sensors_before
            if identifier(s) not in here and identifier(s) not in of_app
        ),
        (*(s for s in of_app if s in here), *identifiers.values()),
        hides=bool(plan.sensors) or any(c.name not in of_fans for c in plan.curves),
    )


def _what_stays(
    plan: CurvePlan,
    config: Mapping[str, object],
    followers: Collection[Kept],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """The curves and the sensors of the earlier config that a running fan or the plan
    still needs. People have the rest in their own config."""
    section = section_of(config)
    where = section_name(config) or ""
    curves = objects(section, "FanCurves")
    sensors = objects(section, "CustomSensors")
    new = {fan.identifier for fan in plan.fans} | {k.fan for k in followers if k.curves}
    # A running fan may get its speed from the curve of one that is off.
    followed = {identifier(as_object(one.get("SelectedControl"))) for one in curves}
    controls = [
        {**one, "SelectedFanCurve": None}
        if identifier(one) in new or (_is_off(one) and identifier(one) not in followed)
        else one
        for one in objects(section, "Controls")
    ]
    section["Controls"] = controls
    used = used_curves(
        {**config, where: section}, [name for kept in followers for name in kept.curves]
    )
    if used is None:
        return curves, sensors
    curves = [curve for curve in curves if text(curve, "Name").lower() in used]
    section["FanCurves"] = curves
    needed = [*_sources(plan), *(s for t in plan.temperatures for s in t.sensors)]
    every = [identifier(one) for one in sensors]
    unused = unused_sensors({**config, where: section}, every, needed)
    return curves, [one for one in sensors if identifier(one) not in unused]


def _is_off(control: Mapping[str, object]) -> bool:
    """FanControl leaves it to the motherboard or the card, whatever its curve asks."""
    return control.get("Enable") is False


def _without_lost_curve(
    control: dict[str, object], stays: Collection[str]
) -> dict[str, object]:
    """Of a fan without a new curve. One that is off does not keep its curve alive."""
    curve = text(as_object(control.get("SelectedFanCurve")), "Name").lower()
    if not curve or curve in stays or not _is_off(control):
        return control
    return {**control, "SelectedFanCurve": None}


def _sources(plan: CurvePlan) -> list[str]:
    """All sensors that the new curves and sensors name."""
    found = [c.sensor for c in plan.curves if isinstance(c, GraphCurve)]
    for sensor in plan.sensors:
        if isinstance(sensor, HottestSensor):
            found += sensor.sources
        else:
            found.append(sensor.source)
    new = {sensor.identifier for sensor in plan.sensors}
    return [source for source in found if source not in new]


def _joined(
    name: str, kept: Kept, curves: list[dict[str, object]]
) -> list[dict[str, object]]:
    """One new curve where it needs more than one of the user's."""
    if len(kept.curves) < 2:
        return []
    taken = {text(curve, "Name").lower() for curve in curves}
    made = HighestCurve(unique_name(f"{name} (as before)", taken), kept.curves)
    names = {name: name for name in (made.name, *kept.curves)}
    return [_curve(made, names, {}, hidden=False)]


def _keep(control: Mapping[str, object], curve: str, least: float) -> dict[str, object]:
    if not curve:
        kept = {**control, "Enable": True, "ManualControl": True}
        if least >= FULL:
            kept["SelectedOffset"] = 0
        return {**kept, "ManualControlValue": _number(least)}
    kept = {**control, "SelectedFanCurve": {"Name": curve}}
    if least > 0:
        # Its own offset came on top of the least that it got from the fan it followed.
        least = min(least + max(0.0, number(control, "SelectedOffset")), FULL)
        least = max(least, number(control, "MinimumPercent"))
        kept["MinimumPercent"] = _number(least)
    return kept


def _kept_note(name: str, leaders: list[str], kept: Kept) -> str:
    if not leaders:
        return (
            f"AcoustiCurve cannot tell whether {name} follows a fan with a new curve, "
            "so the new config runs it at 100%. To change that, give it its own curve "
            "in FanControl."
        )
    has = "has a new curve" if len(leaders) == 1 else "have new curves"
    followed = f"{name} followed {listed(leaders)}, which now {has}."
    if kept.curves or kept.least < FULL:
        return f"{followed} In the new config it runs as fast as before."
    return (
        f"{followed} AcoustiCurve cannot tell how fast it ran before, so the new "
        "config runs it at 100%. To change that, give it its own curve in FanControl."
    )


def _neutral(config: Mapping[str, object], fan: str) -> dict[str, int]:
    values = {key: value for key, (value, _) in _NEUTRAL.items()}
    if is_nvidia(fan) and can_be_zero(config, fan):
        # Between two points of a curve, FanControl would ask for the speeds that the
        # card refuses. With these it goes straight from 30 to 0%.
        values |= dict.fromkeys(("SelectedStart", "SelectedStop"), int(NVIDIA_SLOWEST))
    return values


def _reset_note(
    fan: str,
    control: Mapping[str, object],
    neutral: Mapping[str, int],
    percents: list[float],
) -> str:
    """Empty if the new curve changes none of these settings."""
    reset = [
        f"{words} {value:g}%"
        for key, (_, words) in _NEUTRAL.items()
        if isinstance(value := control.get(key), int | float) and value != neutral[key]
    ]
    if any(
        low <= percent <= high and percent < FULL
        for low, high in skipped_speeds(control)
        for percent in percents
    ):
        reset.append("its speeds to skip")
    if not reset:
        return ""
    return (
        f"{fan}: the new config leaves out {listed(reset)}, because the new "
        "curve was calculated without it."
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
    for fan in plan.fans:
        now = names_now.get(fan.identifier)
        if now != fan.name:
            found = "can no longer find it" if now is None else f'now calls it "{now}"'
            raise CurveError(
                f'"{fan.name}" was tested, but FanControl {found}. Give it its old '
                "name in FanControl if it is still the same fan. If not, run both "
                "tests again."
            )
    for sensor, measured in plan.names.items():
        now = names_now.get(sensor)
        if now == measured:
            continue
        found = "can no longer find it" if now is None else f'now calls it "{now}"'
        raise CurveError(
            f'"{measured}" was measured, but FanControl {found}. This can '
            "happen after a FanControl update. Run the cooling test "
            "again."
        )


def _check_fans(plan: CurvePlan, section: Mapping[str, object]) -> None:
    present = {identifier(c) for c in objects(section, "Controls")}
    missing = [fan.name for fan in plan.fans if fan.identifier not in present]
    if missing:
        raise CurveError(
            f"This FanControl config has no {' and no '.join(missing)}. "
            "Choose the config you used for the tests."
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
                f"{fan.name} is on an NVIDIA card, whose fans cannot run "
                f"slower than {NVIDIA_SLOWEST:g}%. Create the curves again."
            )
        if slow and not can_be_zero(config, fan.identifier):
            raise CurveError(
                f"The new curve sometimes stops {fan.name}. On an NVIDIA "
                "card, this only works if FanControl's \"0% hardware curve "
                'override" setting is on. Turn it on, or create the curves '
                "again."
            )


def _percents(curves: Mapping[str, Curve], name: str) -> list[float]:
    """At the points of this curve and of those that feed it."""
    curve = curves[name]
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
                f'The sensor "{source.partition("/")[2]}" is no longer in '
                "your FanControl config. Create the curves again."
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
            "IsHidden": True,
            "SelectedTime": sensor.seconds,
        }
    return {
        "NickName": name,
        "Identifier": new,
        "IsHidden": True,
        # A drive that is gone must not take the protection of the others with it.
        "AllowMissingSensor": True,
        "SelectedMixFunction": _HIGHEST_SENSOR,
        "SelectedSensors": [
            {"Identifier": identifiers.get(s, s)} for s in sensor.sources
        ],
    }


def _curve(
    curve: Curve,
    names: Mapping[str, str],
    identifiers: Mapping[str, str],
    *,
    hidden: bool,
) -> dict[str, object]:
    common: dict[str, object] = {
        "Name": names[curve.name],
        "IsHidden": hidden,
        "CommandMode": 0,
    }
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
            "HysteresisValueDown": _number(curve.slower_after_c),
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
