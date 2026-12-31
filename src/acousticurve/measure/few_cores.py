"""The CPU load on a few cores, compared with the one on all of them."""

import math
from collections.abc import Collection, Iterable, Mapping

import numpy as np

from ..dsp.arrays import Floats
from .cooling_model import CoolingStep, FewCores, Load
from .cooling_together import is_shared

HOTTER_C = 2.0
"""A smaller difference is not worth a second load."""
REST_S = 20.0
"""Without a CPU load before each try. A few cores draw less power than all of them, so
their cooler gets less warm, and this brings it closer to that."""
TRY_S = 70.0
"""How long they work. The spot of a core is hot within seconds, and where the cooler
ends up can be worked out from how slow it is."""
ROOM_C = 2.0
"""So far below its limit the CPU has to stay with all fans at 100%. With less, the
fans would run at nearly 100% under every load, for a few degrees."""
SETTLES_S = 60.0
"""For the load on all cores afterwards, before a fan slows down. Many CPUs draw more
power for up to a minute after they had less to do."""
COOLS_S = 180.0
"""The longest wait for a CPU that still gets cooler."""
WARMS_S = 170.0
"""If they begin with a cool PC: first so long, or their cooler is still far from where
it ends up. A CPU that draws more power for a minute has also stopped with that."""
BOOSTS_S = 60.0
"""Before a try counts, if the CPU draws more power at first."""
JUMPS_IN_S = 10.0
"""For that spot. Until then, one reading far enough above a limit is enough to stop."""
_CHIP_S = 12
"""Readings, one a second, until only the cooler still changes."""
_BOOST_C = 2.0
"""A CPU that gets cooler by this much, soon after its load has started, drew more power
at first."""
_BOOST_ENDS = 150
_DROPS = 30
"""Readings within which it does. A cooler that gets warm meanwhile hides less then."""
_USUAL_SLOWNESS_S = 120.0
_LEAST_S, _MOST_S = 40.0, 400.0
_AVERAGED = 10
_ENDS = 60
_ENOUGH_C = 3.0
"""A smaller rise says little about how slow a cooler is."""
_LIKELY_C = 3.0
"""How far a cooler usually is from its end when they begin to work."""
_LEAST_NOISE_C = 0.15
"""Many readings come in steps of a quarter of a degree or more."""


def in_which(loads: Iterable[tuple[Load, ...]]) -> tuple[Load, ...] | None:
    """The set of loads that heats the CPU most, by the others that run with it."""
    with_cpu = [some for some in loads if "cpu" in some]
    return max(with_cpu, key=len, default=None)


def has_more_room(few: FewCores, limits: Mapping[str, float]) -> bool:
    """It was stopped below the limit of now, so nobody knows whether it gets hotter
    than that. The limit was lower then, or the test is an older one, which stopped
    before a limit."""
    if not few.too_hot or few.too_hot not in limits:
        return False
    return few.reached_c < limits[few.too_hot]


def after_boost(rise: Floats) -> Floats | None:
    """What is left of a rise once the CPU has stopped drawing more power than it can
    for long. None if it never did. rise: one reading a second, from the start."""
    if len(rise) < _CHIP_S + 2 * _BOOST_ENDS:
        return None
    calm = np.convolve(rise[_CHIP_S:], np.ones(_AVERAGED) / _AVERAGED, "valid")
    soon = np.lib.stride_tricks.sliding_window_view(calm, _DROPS)[:_BOOST_ENDS]
    drops = soon[:, 0] - soon.min(axis=1)
    top = int(np.argmax(drops))
    if drops[top] < _BOOST_C:
        return None
    return rise[_CHIP_S + top + int(np.argmin(soon[top])) :]


def slowness_s(rise: Floats) -> float:
    """How long the cooler takes for 63% of a change. rise: one reading a second, from
    the start of the load until it settled."""
    cooler = rise[_CHIP_S:]
    if len(cooler) < _ENDS + _AVERAGED:
        return _USUAL_SLOWNESS_S
    ends_at = float(cooler[-_ENDS:].mean())
    left = ends_at - float(cooler[:_AVERAGED].mean())
    if left < _ENOUGH_C:
        return _USUAL_SLOWNESS_S
    # The area above the curve, which noise hardly changes.
    found = float((ends_at - cooler).sum()) / left
    return min(max(found, _LEAST_S), _MOST_S)


def ends_at(seen: Floats, slowness: float) -> float:
    """Where a part ends up. seen: one reading a second since a few cores work.

    A reading that jumps about says little about where it is going, so its slope counts
    less then."""
    cooler = seen[_CHIP_S:]
    falls = np.exp(-np.arange(len(cooler), dtype=float) / slowness)
    around = falls - falls.mean()
    noise = max(float(np.diff(cooler).std()) / math.sqrt(2), _LEAST_NOISE_C)
    away = float(around @ cooler) / float(around @ around + (noise / _LIKELY_C) ** 2)
    return float(cooler.mean() - away * falls.mean())


def whole_load(steps: Iterable[CoolingStep], few: CoolingStep) -> CoolingStep | None:
    """The step with the CPU load on all cores that this one is compared with: at the
    same speeds and in the same part of the test, the one right before it."""
    alike = [
        step
        for step in steps
        if step.fan is None
        and step.power_change != "disturbed"
        and (step.part, step.loads, step.asked) == (few.part, few.loads, few.asked)
    ]
    if not alike:
        return None
    return alike[-1] if is_shared(few) else alike[0]


def hotter_c(whole: CoolingStep, few: CoolingStep, sensors: Collection[str]) -> float:
    """By how much a few cores made one of these hotter, where that is most."""
    return max(
        (
            few.temperatures[sensor] - whole.temperatures[sensor]
            for sensor in sensors
            if sensor in few.temperatures and sensor in whole.temperatures
        ),
        default=0.0,
    )
