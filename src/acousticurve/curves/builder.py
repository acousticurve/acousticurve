"""From the sound test and the cooling test to a set of curves."""

from collections.abc import Mapping, Sequence
from dataclasses import replace

from ..analysis import FanResult
from ..fancontrol.options import NVIDIA_SLOWEST, is_nvidia
from ..measure.cooling_model import CoolingResult, load_name
from ..profile.store import Profile
from .effects import MATTERS_C, CoolingModel, Effect
from .plan import (
    Curve,
    CurveError,
    CurvePlan,
    FanPlan,
    FlatCurve,
    GraphCurve,
    HighestCurve,
    Saving,
    TemperaturePlan,
    unique_name,
)
from .search import quietest_speeds
from .sensors import Followed, follow, group_alike
from .shape import curve_points
from .speeds import FULL, Speeds, at_least, total_level, usable_speeds

MARGIN_C = 3.0
"""The needed speed keeps temperatures this far under their limits."""
_NARROWEST_C = 10.0
"""Steeper curves make a fan swing."""
_WIDEST_C = 20.0

_UP_S, _DOWN_S = 2.0, 10.0
_SLOW_UP_S, _SLOW_DOWN_S = 5.0, 30.0


def build_plan(
    profile: Profile, cooling: CoolingResult, config: Mapping[str, object]
) -> CurvePlan:
    """config: the user's own, in which a fitting averaged sensor may already exist."""
    model = CoolingModel(cooling.steps, cooling.left_out)
    notes: list[str] = []
    measured = _measured_fans(profile, model, notes)
    if not measured:
        raise CurveError(
            "No fan has finished both a sound test and a cooling test "
            "yet. Run both tests first."
        )
    fans = _known_fans(measured, model, cooling, notes)
    if not fans:
        raise CurveError(
            "No fan was measured at enough speeds, so no new curves were "
            "created. If the cooling test was stopped or disturbed, "
            "continue it. If it is finished, the slower speeds exceeded "
            "your temperature limits."
        )
    sensors = _limited_sensors(cooling, model, notes)
    if not sensors:
        raise CurveError(
            "None of the measured temperatures has a limit. Set at least "
            "one, then try again."
        )

    speeds = {
        fan: usable_speeds(result, model.slowest(fan)) for fan, result in fans.items()
    }
    notes += [f"{fan.name}: {note}." for fan in fans.values() for note in fan.notes]
    notes += [
        (f"{fans[fan].name} hums at every speed tested, so it uses its quietest one.")
        for fan, one in speeds.items()
        if one.hums_everywhere
    ]
    effects = {
        fan: tuple(model.effect(fan, sensor, one.quiet) for sensor in sensors)
        for fan, one in speeds.items()
    }
    # A fan without results in both tests stays on the user's curve. Assume it is slow.
    others = {f: model.slowest(f) for f in model.fans if f not in fans}

    targets = _targets(cooling, model, sensors, effects, others, notes)
    idle = {f: speeds[f].quiet for f in fans if not any(e.matters for e in effects[f])}
    needed = idle | quietest_speeds(
        model,
        {
            fan: at_least(one, model.slowest_safe(fan))
            for fan, one in speeds.items()
            if fan not in idle
        },
        others | idle,
        targets,
    )

    taken: set[str] = set()
    followed = [
        follow(group, cooling, config, taken) for group in group_alike(sensors, cooling)
    ]
    curves: list[Curve] = []
    planned: list[FanPlan] = []
    for fan, result in fans.items():
        made = _fan_curves(
            result.name,
            speeds[fan],
            needed[fan],
            [f for f in followed if _affects(effects[fan], f)],
            cooling,
            {curve.name.lower() for curve in curves},
        )
        curves += made
        planned.append(
            FanPlan(
                fan,
                result.name,
                speeds[fan].quiet,
                needed[fan],
                made[-1].name,
                effects[fan],
            )
        )

    used = {c.sensor for c in curves if isinstance(c, GraphCurve)}
    everything = others | needed
    driving = [f for f in followed if f.source in used]
    return CurvePlan(
        fans=tuple(planned),
        temperatures=tuple(
            _predict(one, model, cooling, everything) for one in followed
        ),
        sensors=tuple(sensor for one in driving for sensor in one.new),
        curves=tuple(curves),
        savings=_savings(model, sensors, speeds, others),
        names={s: cooling.names[s] for one in driving for s in one.sensors},
        notes=tuple(notes),
    )


def _that_it_can_run(fan: FanResult) -> FanResult:
    """An older result can have speeds that the fan did not really run at."""
    if fan.identifier is None or not is_nvidia(fan.identifier):
        return fan
    return replace(fan, steps=[s for s in fan.steps if s.percent >= NVIDIA_SLOWEST])


def _measured_fans(
    profile: Profile, model: CoolingModel, notes: list[str]
) -> dict[str, FanResult]:
    fans: dict[str, FanResult] = {}
    for fan in map(_that_it_can_run, profile.fans):
        if fan.identifier is not None and fan.identifier in model.fans and fan.steps:
            fans[fan.identifier] = fan
        else:
            notes.append(
                f"{fan.name} has not finished both tests, so it keeps its "
                "current curve."
            )
    return fans


def _known_fans(
    fans: Mapping[str, FanResult],
    model: CoolingModel,
    cooling: CoolingResult,
    notes: list[str],
) -> dict[str, FanResult]:
    """Those whose cooling was measured well enough under every load."""
    known: dict[str, FanResult] = {}
    for fan, result in fans.items():
        unknown = [loads for loads in cooling.plan.loads if not model.knows(fan, loads)]
        if not unknown:
            known[fan] = result
            continue
        under = " and the ".join(load_name(loads) for loads in unknown)
        why = (
            (f"{result.name}: a part got too hot at slower speeds under the {under}")
            if all(model.got_too_warm(fan, loads) for loads in unknown)
            else f"{result.name} was not measured at enough speeds under the {under}"
        )
        notes.append(
            f"{why}, so it keeps its current curve. The temperature "
            "estimates do not include this curve."
        )
    return known


