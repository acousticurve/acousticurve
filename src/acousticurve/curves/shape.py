"""The points of one curve."""

import math
from collections.abc import Sequence
from itertools import pairwise

from .plan import Point
from .speeds import FULL, Gap

COLDEST_C = 20.0
"""Where FanControl's graphs begin."""
_STEP_C = 0.1
"""The least distance between two points."""


def curve_points(
    quiet: float,
    needed: float,
    start_c: float,
    needed_c: float,
    limit_c: float,
    gaps: Sequence[Gap],
) -> tuple[Point, ...]:
    """Quiet up to start_c, the needed speed at needed_c, full speed at the limit.

    None of the three speeds may be inside a gap.
    """
    corners = [
        (COLDEST_C, quiet),
        (max(start_c, COLDEST_C + _STEP_C), quiet),
        (needed_c, needed),
        (limit_c, FULL),
    ]
    points = [corners[0]]
    for (x1, y1), (x2, y2) in pairwise(corners):
        for gap in gaps:
            if y1 <= gap.low and gap.high <= y2:
                per_percent = (x2 - x1) / (y2 - y1)
                jump = _down(x1 + (gap.low - y1) * per_percent)
                points += [
                    (jump, gap.low),
                    (jump + _STEP_C, gap.high),
                    # Until the straight line gets there, so never slower than it.
                    (_down(x1 + (gap.high - y1) * per_percent), gap.high),
                ]
        points.append((x2, y2))
    return _in_order(points)


def _down(degrees: float) -> float:
    return math.floor(degrees / _STEP_C + 1e-6) * _STEP_C


def _in_order(points: Sequence[Point]) -> tuple[Point, ...]:
    """Each to the right of the one before it, as a graph needs."""
    kept: list[Point] = []
    for degrees, percent in points:
        x = round(degrees, 1)
        if kept and x <= kept[-1][0]:
            if percent <= kept[-1][1]:
                continue
            x = round(kept[-1][0] + _STEP_C, 1)
        kept.append((x, percent))
    return tuple(kept)
