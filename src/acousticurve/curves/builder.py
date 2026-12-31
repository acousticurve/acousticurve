"""From the sound test and the cooling test to a set of curves."""

from collections.abc import Mapping, Sequence

from ..measure.cooling_model import CoolingResult, less_load
from ..pairs import Pulses
from ..profile.store import Profile
from .averaging import FullLoad
from .avoid import (
    Apart,
    from_quiet,
    keep_apart,
    louder_than,
    most_louder_db,
    none_moved,
)
from .basis import MARGIN_C, SLOWEST_UNDER_LOAD, Basis, find_basis
from .current import steady_at
from .effects import MATTERS_C, CoolingModel, Effect
from .explain import (
    Faster,
    StillPulsing,
    not_heated,
    only_warmed,
    part_of_full_load,
    runs_faster,
    still_pulses,
    why,
)
from .plan import (
    Curve,
    CurvePlan,
    FanPlan,
    GraphCurve,
    HighestCurve,
    Saving,
    TemperaturePlan,
    unique_name,
)
from .sensors import (
    Followed,
    follow,
    group_alike,
    part_name,
    warmed_by_others,
    was_heated,
)
from .shape import curve_points, towards_full
from .since_check import check_again, slower_since
from .speeds import FULL, Speeds, next_from, total_level

_NARROWEST_C = 10.0
"""Steeper curves make a fan swing."""
_WIDEST_C = 20.0
_CLOSE_C = 5.0
"""Everyday use may come this near to the limit of a part that the test did not heat."""

_UNKNOWN_C = 15.0
"""So far below its limit, fans begin to speed up for a part that the test did not
heat."""
_UNKNOWN_SHARE = 2 / 3
"""Of all the cooling up to full speed, that such a part has before the steep end."""
_SLOWER_AFTER_C = 7.0
"""More than a curve's steepest part cools at once, or the fans would hunt there."""
_UNKNOWN_SLOWER_AFTER_C = 10.0
"""Where nobody knows how much the fans cool. A jump over humming speeds can cool more
than the other one allows for."""

_COLD_C, _COOL_C = 20.0, 50.0
"""Between these a PC counts as cool: every curve is at its quiet speed there."""
_LESS_LOAD_C = 10.0
"""Under load, temperatures differ from the calculated ones by up to this."""
_AS_COOL_C = 0.1
"""Any warmer is a difference: a faster fan can blow warm air at another part."""

_UP_S, _DOWN_S = 2.0, 10.0
_SLOW_UP_S, _SLOW_DOWN_S = 5.0, 30.0


