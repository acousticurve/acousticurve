"""What a plan asks for, without the waiting of its curves."""

from collections.abc import Mapping

import numpy as np

from acousticurve.curves.plan import (
    AveragedSensor,
    CurvePlan,
    GraphCurve,
    HottestSensor,
)

_ROUNDED = 0.001
"""Percent."""
SOONER_C = 0.501


def percents(plan: CurvePlan, readings: Mapping[str, float]) -> dict[str, float]:
    """Of each fan, once the temperatures have stayed the same for a while."""
    warm = dict(readings)
    for made in plan.sensors:
        match made:
            case AveragedSensor():
                warm[made.identifier] = warm[made.source]
            case HottestSensor():
                warm[made.identifier] = max(warm[one] for one in made.sources)
    curves = {curve.name: curve for curve in plan.curves}

    def asks(name: str) -> float:
        curve = curves[name]
        if isinstance(curve, GraphCurve):
            warm_at, percent = zip(*curve.points, strict=True)
            return float(np.interp(warm[curve.sensor], [*warm_at], [*percent]))
        return max(map(asks, curve.curves))

    return {fan.identifier: asks(fan.curve) for fan in plan.fans}


def never_slower(before: CurvePlan, after: CurvePlan) -> None:
    """With each part alone at any temperature, and with all alike. Full speed never
    comes later, and no more than half a degree sooner."""
    graphs = [
        c for plan in (before, after) for c in plan.curves if isinstance(c, GraphCurve)
    ]
    made = {s.identifier for s in (*before.sensors, *after.sensors)}
    sources = {
        source
        for s in (*before.sensors, *after.sensors)
        for source in ((s.source,) if isinstance(s, AveragedSensor) else s.sources)
    }
    parts = sorted(({c.sensor for c in graphs} | sources) - made)
    corners = {x for c in graphs for x, _ in c.points}
    near = {x + by for x in corners for by in (-0.3, -0.0005, 0.0, 0.0005, 0.3)}
    for degrees in sorted(near | {*range(15, 111, 2)}):
        for warm in (*([part] for part in parts), parts):
            readings = {**dict.fromkeys(parts, 15.0), **dict.fromkeys(warm, degrees)}
            old, new = percents(before, readings), percents(after, readings)
            soon = {one: celsius + SOONER_C for one, celsius in readings.items()}
            later = percents(before, soon)
            assert old.keys() == new.keys()
            for fan, percent in old.items():
                where = (fan, warm, degrees, percent, new[fan])
                assert new[fan] >= percent - _ROUNDED, where
                assert new[fan] >= 100 or percent < 100, where
                assert later[fan] >= 100 or new[fan] < 100, where
