"""From the sound test and the cooling test to a set of curves."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from ..fancontrol.board import is_board
from ..measure.board_sensors import MATTERS_ON_BOARD_C, wrong_sensors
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
from .basis import SLOWEST_UNDER_LOAD, Basis, find_basis
from .current import steady_at
from .effects import MATTERS_C, CoolingModel, Effect
from .explain import (
    ABOVE_A_LIMIT,
    NOT_HEATED_WARMER,
    Faster,
    StillPulsing,
    not_heated,
    only_warmed,
    part_of_full_load,
    runs_faster,
    still_pulses,
    why,
)
from .needs import Need
from .plan import (
    Curve,
    CurvePlan,
    FanPlan,
    GraphCurve,
    HighestCurve,
    Saving,
    Sensor,
    TemperaturePlan,
    unique_name,
)
from .sensors import (
    Followed,
    follow,
    group_alike,
    over_a_minute,
    part_name,
    warmed_by_others,
    was_heated,
)
from .shape import curve_points, last_resort, towards_full
from .since_check import check_again, slower_since
from .speeds import FULL, Speeds, next_from, total_level

_NARROWEST_C = 10.0
"""Steeper curves make a fan swing."""
_WIDEST_C = 20.0
"""Only for a chip. RAM and drives can be so warm without any work, and would never let
the fans be quiet."""
_CLOSE_C = 5.0
"""Everyday use may come this near to the limit of a part that the test did not heat."""

_UNKNOWN_C = 15.0
"""So far below its limit, fans begin to speed up for a part that the test did not
heat. Nobody knows which speed it needs, and that is not a lower limit: at its limit it
still has a third of all the cooling left."""
_UNKNOWN_SHARE = 2 / 3
"""Of all the cooling up to full speed, that such a part has at its limit."""
_SLOWER_AFTER_C = 7.0
"""More than a curve's steepest part cools at once, or the fans would hunt there."""
_UNKNOWN_SLOWER_AFTER_C = 10.0
"""For a chip of which nobody knows how much the fans cool it. A jump over humming
speeds can cool more than the other one allows for."""
_SLOW_PART_SLOWER_AFTER_C = 5.0
"""For RAM and drives. After a load they cool down for many minutes, to a temperature
not far below the start of their curve."""
_BOARD_SLOWER_AFTER_C = 10.0
"""One fan can cool a voltage regulator by a lot. It is seldom near its limit, so this
keeps no fan fast after a load."""

_COLD_C, _COOL_C = 20.0, 50.0
"""Between these a PC counts as cool: every curve is at its quiet speed there."""
_LESS_LOAD_C = 10.0
"""Under load, temperatures differ from the calculated ones by up to this."""
_AS_COOL_C = 0.1
"""Any warmer is a difference: a faster fan can blow warm air at another part."""

_UP_S, _DOWN_S = 2.0, 10.0
_SLOW_UP_S, _SLOW_DOWN_S = 5.0, 30.0


