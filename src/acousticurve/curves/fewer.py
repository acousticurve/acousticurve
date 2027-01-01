"""The same cooling with fewer curves and sensors. FanControl shows a card for each.

Temperatures with exactly the same curve share it: it then follows the hottest of them.
That is a sensor more, so it is only made where it saves more than that.

Those of one part, such as all cores of a CPU, can share one even if their curves
differ, if they reach full speed at the same temperature and wait alike. At each
temperature it has the speed of the fastest of them, so no fan gets slower. Under full
load no fan may get faster either, as the speeds there are what the user has seen.

Two drives are two parts: one can be warm while the other is cool, and would get the
faster curve of it.
"""

import math
import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import combinations, pairwise

from ..fancontrol.options import device_of
from .explain import listed
from .plan import (
    AveragedSensor,
    Curve,
    CurvePlan,
    FanPlan,
    GraphCurve,
    HighestCurve,
    HottestSensor,
    Point,
    Sensor,
    unique_name,
)
from .speeds import FULL

type _Group = frozenset[str]
"""Sensors, by identifier. None of them is a hottest one of the plan."""

_HOTTEST = re.compile(r" \(hottest\)( \d+)?$")
_ON_THE_LINE = 1e-9
"""Percent."""
_DIGITS = 3
"""Of a temperature. Jumps in the curves are as narrow as that."""
_SOONER_C = 0.5
"""Full speed may come so much sooner than now, but never later. It comes above the
limit, or close to it for a fan that hums just below full speed."""
_FASTER = 0.5
"""Percent. So much faster counts as the same speed."""
_WARMER_C = 5
"""Than the plan expects."""
_LONG = 40
"""Letters, for the names of several fans or parts."""
_MOST_AT_ONCE = 4
"""More groups than this hardly ever make up one curve."""


@dataclass(frozen=True)
class _Shape:
    """Curves with the same one give the same speed at the same temperature."""

    points: tuple[Point, ...]
    response_up_s: float
    response_down_s: float
    slower_after_c: float


@dataclass(frozen=True)
class _Kind:
    """Curves of the same one can be joined."""

    part: str
    device: str
    """Its sensors get warm together. One drive can be warm while another is cool."""
    end_c: float
    """Full speed from here at the latest."""
    response_up_s: float
    response_down_s: float
    slower_after_c: float


def with_fewer_cards(plan: CurvePlan) -> CurvePlan:
    """Joins only the kinds of curves for which that saves cards, as a joined one can
    make a fan faster."""
    parts = _Parts(plan)
    graphs = [graph for fan in plan.fans for graph in _graphs(plan, fan.curve)]
    joined = [*dict.fromkeys(kind for g in graphs if (kind := parts.kind(g)))]
    best = _shared(plan, joined)
    for kind in tuple(joined):
        fewer = [one for one in joined if one != kind]
        without = _shared(plan, fewer)
        if _cards(without) <= _cards(best):
            joined, best = fewer, without
    return best


def _cards(plan: CurvePlan) -> int:
    return len(plan.curves) + len(plan.sensors)


def _shared(plan: CurvePlan, joined: Collection[_Kind]) -> CurvePlan:
    """What a fan runs at is the highest of its curves, so the hottest of some parts on
    one curve is the same as each of them on a curve like that."""
    parts = _Parts(plan)
    wanted = {
        fan.identifier: parts.shapes(_graphs(plan, fan.curve), joined)
        for fan in plan.fans
    }
    chosen = _choose(
        [*wanted.values()],
        [parts.behind(s.identifier) for s in plan.sensors if _is_hottest(s)],
    )
    return _Writer(plan, parts, chosen).write(wanted)


def _is_hottest(sensor: Sensor) -> bool:
    return isinstance(sensor, HottestSensor)


def _graphs(plan: CurvePlan, name: str) -> list[GraphCurve]:
    curves = {curve.name: curve for curve in plan.curves}
    own = curves[name]
    if isinstance(own, GraphCurve):
        return [own]
    return [graph for part in own.curves for graph in _graphs(plan, part)]


