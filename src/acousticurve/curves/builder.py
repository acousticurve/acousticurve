"""From the sound test and the cooling test to a set of curves."""

from collections.abc import Mapping, Sequence

from ..measure.cooling_model import CoolingResult
from ..profile.store import Profile
from .basis import MARGIN_C, find_basis
from .effects import MATTERS_C, CoolingModel, Effect
from .plan import (
    Curve,
    CurvePlan,
    FanPlan,
    FlatCurve,
    GraphCurve,
    HighestCurve,
    Saving,
    TemperaturePlan,
    unique_name,
)
from .sensors import Followed, follow, group_alike
from .shape import curve_points
from .speeds import FULL, Speeds, total_level

_NARROWEST_C = 10.0
"""Steeper curves make a fan swing."""
_WIDEST_C = 20.0

_UP_S, _DOWN_S = 2.0, 10.0
_SLOW_UP_S, _SLOW_DOWN_S = 5.0, 30.0


def build_plan(
    profile: Profile, cooling: CoolingResult, config: Mapping[str, object]
) -> CurvePlan:
    """config: the user's own, in which a fitting averaged sensor may already exist."""
    basis = find_basis(profile, cooling)
    model, fans, speeds = basis.model, basis.fans, basis.speeds
    sensors, effects, others = basis.sensors, basis.effects, basis.others
    needed = basis.quietest()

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
    everything = {**others, **needed}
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
        notes=tuple(basis.notes),
    )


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