def build_plan(
    profile: Profile,
    cooling: CoolingResult,
    config: Mapping[str, object],
    cooler_c: float = 0.0,
) -> CurvePlan:
    """config: the user's own, in which a fitting averaged sensor may already exist.

    cooler_c: how much further below their limits the temperatures should stay under
    load. No fan gets slower by it, so what was checked stays safe.
    """
    basis = find_basis(profile, cooling, config)
    fans, effects = basis.fans, basis.effects
    confirmed = basis.confirmed(cooling.checked)
    needed = confirmed or basis.quietest()
    model = basis.model.corrected(cooling.checks) if confirmed else basis.model
    if cooler_c > 0:
        needed = basis.cooler(model, needed, cooler_c)
    cool, load = _keep_apart(profile, cooling, config, basis, model, needed)
    speeds = {f: from_quiet(s, cool.percents[f]) for f, s in basis.speeds.items()}
    names = {fan.identifier: fan.name for fan in profile.fans if fan.identifier}
    before, needed = needed, load.percents
    everything = {**basis.others, **needed}
    slower = slower_since(cooling, config, fans) if confirmed else []

    taken: set[str] = set()
    limited = [*basis.sensors, *basis.unmeasured]
    cooled = {e.sensor for several in effects.values() for e in several if e.matters}
    followed = [
        follow(group, cooling, config, taken, _full_load(group, model, basis))
        for group in group_alike(limited, cooling, cooled)
    ]
    temperatures = [_predict(one, model, cooling, everything) for one in followed]
    parts = {sensor: part_name(sensor, cooling).in_text for sensor in limited}
    averaged = {
        sensor: seconds
        for one in followed
        if (seconds := one.averaging.seconds) is not None
        for sensor in one.sensors
    }

    curves: list[Curve] = []
    planned: list[FanPlan] = []
    for fan, result in fans.items():
        graphs = _graphs(
            result.name,
            speeds[fan],
            needed[fan],
            [
                (one, _most(effects[fan], one) is not None, expected.predicted_c)
                for one, expected in zip(followed, temperatures, strict=True)
            ],
            cooling,
            {curve.name.lower() for curve in curves},
        )
        curves += graphs
        own = graphs[0].name
        if len(graphs) > 1:
            taken_now = {curve.name.lower() for curve in curves}
            own = unique_name(f"{result.name} (highest)", taken_now)
            curves.append(HighestCurve(own, tuple(graph.name for graph in graphs)))
        main = max(
            range(len(followed)),
            key=lambda i: _importance(effects[fan], followed[i], temperatures[i]),
        )
        planned.append(
            FanPlan(
                fan,
                result.name,
                speeds[fan].quiet,
                needed[fan],
                own,
                effects[fan],
                why(
                    effects[fan],
                    parts,
                    speeds[fan],
                    needed[fan],
                    before[fan]
                    if before[fan] > next_from(basis.speeds[fan], SLOWEST_UNDER_LOAD)
                    else None,
                    averaged,
                    cooling.names,
                )
                + runs_faster(
                    _faster(fan, basis.speeds[fan].quiet, cool, names),
                    _faster(fan, before[fan], load, names),
                ),
                followed[main].sensors,
                graphs[main].points,
                speeds[fan].skips,
            )
        )

    checked = confirmed is not None and not slower
    notes = [*basis.notes]
    if slower:
        notes.append(check_again(slower))
    unheated = [s for s in limited if not was_heated(s, cooling)]
    without_own = [s for s in unheated if warmed_by_others(s, cooling)]
    if cold := [cooling.names[s] for s in unheated if s not in without_own]:
        notes.append(not_heated(cold))
    if without_own:
        names_of = [cooling.names[s] for s in without_own]
        notes.append(only_warmed(names_of, confirmed=checked))
    if less := less_load(cooling.load_shares):
        notes.append(part_of_full_load(less))
    notes += _still_pulsing(cool, load, names)
    levels = {fan: one.levels for fan, one in speeds.items()}
    return CurvePlan(
        fans=tuple(planned),
        temperatures=tuple(temperatures),
        sensors=tuple(sensor for one in followed for sensor in one.new),
        curves=tuple(curves),
        savings=_savings(basis.model, basis.sensors, speeds, basis.others),
        names={sensor: cooling.names[sensor] for sensor in limited},
        checked=checked,
        change_db=total_level(levels[fan][needed[fan]] for fan in fans)
        - total_level(levels[fan][FULL] for fan in fans),
        notes=tuple(notes),
    )