class _Parts:
    """What the curves of a plan follow in the end, and how that is called."""

    def __init__(self, plan: CurvePlan) -> None:
        self._hottest = {
            s.identifier: s for s in plan.sensors if isinstance(s, HottestSensor)
        }
        self._names = dict(plan.names) | {
            s.identifier: plan.names.get(s.source, s.name)
            for s in plan.sensors
            if isinstance(s, AveragedSensor)
        }
        graphs = [c for c in plan.curves if isinstance(c, GraphCurve)]
        self._part_of = {s: c.part for c in graphs for s in self._sources(c.sensor)}
        self._order = [*self._part_of]
        self._under_load = {
            sensor: one.predicted_c
            for one in plan.temperatures
            for sensor in one.sensors
            if one.predicted_c is not None
        }

    def _sources(self, sensor: str) -> tuple[str, ...]:
        made = self._hottest.get(sensor)
        return (sensor,) if made is None else made.sources

    def behind(self, sensor: str) -> _Group:
        return frozenset(self._sources(sensor))

    def in_order(self, group: _Group) -> tuple[str, ...]:
        return tuple(sensor for sensor in self._order if sensor in group)

    def kind(self, graph: GraphCurve) -> _Kind | None:
        """None if it cannot be joined, as also when nobody knows how hot it gets."""
        devices = {device_of(one) or one for one in graph.measures}
        known = all(one in self._under_load for one in graph.measures)
        if not graph.part or len(devices) != 1 or not known:
            return None
        return _Kind(
            graph.part,
            devices.pop(),
            graph.points[-1][0],
            graph.response_up_s,
            graph.response_down_s,
            graph.slower_after_c,
        )

    def shapes(
        self, graphs: Sequence[GraphCurve], joined: Collection[_Kind]
    ) -> list[tuple[_Shape, _Group]]:
        """Of one fan."""
        alike: list[list[GraphCurve]] = []
        for graph in sorted(graphs, key=_full_from):
            kind, full = self.kind(graph), _full_from(graph)
            own = (
                some
                for some in alike
                if kind in joined
                and kind == self.kind(some[0])
                and round(full - _full_from(some[0]), _DIGITS) <= _SOONER_C
                and self._is_as_quiet([*some, graph], graphs)
            )
            some = next(own, None)
            if some is None:
                alike.append([graph])
            else:
                some.append(graph)
        found: dict[_Shape, _Group] = {}
        for some in sorted(alike, key=lambda some: min(map(graphs.index, some))):
            shape = _shape(replace(some[0], points=_fastest([g.points for g in some])))
            group = frozenset[str]().union(*(self.behind(g.sensor) for g in some))
            found[shape] = found.get(shape, frozenset()) | group
        return [*found.items()]

    def _is_as_quiet(
        self, joined: Sequence[GraphCurve], graphs: Sequence[GraphCurve]
    ) -> bool:
        """Whether the fan gets no faster under full load, also in a warmer room."""
        for warmer in range(_WARMER_C + 1):
            needed = max(self._asks_under_load([graph], warmer) for graph in graphs)
            if self._asks_under_load(joined, warmer) > needed + _FASTER:
                return False
        return True

    def _asks_under_load(self, joined: Sequence[GraphCurve], warmer: int) -> float:
        """Zero if nobody knows how hot these parts get."""
        sensors = {sensor for graph in joined for sensor in graph.measures}
        known = [self._under_load[one] for one in sensors if one in self._under_load]
        if not known:
            return 0.0
        return max(_at(graph.points, max(known) + warmer) for graph in joined)

    def hottest_of(self, group: _Group) -> HottestSensor | None:
        """The one that the plan already has."""
        same = (s for s in self._hottest.values() if frozenset(s.sources) == group)
        return next(same, None)

    def called(self, group: _Group) -> str:
        """Without that it is the hottest of them."""
        parts = {self._part_of[sensor] for sensor in group}
        if len(group) > 1 and len(parts) == 1 and "" not in parts:
            own = self.hottest_of(group)
            return parts.pop() if own is None else _HOTTEST.sub("", own.name)
        names: dict[str, None] = {}
        known = [s for s in self._hottest.values() if group.issuperset(s.sources)]
        for sensor in self.in_order(group):
            own = next((s for s in known if sensor in s.sources), None)
            other = self._names.get(sensor) or sensor.partition("/")[2]
            names[other if own is None else _HOTTEST.sub("", own.name)] = None
        return _shortly(names)


def _shape(graph: GraphCurve) -> _Shape:
    return _Shape(
        _corners(graph.points),
        graph.response_up_s,
        graph.response_down_s,
        graph.slower_after_c,
    )


def _full_from(graph: GraphCurve) -> float:
    """Before the end of the curve, if the fan hums just below full speed."""
    return next((x for x, y in graph.points if y >= FULL), math.inf)


