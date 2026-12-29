"""Whether a load warmed the part it runs on.

If not, its temperature is wrong or old, wherever it comes from, and protects nothing.
"""

from collections.abc import Iterable

from .cooling_model import HeatSource
from .settling import Recording

AFTER = 120
"""Readings since the load started. A chip warms in seconds, also on a slow cooler."""
_BEFORE = 30
_LATEST = 10
_LEAST_C, _MOST_C = 2.0, 5.0
_WARMER_PER_WATT = 0.03
"""Far less than any cooler allows."""
_REAL_LOAD_W = 20.0
_BUSY_W = 50.0
_BUSY_C = 60.0
_MOVES_C = 0.1


def warmed(recording: Recording, source: HeatSource, sensors: Iterable[str]) -> bool:
    """One of these is enough: of two graphics cards, one may have nothing to do.

    The recording's step starts with the load, and some readings came before.
    """
    watts = recording.power_around_start(source, _BEFORE, _LATEST)
    for sensor in sensors:
        before, latest = recording.around_start(sensor, _BEFORE, _LATEST)
        old, new = sum(before) / len(before), sum(latest) / len(latest)
        if _was_busy(old, *watts):
            # It was warm already, so the load may add nothing. But no part in use
            # keeps its temperature to a tenth of a degree.
            if abs(new - old) >= _MOVES_C:
                return True
        elif new - old >= _needed(*watts):
            return True
    return False


def stayed_idle(recording: Recording, source: HeatSource) -> bool:
    """Whether the load hardly made the part draw more power. False if nobody knows."""
    before_w, now_w = recording.power_around_start(source, _BEFORE, _LATEST)
    if before_w is None or now_w is None or before_w >= _BUSY_W:
        return False
    return now_w - before_w < _REAL_LOAD_W


def _was_busy(celsius: float, before_w: float | None, now_w: float | None) -> bool:
    if before_w is None or now_w is None:
        return celsius >= _BUSY_C
    return before_w >= _BUSY_W and now_w - before_w < _REAL_LOAD_W


def _needed(before_w: float | None, now_w: float | None) -> float:
    if before_w is None or now_w is None:
        return _LEAST_C
    return min(max(_WARMER_PER_WATT * (now_w - before_w), _LEAST_C), _MOST_C)
