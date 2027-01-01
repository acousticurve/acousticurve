"""The same speeds with fewer curves and sensors. FanControl shows a card for each.

Parts with exactly the same curve share it: it then follows the hottest of them. That
is a sensor more, so it is only made where it saves more than that.
"""

import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import combinations

from .explain import listed
from .plan import (
    AveragedSensor,
    Curve,
    CurvePlan,
    GraphCurve,
    HighestCurve,
    HottestSensor,
    Point,
    Sensor,
    unique_name,
)

type _Group = frozenset[str]
"""Sensors, by identifier. None of them is a hottest one of the plan."""

_HOTTEST = re.compile(r" \(hottest\)( \d+)?$")
_ON_THE_LINE = 1e-9
"""Percent."""
_MOST_AT_ONCE = 4
"""More groups than this hardly ever make up one curve."""


@dataclass(frozen=True)
class _Shape:
    """Curves with the same one give the same speed at the same temperature."""

    points: tuple[Point, ...]
    response_up_s: float
    response_down_s: float
    slower_after_c: float


def with_fewer_cards(plan: CurvePlan) -> CurvePlan:
    """What a fan runs at is the highest of its curves, so the hottest of some parts on
    one curve is the same as each of them on a curve like that."""
    parts = _Parts(plan)
    wanted = {
        fan.identifier: parts.shapes(_graphs(plan, fan.curve)) for fan in plan.fans
    }
    chosen = _choose(
        {(shape, group) for shapes in wanted.values() for shape, group in shapes},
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
        found = [c.sensor for c in plan.curves if isinstance(c, GraphCurve)]
        self._order = [*dict.fromkeys(s for one in found for s in self._sources(one))]

    def _sources(self, sensor: str) -> tuple[str, ...]:
        made = self._hottest.get(sensor)
        return (sensor,) if made is None else made.sources

    def behind(self, sensor: str) -> _Group:
        return frozenset(self._sources(sensor))

    def in_order(self, group: _Group) -> tuple[str, ...]:
        return tuple(sensor for sensor in self._order if sensor in group)

    def shapes(self, graphs: Sequence[GraphCurve]) -> list[tuple[_Shape, _Group]]:
        found: dict[_Shape, _Group] = {}
        for graph in graphs:
            shape = _shape(graph)
            found[shape] = found.get(shape, frozenset()) | self.behind(graph.sensor)
        return [*found.items()]

    def hottest_of(self, group: _Group) -> HottestSensor | None:
        """The one that the plan already has."""
        same = (s for s in self._hottest.values() if frozenset(s.sources) == group)
        return next(same, None)

    def called(self, group: _Group) -> str:
        """Without that it is the hottest of them."""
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
    wanted: Collection[tuple[_Shape, _Group]], now: Sequence[_Group]
) -> list[_Group]:
    """The groups that get a sensor, so that there are as few cards as possible. Of
    equal answers the one closest to what the plan has now."""
    groups = [*dict.fromkeys(group for _, group in wanted if len(group) > 1)]
    shared = (a & b for a, b in combinations(groups, 2))
    possible = {*groups, *now, *(group for group in shared if len(group) > 1)}
    # Sorted, as the answer must not differ from one run to the next.
    candidates = sorted(possible, key=lambda group: (-len(group), sorted(group)))

    def cards(chosen: Collection[_Group]) -> int:
        return len(chosen) + sum(len(_cover(group, chosen)) for _, group in wanted)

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
                    curve = self._graph(piece, [fans[f].name for f in users[piece]])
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

    def _graph(self, piece: tuple[_Shape, _Group], fans: Sequence[str]) -> GraphCurve:
        """Its sensor is only right for a single part."""
        shape, group = piece
        same = [
            curve
            for curve in self._plan.curves
            if isinstance(curve, GraphCurve)
            and _shape(curve) == shape
            and self._parts.behind(curve.sensor) <= group
        ]
        late = all(curve.late for curve in same)
        called = self._parts.called(group) + (" (hottest)" if len(group) > 1 else "")
        words = f" if {called} stays too hot" if late else f" from {called}"
        for curve in same:
            whose = next((fan for fan in fans if curve.name.startswith(fan)), None)
            if whose and self._parts.behind(curve.sensor) == group:
                words = curve.name.removeprefix(whose)  # as the plan calls it
                break
        return GraphCurve(
            self._new(f"{_shortly(fans)}{words}"),
            min(group),
            shape.points,
            shape.response_up_s,
            shape.response_down_s,
            shape.slower_after_c,
            late,
        )

    def _new(self, name: str) -> str:
        name = unique_name(name, self._taken)
        self._taken.add(name.lower())
        return name


def _shortly(names: Iterable[str]) -> str:
    """Two of them and how many more, if there are more than three."""
    first, *rest = dict.fromkeys(names)
    if len(rest) > 2:
        return f"{first}, {rest[0]} and {len(rest) - 1} others"
    return listed([first, *rest])