def _fastest(curves: Sequence[Sequence[Point]]) -> tuple[Point, ...]:
    """At each temperature the highest of these."""
    if len(curves) == 1:
        return tuple(curves[0])
    corners = {x for points in curves for x, _ in points}
    for left, right in pairwise(sorted(corners)):
        ends = [(_at(points, left), _at(points, right)) for points in curves]
        for (a0, a1), (b0, b1) in combinations(ends, 2):
            if (a0 - b0) * (a1 - b1) < 0:
                share = (a0 - b0) / ((a0 - b0) - (a1 - b1))
                corners.add(round(left + (right - left) * share, _DIGITS))
    return tuple((x, max(_at(points, x) for points in curves)) for x in sorted(corners))


def _at(points: Sequence[Point], degrees: float) -> float:
    before = [(x, y) for x, y in points if x <= degrees]
    after = [(x, y) for x, y in points if x > degrees]
    if not before or not after:
        return points[-1][1] if before else points[0][1]
    (x0, y0), (x1, y1) = before[-1], after[0]
    return y0 + (y1 - y0) * (degrees - x0) / (x1 - x0)


def _corners(points: Sequence[Point]) -> tuple[Point, ...]:
    """Without the points that lie on the line between their neighbours."""
    kept = [*points]
    at = 1
    while at < len(kept) - 1:
        (x0, y0), (x, y), (x1, y1) = kept[at - 1 : at + 2]
        if abs(y0 + (y1 - y0) * (x - x0) / (x1 - x0) - y) < _ON_THE_LINE:
            del kept[at]
        else:
            at += 1
    return tuple(kept)


def _choose(
    wanted: Sequence[Sequence[tuple[_Shape, _Group]]], now: Sequence[_Group]
) -> list[_Group]:
    """wanted: of each fan. The groups that get a sensor, so that there are as few cards
    as possible. Of equal answers the one closest to what the plan has now."""
    everything = dict.fromkeys(group for shapes in wanted for _, group in shapes)
    groups = [group for group in everything if len(group) > 1]
    shared = (a & b for a, b in combinations(groups, 2))
    possible = {*groups, *now, *(group for group in shared if len(group) > 1)}
    # Sorted, as the answer must not differ from one run to the next.
    candidates = sorted(possible, key=lambda group: (-len(group), sorted(group)))
    covers: dict[tuple[_Group, frozenset[_Group]], list[_Group]] = {}

    def cover(group: _Group, chosen: Collection[_Group]) -> list[_Group]:
        key = group, frozenset(one for one in chosen if one <= group)
        if key not in covers:
            covers[key] = _cover(group, [one for one in candidates if one in key[1]])
        return covers[key]

    def cards(chosen: Collection[_Group]) -> int:
        fans = {
            tuple(
                (shape, part)
                for shape, group in shapes
                for part in cover(group, chosen)
            )
            for shapes in wanted
        }
        curves = {curve for fan in fans for curve in fan}
        return len(chosen) + len(curves) + sum(len(fan) > 1 for fan in fans)

    best = [group for group in candidates if group in now]
    none: list[_Group] = []
    for start in (best, none, [group for group in candidates if group in groups]):
        chosen = start
        while True:
            others = [
                [one for one in chosen if one != group]
                if group in chosen
                else [*chosen, group]
                for group in candidates
            ]
            better = min(others, key=cards, default=chosen)
            if cards(better) >= cards(chosen):
                break
            chosen = better
        if cards(chosen) < cards(best):
            best = chosen
    return best


def _cover(group: _Group, chosen: Collection[_Group]) -> list[_Group]:
    """The fewest sensors that make up this group. Single ones always can. One sensor
    may be in two of them, as only the highest speed counts."""
    usable = [one for one in chosen if one <= group]
    best = [frozenset([sensor]) for sensor in sorted(group)]
    for number in range(1, min(len(usable), _MOST_AT_ONCE) + 1):
        for some in combinations(usable, number):
            left = group.difference(*some)
            if number + len(left) < len(best):
                best = [*some, *(frozenset([sensor]) for sensor in sorted(left))]
    return best


