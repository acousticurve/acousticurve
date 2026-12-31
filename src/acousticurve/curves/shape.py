"""The points of one curve."""

import math
from collections.abc import Sequence
from itertools import pairwise

from ..limits import ALL_FANS_C, ALL_FANS_FROM_C, FULL_SPEED_C
from .plan import Point
from .speeds import FULL, Gap

COLDEST_C = 20.0
"""Where FanControl's graphs begin."""
_WARMEST_C = 100.0
"""Where they end."""
JUMP_C = 0.001
"""Two points this far apart make a jump. A temperature may settle between them, and the
fan then hums for as long as it stays: in simulations that happened in 8 of 49 runs with
0.1 degrees, and in none with this. FanControl itself saves points with more digits."""
_GRID_C = 0.1
_STEEP_POINTS = 5


def curve_points(
    quiet: float,
    needed: float,
    start_c: float,
    limit_c: float,
    gaps: Sequence[Gap],
) -> tuple[Point, ...]:
    """Quiet up to start_c, the needed speed at the limit, and full speed a little above
    it.

    None of the three speeds may be inside a gap.
    """
    corners = [
        (COLDEST_C, quiet),
        (max(start_c, COLDEST_C + _GRID_C), quiet),
        (limit_c, needed),
        *_steep(needed, limit_c),
        (limit_c + FULL_SPEED_C, FULL),
    ]
    return _without_gaps(corners, gaps)


def last_resort(quiet: float, limit_c: float, gaps: Sequence[Gap]) -> tuple[Point, ...]:
    """For a fan that is not known to cool a part. Quiet until the fans that do cannot
    hold it."""
    full_c = min(limit_c + ALL_FANS_C, _WARMEST_C)
    start_c = full_c - (ALL_FANS_C - ALL_FANS_FROM_C)
    corners = [(COLDEST_C, quiet), (start_c, quiet), (full_c, FULL)]
    return _without_gaps(corners, gaps)


def _without_gaps(corners: list[Point], gaps: Sequence[Gap]) -> tuple[Point, ...]:
    quiet = corners[0][1]
    for gap in gaps:
        if quiet <= gap.low and gap.high <= FULL:
            leaves = _down(_last_at(corners, gap.low))
            # The jump goes to the faster speed, which stays until the line gets there.
            reaches = _down(_first_at(corners, gap.high))
            corners = [
                (x, y)
                for x, y in corners
                if (y <= gap.low and x <= leaves) or (y >= gap.high and x >= reaches)
            ]
            corners += [
                (leaves, gap.low),
                (leaves + JUMP_C, gap.high),
                (reaches, gap.high),
            ]
            corners.sort(key=lambda point: (point[1], point[0]))
    return _in_order(corners)


def _steep(needed: float, limit_c: float) -> list[Point]:
    """Slowly at first, then ever faster.

    A fan cools about as 1/speed, so it gains most while it is slow. On a straight line
    the first degree would cool more than the part had warmed up, and the fan would hunt
    at a constant load. On this one each degree cools about as much as the next.
    """
    shares = [step / _STEEP_POINTS for step in range(1, _STEEP_POINTS)]
    return [
        (
            limit_c + FULL_SPEED_C * share,
            round(towards_full(needed, share), 1),
        )
        for share in shares
    ]


def towards_full(percent: float, share: float) -> float:
    """The speed that brings this share of all the cooling up to full speed."""
    return 1 / ((1 - share) / max(percent, 1.0) + share / FULL)


def _last_at(points: Sequence[Point], percent: float) -> float:
    """Where the line leaves this speed for a faster one."""
    for (x1, y1), (x2, y2) in pairwise(points):
        if y1 <= percent < y2:
            return x1 + (percent - y1) * (x2 - x1) / (y2 - y1)
    return points[-1][0]


def _first_at(points: Sequence[Point], percent: float) -> float:
    """Where the line reaches this speed."""
    for (x1, y1), (x2, y2) in pairwise(points):
        if y1 < percent <= y2:
            return x1 + (percent - y1) * (x2 - x1) / (y2 - y1)
    return points[0][0]


def _down(degrees: float) -> float:
    return math.floor(degrees / _GRID_C + 1e-6) * _GRID_C


def _in_order(points: Sequence[Point]) -> tuple[Point, ...]:
    """Each to the right of the one before it, as a graph needs."""
    kept: list[Point] = []
    for degrees, percent in points:
        x = round(degrees, 3)
        if kept and x <= kept[-1][0]:
            if percent <= kept[-1][1]:
                continue
            x = round(kept[-1][0] + JUMP_C, 3)
        kept.append((x, percent))
    return tuple(kept)