def build_plan(
    profile: Profile, cooling: CoolingResult, config: Mapping[str, object]
) -> CurvePlan:
    """config: the user's own, in which a fitting averaged sensor may already exist."""
    basis = find_basis(profile, cooling, config)
    fans, effects = basis.fans, basis.effects
    confirmed = basis.confirmed(cooling.checked)
    needed = confirmed or basis.quietest()
    model = basis.model.corrected(cooling.checks) if confirmed else basis.model
    # A fan that cools nothing gains nothing from its slowest speed under load.
    idle = {f: percent for f, percent in basis.idle.items() if needed[f] <= percent}
    needed = {**needed, **{fan: basis.speeds[fan].quiet for fan in idle}}
    cool, load = _keep_apart(profile, cooling, config, basis, model, needed)
    speeds = {f: from_quiet(s, cool.percents[f]) for f, s in basis.speeds.items()}
    names = {fan.identifier: fan.name for fan in profile.fans if fan.identifier}
    before, needed = needed, load.percents
    everything = {**basis.others, **needed}
    everything |= {f: p for f, p in idle.items() if needed[f] == speeds[f].quiet}
    slower = slower_since(cooling, config, fans) if confirmed else []

    taken: set[str] = set()
    limited = [*basis.sensors, *basis.unmeasured]
    followed = [
        follow(group, cooling, config, taken, _full_load(group, model, basis))
        for group in group_alike(limited, cooling, {*basis.targets})
    ]
    temperatures = [_predict(one, model, cooling, everything) for one in followed]
    needs = basis.needs(
        cooling.checks if confirmed else None,
        speeds,
        needed,
        [one.sensors for one in followed],
    )
    parts = {sensor: part_name(sensor, cooling).in_text for sensor in limited}
    kinds = {
        sensor: "Motherboard" if is_board(sensor) else part_name(sensor, cooling).name
        for sensor in limited
    }
    averaged = {
        sensor: seconds
        for one in followed
        if (seconds := one.averaging.seconds) is not None
        for sensor in one.sensors
    }

    calm: dict[int, tuple[str, tuple[Sensor, ...]]] = {}
    curves: list[Curve] = []
    planned: list[FanPlan] = []
    for fan, result in fans.items():
        taken_now = {curve.name.lower() for curve in curves}
        named: list[tuple[int, GraphCurve]] = []
        nets: list[tuple[int, GraphCurve]] = []
        until = ABOVE_A_LIMIT
        for at, (one, expected) in enumerate(zip(followed, temperatures, strict=True)):
            rise = _rise(
                fan,
                one,
                cooling.limits[one.sensors[0]],
                needed[fan],
                speeds[fan],
                needs.get(one.sensors),
                expected.predicted_c,
                warmed=any(warmed_by_others(s, cooling) for s in one.sensors),
            )
            if rise is not None:
                graph = _graph(result.name, one, speeds[fan], rise, taken_now)
                graph = replace(graph, part=kinds[one.sensors[0]])
                taken_now.add(graph.name.lower())
                named.append((at, graph))
                if rise.start_c < rise.limit_c:
                    until = NOT_HEATED_WARMER
            else:
                if at not in calm:
                    calm[at] = over_a_minute(one, cooling, taken)
                net = _net(
                    result.name,
                    one,
                    calm[at][0],
                    cooling.limits[one.sensors[0]],
                    speeds[fan],
                    taken_now,
                )
                net = replace(net, part=kinds[one.sensors[0]])
                taken_now.add(net.name.lower())
                nets.append((at, net))
        graphs = [graph for _, graph in (*named, *nets)]
        curves += graphs
        own = graphs[0].name
        if len(graphs) > 1:
            own = unique_name(f"{result.name} (highest)", taken_now)
            curves.append(HighestCurve(own, tuple(graph.name for graph in graphs)))
        main, shown = max(
            named or nets,
            key=lambda pair: _importance(
                effects[fan],
                followed[pair[0]],
                temperatures[pair[0]],
                on_board=is_board(followed[pair[0]].sensors[0]),
            ),
        )
        follows = {
            sensor
            for sensors, need in needs.items()
            if fan in need.cools
            for sensor in sensors
        }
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
                    follows,
                    parts,
                    speeds[fan],
                    needed[fan],
                    before[fan]
                    if before[fan] > next_from(basis.speeds[fan], SLOWEST_UNDER_LOAD)
                    else None,
                    averaged,
                    cooling.names,
                    until=until,
                    on_board=_cooled_on_board(fan, speeds[fan].quiet, model, cooling),
                )
                + runs_faster(
                    _faster(fan, basis.speeds[fan].quiet, cool, names),
                    _faster(fan, before[fan], load, names),
                ),
                followed[main].sensors,
                shown.points,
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
        sensors=(
            *(sensor for one in followed for sensor in one.new),
            *(sensor for _, new in calm.values() for sensor in new),
        ),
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
    effects: Sequence[Effect],
    followed: Followed,
    plan: TemperaturePlan,
    *,
    on_board: bool,
) -> tuple[bool, bool, float, float]:
    """The part that a fan cools most, or else the one closest to its limit. The board
    comes last: its parts are often far below any limit."""
    most = _most(effects, followed)
    expected = float("-inf") if plan.predicted_c is None else plan.predicted_c
    return most is not None, not on_board, most or 0.0, expected - plan.limit_c