def _limited_sensors(
    cooling: CoolingResult, model: CoolingModel, notes: list[str]
) -> list[str]:
    known = [s for s in cooling.limits if s in cooling.names]
    notes += [
        f"{cooling.names[sensor]} was not measured in the cooling "
        "test, so no curve takes it into account."
        for sensor in known
        if sensor not in model.sensors
    ]
    return [sensor for sensor in known if sensor in model.sensors]


def _targets(
    cooling: CoolingResult,
    model: CoolingModel,
    sensors: Sequence[str],
    effects: Mapping[str, tuple[Effect, ...]],
    others: Mapping[str, float],
    notes: list[str],
) -> dict[str, float]:
    """What each temperature that fans can change should stay under."""
    at_full = {**dict.fromkeys(effects, FULL), **others}
    coolest = {sensor: model.temperature(sensor, at_full) for sensor in sensors}
    too_warm = [cooling.names[s] for s in sensors if coolest[s] >= cooling.limits[s]]
    if too_warm:
        raise CurveError(
            "Even with every fan at full speed, these exceed the limit "
            f"you set: {', '.join(too_warm)}. Set a higher limit or "
            "improve the cooling, then try again."
        )
    targets: dict[str, float] = {}
    for sensor in sensors:
        name, limit = cooling.names[sensor], cooling.limits[sensor]
        close = coolest[sensor] > limit - MARGIN_C
        if not any(
            e.matters for es in effects.values() for e in es if e.sensor == sensor
        ):
            if close:
                notes.append(
                    f"{name} gets close to its limit, and your fans make little "
                    "difference to it."
                )
            continue
        if close:
            notes.append(
                f"{name} gets close to its limit even with the fans at full speed."
            )
        # The last degree would cost a lot of noise and is within measuring error.
        nearly = min(coolest[sensor] + MATTERS_C, (coolest[sensor] + limit) / 2)
        targets[sensor] = max(limit - MARGIN_C, nearly)
    return targets


def _affects(effects: Sequence[Effect], followed: Followed) -> bool:
    return any(e.matters for e in effects if e.sensor in followed.sensors)


def _fan_curves(
    fan: str,
    speeds: Speeds,
    needed: float,
    causes: Sequence[Followed],
    cooling: CoolingResult,
    taken: set[str],
) -> list[Curve]:
    """The last one is the fan's own; the others feed it."""
    if not causes:
        return [FlatCurve(unique_name(f"{fan} (quiet)", taken), speeds.quiet)]
    made: list[Curve] = []
    for cause in causes:
        limit = cooling.limits[cause.sensors[0]]
        usual = limit - MARGIN_C - _WIDEST_C
        if cause.everyday_c is not None:
            usual = cause.everyday_c
        start = max(
            limit - MARGIN_C - _WIDEST_C, min(usual, limit - MARGIN_C - _NARROWEST_C)
        )
        up, down = (_UP_S, _DOWN_S) if cause.sudden else (_SLOW_UP_S, _SLOW_DOWN_S)
        name = unique_name(f"{fan} from {cause.name}", taken)
        taken = taken | {name.lower()}
        made.append(
            GraphCurve(
                name,
                cause.source,
                curve_points(
                    speeds.quiet, needed, start, limit - MARGIN_C, limit, speeds.gaps
                ),
                # Averaging already holds back short spikes.
                0.0 if cause.averaging.seconds is not None else up,
                down,
            )
        )
    if len(made) > 1:
        joined = unique_name(f"{fan} (highest)", taken)
        made.append(HighestCurve(joined, tuple(curve.name for curve in made)))
    return made


def _predict(
    one: Followed,
    model: CoolingModel,
    cooling: CoolingResult,
    percents: Mapping[str, float],
) -> TemperaturePlan:
    warmest = max(one.sensors, key=lambda s: model.temperature(s, percents))
    return TemperaturePlan(
        one.name,
        one.sensors,
        cooling.limits[warmest],
        model.temperature(warmest, percents),
        not model.was_tested(percents),
        model.was_settled(warmest, percents),
        one.averaging,
    )


def _savings(
    model: CoolingModel,
    sensors: Sequence[str],
    speeds: Mapping[str, Speeds],
    others: Mapping[str, float],
) -> tuple[Saving, ...]:
    full = {fan: one.levels[FULL] for fan, one in speeds.items()}
    at_full = {**others, **dict.fromkeys(speeds, FULL)}
    savings: list[Saving] = []
    for fan, one in speeds.items():
        quieter = total_level({**full, fan: one.levels[one.quiet]}.values())
        effects = [model.effect(fan, sensor, one.quiet) for sensor in sensors]
        slower = {**at_full, fan: one.quiet}
        costs = {
            e.sensor: model.temperature(e.sensor, slower)
            - model.temperature(e.sensor, at_full)
            for e in effects
        }
        most = max(effects, key=lambda e: costs[e.sensor])
        savings.append(
            Saving(
                fan,
                one.quiet,
                total_level(full.values()) - quieter,
                max(0.0, costs[most.sensor]),
                most.sensor,
                most.settled,
            )
        )
    # Less than a degree is no difference, so it must not make a saving look better.
    savings.sort(key=lambda s: s.saves_db / max(s.costs_c, MATTERS_C), reverse=True)
    return tuple(savings)