class _Writer:
    def __init__(
        self, plan: CurvePlan, parts: _Parts, chosen: Sequence[_Group]
    ) -> None:
        self._plan = plan
        self._parts = parts
        self._chosen = chosen
        self._taken: set[str] = set()

    def write(self, wanted: dict[str, list[tuple[_Shape, _Group]]]) -> CurvePlan:
        plan = self._plan
        cut = {
            fan: [
                (shape, part)
                for shape, group in shapes
                for part in self._in_order(_cover(group, self._chosen))
            ]
            for fan, shapes in wanted.items()
        }
        users: dict[tuple[_Shape, _Group], list[str]] = {}
        for fan, pieces in cut.items():
            for piece in pieces:
                users.setdefault(piece, []).append(fan)
        sensors = self._sensors(part for _, part in users)
        curves: dict[str, Curve] = {}
        named: dict[tuple[_Shape, _Group], str] = {}
        own: dict[tuple[str, ...], str] = {}
        chosen: dict[str, str] = {}
        fans = {fan.identifier: fan for fan in plan.fans}
        for fan, pieces in cut.items():
            for piece in pieces:
                if piece not in named:
                    curve = self._graph(piece, [fans[f] for f in users[piece]])
                    source = sensors.get(piece[1])
                    if source is not None:
                        curve = replace(curve, sensor=source.identifier)
                    named[piece] = curve.name
                    curves[curve.name] = curve
            names = tuple(named[piece] for piece in pieces)
            if len(names) == 1:
                chosen[fan] = names[0]
                continue
            if names not in own:
                same = [fans[f].name for f, other in cut.items() if other == pieces]
                own[names] = self._new(f"{_shortly(same)} (highest)")
                curves[own[names]] = HighestCurve(own[names], names)
            chosen[fan] = own[names]
        made = [s for s in plan.sensors if isinstance(s, AveragedSensor)]
        return replace(
            plan,
            fans=tuple(replace(f, curve=chosen[f.identifier]) for f in plan.fans),
            sensors=(*made, *sensors.values()),
            curves=tuple(curves.values()),
        )

    def _in_order(self, groups: Iterable[_Group]) -> list[_Group]:
        everything = self._parts.in_order(frozenset[str]().union(*groups))
        return sorted(groups, key=lambda group: min(map(everything.index, group)))

    def _sensors(self, groups: Iterable[_Group]) -> dict[_Group, HottestSensor]:
        found: dict[_Group, HottestSensor] = {}
        kept = {g: self._parts.hottest_of(g) for g in groups if len(g) > 1}
        taken = {s.name.lower() for s in (*self._plan.sensors, *kept.values()) if s}
        for group, own in kept.items():
            if own is None:
                name = unique_name(f"{self._parts.called(group)} (hottest)", taken)
                taken.add(name.lower())
                own = HottestSensor(name, self._parts.in_order(group))
            found[group] = own
        return found

    def _graph(
        self, piece: tuple[_Shape, _Group], fans: Sequence[FanPlan]
    ) -> GraphCurve:
        """Its sensor is only right for a single part."""
        shape, group = piece
        same = [
            curve
            for fan in fans
            for curve in _graphs(self._plan, fan.curve)
            if self._parts.behind(curve.sensor) <= group
        ]
        names = [fan.name for fan in fans]
        late = all(curve.late for curve in same)
        called = self._parts.called(group) + (" (hottest)" if len(group) > 1 else "")
        words = f" if {called} stays too hot" if late else f" from {called}"
        for curve in same:
            whose = next((name for name in names if curve.name.startswith(name)), None)
            if whose and self._parts.behind(curve.sensor) == group:
                words = curve.name.removeprefix(whose)  # as the plan calls it
                break
        return GraphCurve(
            self._new(f"{_shortly(names)}{words}"),
            min(group),
            shape.points,
            shape.response_up_s,
            shape.response_down_s,
            shape.slower_after_c,
            late,
            same[0].part if len({curve.part for curve in same}) == 1 else "",
            tuple(dict.fromkeys(one for curve in same for one in curve.measures)),
        )

    def _new(self, name: str) -> str:
        name = unique_name(name, self._taken)
        self._taken.add(name.lower())
        return name


def _shortly(names: Iterable[str]) -> str:
    """Not all of them if that gets long."""
    first, *rest = dict.fromkeys(names)
    if len(rest) < 3 and len(all_of_them := listed([first, *rest])) <= _LONG:
        return all_of_them
    if len(rest) > 2 and len(two := f"{first}, {rest[0]}") <= _LONG:
        return f"{two} and {len(rest) - 1} others"
    return f"{first} and {len(rest)} other{'s' * (len(rest) > 1)}" if rest else first