def _cooled_on_board(
    fan: str, slowest: float, model: CoolingModel, cooling: CoolingResult
) -> tuple[str, ...]:
    """The parts without a limit, the one that it cools most first."""
    wrong = wrong_sensors(cooling)
    found: dict[str, float] = {}
    for sensor in model.sensors:
        if sensor in cooling.limits or sensor in wrong or not is_board(sensor):
            continue
        part, effect = part_name(sensor, cooling), model.effect(fan, sensor, slowest)
        if part.is_hidden or effect.degrees < MATTERS_ON_BOARD_C or not effect.matters:
            continue
        found[part.short] = max(found.get(part.short, 0.0), effect.degrees)
    return tuple(sorted(found, key=lambda short: -found[short]))


@dataclass(frozen=True)
class _Rise:
    start_c: float
    limit_c: float
    at_limit: float
    """Percent."""


def _rise(
    fan: str,
    followed: Followed,
    limit: float,
    needed: float,
    speeds: Speeds,
    need: Need | None,
    expected_c: float | None,
    *,
    warmed: bool,
) -> _Rise | None:
    """How one part speeds up this fan. None if the fan does not cool it, as
    far as the test shows.

    needed: with every part hot. need: what this part needs by itself. expected_c: how
    warm it gets under the load of the test. warmed: by the heat of other parts, which
    shows as well what each fan does for it.
    """
    if not followed.heated and (need is None or not warmed):
        start, at_limit = _rise_for_unknown(followed, limit, needed, speeds, expected_c)
        return _Rise(start, limit, at_limit)
    if need is None:
        # No fan cooled it noticeably. If it gets too hot all the same, all have to try.
        return _Rise(limit, limit, speeds.quiet)
    if fan not in need.helps:
        return None
    at_limit = need.speeds.get(fan)
    if not followed.heated and fan in need.cools:
        # Nobody knows how much more it needs with a load of its own.
        at_limit = max(needed, at_limit or 0.0)
    if at_limit is None:
        return _Rise(limit, limit, speeds.quiet)
    usual = followed.everyday_c
    latest = limit - _NARROWEST_C
    earliest = limit - _WIDEST_C if followed.chip else latest
    start = max(earliest, min(earliest if usual is None else usual, latest))
    return _Rise(start, limit, at_limit)


def _graph(
    fan: str,
    one: Followed,
    speeds: Speeds,
    rise: _Rise,
    taken: set[str],
) -> GraphCurve:
    up, down = (_UP_S, _DOWN_S) if one.sudden else (_SLOW_UP_S, _SLOW_DOWN_S)
    if is_board(one.sensors[0]):
        slower_after = _BOARD_SLOWER_AFTER_C
    elif not one.chip:
        slower_after = _SLOW_PART_SLOWER_AFTER_C
    elif one.heated:
        slower_after = _SLOWER_AFTER_C
    else:
        slower_after = _UNKNOWN_SLOWER_AFTER_C
    return GraphCurve(
        unique_name(f"{fan} from {one.name}", taken),
        one.source,
        curve_points(
            speeds.quiet, rise.at_limit, rise.start_c, rise.limit_c, speeds.gaps
        ),
        # Averaging already holds back short spikes.
        0.0 if one.averaging.seconds is not None else up,
        down,
        slower_after,
    )


def _net(
    fan: str,
    one: Followed,
    source: str,
    limit: float,
    speeds: Speeds,
    taken: set[str],
) -> GraphCurve:
    """For a fan that does not cool this part, as far as the test shows. Another fan can
    break, and a load can be new. source: of the part, without jumps of some seconds."""
    return GraphCurve(
        unique_name(f"{fan} if {one.name} stays too hot", taken),
        source,
        last_resort(speeds.quiet, limit, speeds.gaps),
        _SLOW_UP_S,
        _SLOW_DOWN_S,
        _SLOWER_AFTER_C,
        late=True,
    )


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
        limit - (_CLOSE_C if followed.hard_disk else _UNKNOWN_C),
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