def _keep_apart(
    profile: Profile,
    cooling: CoolingResult,
    config: Mapping[str, object],
    basis: Basis,
    model: CoolingModel,
    needed: Mapping[str, float],
) -> tuple[Apart, Apart]:
    """The speeds while the PC is cool and those under load, without fans that pulse
    together where that is possible. What a check confirmed stays confirmed, as no fan
    gets slower and no part warmer."""
    pulsing = Pulses(profile).at
    kept = [f.identifier for f in profile.fans if f.identifier not in basis.fans]

    def steady(
        coolest: Mapping[str, float], warmest: Mapping[str, float]
    ) -> dict[str, float]:
        """Of the fans that stay on the user's own curves, where that is known."""
        speeds = {f: steady_at(config, f, coolest, warmest) for f in kept if f}
        return {fan: percent for fan, percent in speeds.items() if percent}

    warm = {s: model.temperature(s, {**basis.others, **needed}) for s in basis.sensors}

    def as_cool(percents: Mapping[str, float]) -> bool:
        everything = {**basis.others, **percents}
        return all(
            model.temperature(sensor, everything) <= celsius + _AS_COOL_C
            for sensor, celsius in warm.items()
        )

    def with_quiet(quiet: Mapping[str, float]) -> dict[str, float]:
        """Under load. No fan is slower there than while the PC is cool."""
        return {fan: max(percent, quiet[fan]) for fan, percent in needed.items()}

    steady_warm = steady(
        {s: t - _LESS_LOAD_C for s, t in warm.items()},
        {s: t + _LESS_LOAD_C for s, t in warm.items()},
    )

    def is_free_under_load(faster: Mapping[str, float]) -> bool:
        """A faster quiet speed can make a fan faster under load as well."""
        then = with_quiet(faster)
        return none_moved(needed, then, pulsing({**steady_warm, **then}))

    quiet = {fan: one.quiet for fan, one in basis.speeds.items()}
    quiet_louder_db = louder_than(basis.speeds, quiet)
    load_louder_db = louder_than(basis.speeds, needed)
    cool = keep_apart(
        pulsing,
        basis.speeds,
        quiet,
        steady(
            dict.fromkeys(cooling.names, _COLD_C), dict.fromkeys(cooling.names, _COOL_C)
        ),
        lambda faster: max(quiet_louder_db(faster), load_louder_db(with_quiet(faster))),
        lambda faster: as_cool(with_quiet(faster)),
        is_free_under_load,
    )
    load = keep_apart(
        pulsing,
        basis.speeds,
        with_quiet(cool.percents),
        steady_warm,
        load_louder_db,
        as_cool,
    )
    return cool, load


def _still_pulsing(cool: Apart, load: Apart, names: Mapping[str, str]) -> list[str]:
    """A note for each group of fans, also if it pulses at both sets of speeds."""
    notes: dict[tuple[frozenset[str], bool], list[StillPulsing]] = {}
    for apart, when in ((cool, "while your PC is cool"), (load, "under load")):
        for group in apart.left:
            fans = [fan for fan in names if fan in group.percents]
            one = StillPulsing(
                [names[fan] for fan in fans],
                [group.percents[fan] for fan in fans],
                when,
                group.heard,
                most_louder_db(heard=group.heard),
                apart.unchecked,
            )
            notes.setdefault((frozenset(fans), group.heard), []).append(one)
    return [still_pulses(times) for times in notes.values()]


def _faster(
    fan: str, before: float, apart: Apart, names: Mapping[str, str]
) -> Faster | None:
    pairs = apart.because.get(fan, ())
    others = dict.fromkeys(f for pair in pairs for f in pair.fans if f != fan)
    if not others:
        return None
    # People can give two fans one name.
    called = [
        f"the other {names[f]}" if names[f] == names[fan] else names[f] for f in others
    ]
    heard = any(pair.heard for pair in pairs)
    return Faster(before, apart.percents[fan], tuple(called), heard)


def _most(effects: Sequence[Effect], followed: Followed) -> float | None:
    """How much this fan cools these at most. None if it makes no difference."""
    degrees = [e.degrees for e in effects if e.matters and e.sensor in followed.sensors]
    return max(degrees, default=None)


def _importance(
    effects: Sequence[Effect], followed: Followed, plan: TemperaturePlan
) -> tuple[bool, float, float]:
    """The part that a fan cools most, or else the one closest to its limit."""
    most = _most(effects, followed)
    expected = float("-inf") if plan.predicted_c is None else plan.predicted_c
    return most is not None, most or 0.0, expected - plan.limit_c


