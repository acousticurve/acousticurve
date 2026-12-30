"""Slowing all fans of the cooling test together, and then one at a time from there.

While the others run at 100%, they make up for one that runs slower.
"""

from collections.abc import Iterable, Mapping

from .cooling_model import CoolingStep, CoolingTestPlan
from .cooling_resume import FULL, slower_percents

_KEEPS_FROM = 80.0
"""Percent of the others, from which one fan runs at the speed of the plan. Slower
others need a slower one, to make a difference that can be measured."""
_SLOWEST = 25.0
ALONE = 0.3
"""Of what all fans do together: the share that a single one is expected to do. One that
does more may get a part too warm, and is then tried halfway."""
_ENOUGH = 0.5
"""How much more a slower fan has to do than at the others' speed."""
_ROUNDED_BY = 1e-6
MARGIN_C = 2.0
"""Below a limit, where a step ends at once."""

_LEAST_ROOM_C = 4.0
"""Closer to a limit with all fans at 100%, slowing them all gained little on simulated
PCs, and some more tests ended for heat."""


def is_shared(step: CoolingStep) -> bool:
    return step.fan is None and step.asked < FULL


def own_speed(percent: float, shared: float) -> float:
    """Of one fan for this speed of the plan, while the others run at the shared one."""
    slower = round(percent * min(shared / _KEEPS_FROM, 1.0))
    return float(max(slower, min(percent, _SLOWEST)))


def speeds_of_one(plan: CoolingTestPlan) -> list[tuple[float, float]]:
    """For each slower speed of the plan, the slowest and the fastest that it can mean,
    by how slow the others can run."""
    slowest = min(plan.shared) if plan.slows_together else FULL
    return [(own_speed(p, slowest), p) for p in slower_percents(plan)]


def tells_enough(percent: float, others: float) -> bool:
    """Whether a fan at this speed shows what it does, compared with the others' speed.
    One that cannot run much slower than them shows more at 100%."""
    return percent <= still_known(others) + _ROUNDED_BY


def still_known(others: float) -> float:
    """The slowest speed of a fan about which its step at 100% tells enough, compared
    with the others' speed. From there on, its own speed does."""
    return FULL / (1 + (1 + _ENOUGH) * _heat(others))


def expected_at(
    percent: float, full: CoolingStep, now: Mapping[str, float], shared: float
) -> dict[str, float]:
    """The temperatures with all fans at this speed, from those at the shared one."""
    grows = _heat(percent) / _heat(shared)
    return {
        sensor: before + max(now[sensor] - before, 0.0) * grows
        for sensor, before in full.temperatures.items()
        if sensor in now
    }


def may_slow_all(full: CoolingStep, limits: Mapping[str, float]) -> bool:
    """Whether every part is far enough below its limit with all fans at 100%."""
    return all(
        celsius <= limits[sensor] - _LEAST_ROOM_C
        for sensor, celsius in full.temperatures.items()
        if sensor in limits
    )


def leaves_room(
    full: CoolingStep,
    now: Mapping[str, float],
    limits: Mapping[str, float],
    shared: float,
    slowest: float,
) -> bool:
    """Whether one fan can get as slow as slowest while all others stay at the shared
    speed, which led to the temperatures of now."""
    more = ALONE * (_heat(slowest) - _heat(shared)) / _heat(shared)
    return all(
        now[sensor] + more * max(now[sensor] - before, 0.0) <= limits[sensor] - MARGIN_C
        for sensor, before in full.temperatures.items()
        if sensor in limits and sensor in now
    )


def compared_with(
    steps: Iterable[CoolingStep], step: CoolingStep
) -> CoolingStep | None:
    """The step that shows what this one's fan did: all fans at the speed that the
    others had, under the same loads and in the same part of the test."""

    def apart(one: CoolingStep) -> float:
        others = [
            abs(percent - step.percents.get(fan, percent))
            for fan, percent in one.percents.items()
            if fan != step.fan
        ]
        return max(others, default=0.0)

    known = [
        one
        for one in steps
        if one.fan is None
        and (one.part, one.loads) == (step.part, step.loads)
        and one.power_change != "disturbed"
    ]
    return min(known, key=apart, default=None)


def _heat(percent: float) -> float:
    """A fan cools about as 1/speed. 0 at full speed."""
    return FULL / percent - 1