def _graphs(
    fan: str,
    speeds: Speeds,
    needed: float,
    followed: Sequence[tuple[Followed, bool, float | None]],
    cooling: CoolingResult,
    taken: set[str],
) -> list[GraphCurve]:
    """One for each part, also for those that this fan did not cool in the test: another
    load may heat what it does cool. followed: also whether it did, and how warm the
    part gets under the load of the test."""
    made: list[GraphCurve] = []
    for one, cools, expected_c in followed:
        limit = cooling.limits[one.sensors[0]]
        start, at_top = (
            _rise(one, limit, needed, speeds, cools=cools)
            if one.heated
            else _rise_for_unknown(one, limit, needed, speeds, expected_c)
        )
        up, down = (_UP_S, _DOWN_S) if one.sudden else (_SLOW_UP_S, _SLOW_DOWN_S)
        name = unique_name(f"{fan} from {one.name}", taken)
        taken = taken | {name.lower()}
        made.append(
            GraphCurve(
                name,
                one.source,
                curve_points(
                    speeds.quiet, at_top, start, limit - MARGIN_C, limit, speeds.gaps
                ),
                # Averaging already holds back short spikes.
                0.0 if one.averaging.seconds is not None else up,
                down,
                _SLOWER_AFTER_C if one.heated else _UNKNOWN_SLOWER_AFTER_C,
            )
        )
    return made


def _rise(
    followed: Followed, limit: float, needed: float, speeds: Speeds, *, cools: bool
) -> tuple[float, float]:
    """Where a curve leaves the quiet speed, and its speed just under the limit."""
    top = limit - MARGIN_C
    usual = followed.everyday_c
    if cools:
        latest, earliest = top - _NARROWEST_C, top - _WIDEST_C
        return max(earliest, min(earliest if usual is None else usual, latest)), needed
    # Faster would only be louder: the test had this part under load.
    return top if needed <= speeds.quiet else top - _NARROWEST_C, needed


def _rise_for_unknown(
    followed: Followed,
    limit: float,
    needed: float,
    speeds: Speeds,
    expected_c: float | None,
) -> tuple[float, float]:
    """The same for a part that the test did not heat. Nobody knows which speed it
    needs, so the curve goes all the way to full speed, and begins early for that."""
    # But it must not make normal use louder, or the load that the test did have.
    start = max(
        limit - _UNKNOWN_C,
        min(expected_c or 0.0, limit - _NARROWEST_C),
        min(followed.everyday_c or 0.0, limit - _CLOSE_C),
    )
    at_top = towards_full(speeds.quiet, _UNKNOWN_SHARE)
    return start, next_from(speeds, max(needed, at_top))


def _full_load(
    group: tuple[str, ...], model: CoolingModel, basis: Basis
) -> FullLoad | None:
    known = [sensor for sensor in group if sensor in model.sensors]
    if not known:
        return None
    few = basis.few_cores

    def hottest(percents: Mapping[str, float]) -> float:
        found = [model.temperature(sensor, percents) for sensor in known]
        if few is not None:
            hotter = [sensor for sensor in known if sensor in few.hotter_c]
            found += [few.temperature(model, sensor, percents) for sensor in hotter]
        return max(found)

    return FullLoad(
        hottest({**basis.others, **dict.fromkeys(basis.speeds, FULL)}),
        hottest({**basis.others, **{fan: s.quiet for fan, s in basis.speeds.items()}}),
    )


def _predict(
    one: Followed,
    model: CoolingModel,
    cooling: CoolingResult,
    percents: Mapping[str, float],
) -> TemperaturePlan:
    expected = {
        sensor: model.temperature(sensor, percents)
        for sensor in one.sensors
        if sensor in model.sensors
    }
    warmest = max(expected, key=expected.__getitem__, default=one.sensors[0])
    return TemperaturePlan(
        one.name,
        one.sensors,
        cooling.limits[warmest],
        expected.get(warmest),
        not model.was_tested(percents),
        warmest in expected and model.was_settled(warmest, percents),
        one.averaging,
        one.heated,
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
