"""Was the microphone moved while the fans kept their speed?

Steady fans sound the same from one second to the next. What people do beside the
microphone, such as talking, only adds sound and leaves gaps, so the quieter moments are
compared. A change that comes within seconds and stays is a microphone that now hears
the fans from somewhere else, or something that sounds just like that.
tests/placement_rates.py measures how often this is wrong.
"""

from collections import deque

import numpy as np

from ..dsp.airflow import MOMENTS_PER_S, Moments, gusts_db, join_moments
from ..dsp.arrays import Floats

_MOVED_DB = 4.0
"""In most octaves. Steady fans change by less than 0.5 dB from one second to another,
and half or twice the distance changes them by up to 6."""
_AIR_DB = 10.0
"""At the lowest pitches: into moving air, or out of it. As much as Thresholds needs to
call a rumble air."""
_GUSTY = 3.0
"""Times as much while air blows before and after, as it changes all the time."""
_GUSTS_DB = 7.0
"""Steady noise strays by less."""
_AT_ONCE = 0.75
"""So much of it comes within two seconds. Noise suppression and a PC that gets warmer
take longer."""
_RESTLESS_DB = 2.0
"""While people still move it, the sound changes by more than this in two seconds."""
_QUIET = 10, 30
"""Of the moments, in percent. Somebody who talks leaves so many gaps, but sometimes
fewer. Then only what changes in the quietest ones as well is another place."""
_SECOND = MOMENTS_PER_S
_LOOK = 2 * _SECOND
_AGREED = _SECOND
"""A change has to last for a second."""
SURE_S = 3
"""To listen for so long after the recording, if it may have been moved."""
STILL_AT_ONCE_S = 3
"""A second compared with the one two seconds before it."""
_CALM = 4
"""Moments in a row, as the sound can be the same by chance halfway."""


def may_be_moved(recording: Moments, before: Moments | None = None) -> bool:
    """Or somebody talks at the end of it. before: what was heard just before it, if the
    microphone was still then."""
    last = recording[-_LOOK:]
    changed = _is_other(recording[:_LOOK], last)
    whole = recording
    if before is not None:
        changed |= _is_other(before, last)
        whole = join_moments([before, recording])
    size = STILL_AT_ONCE_S * _SECOND
    return changed and any(
        _jumps(whole[i : i + size], _AT_ONCE * _MOVED_DB, _AT_ONCE * _AIR_DB)
        for i in range(len(whole) - size + 1)
    )


def is_moved(recording: Moments, before: Moments | None, afterwards: Moments) -> bool:
    """afterwards: SURE_S of sound, where may_be_moved said yes."""
    return _is_other(recording[:_LOOK], afterwards) or (
        before is not None and _is_other(before, afterwards)
    )


def _is_other(before: Moments, now: Moments) -> bool:
    gusty = min(gusts_db(before), gusts_db(now)) >= _GUSTS_DB
    times = _GUSTY if gusty else 1.0
    return _differ(before, now, times * _MOVED_DB, times * _AIR_DB)


def _jumps(seen: Moments, by_db: float, air_db: float) -> bool:
    """From its first second to its last."""
    return _differ(seen[:_SECOND], seen[-_SECOND:], by_db, air_db)


def _differ(before: Moments, now: Moments, by_db: float, air_db: float) -> bool:
    return (
        abs(_rise_db(before.octaves_db, now.octaves_db)) >= by_db
        or abs(_rise_db(before.lowest_db, now.lowest_db)) >= air_db
    )


def _rise_db(before: Floats, now: Floats) -> float:
    """Typical for all columns."""
    rise = np.percentile(now, _QUIET, axis=0) - np.percentile(before, _QUIET, axis=0)
    quietest, quieter = (float(db) for db in np.median(rise, axis=1))
    if quietest * quieter <= 0:
        return 0.0
    return quietest if abs(quietest) < abs(quieter) else quieter


class Stillness:
    """For how long the microphone has been still, and whether it was moved since a
    recording."""

    def __init__(self) -> None:
        self._recent: deque[Moments] = deque(maxlen=STILL_AT_ONCE_S * _SECOND)
        self._calm = 0
        self._recorded: Moments | None = None
        self._jumped = False
        self._other = 0
        self.moved = False
        """Since keep()."""

    @property
    def still_s(self) -> float:
        """0 for less than STILL_AT_ONCE_S."""
        if self._calm < _CALM:
            return 0.0
        return STILL_AT_ONCE_S + (self._calm - 1) / _SECOND

    @property
    def latest(self) -> Moments | None:
        """What was heard last, if the microphone was still."""
        return join_moments([*self._recent][-_LOOK:]) if self.still_s else None

    def keep(self, recorded: Moments) -> None:
        """Compare with this from now on."""
        self._recorded = recorded
        self.forget()
        self._recent.extend(recorded[i : i + 1] for i in range(-_LOOK, -1))

    def forget(self) -> None:
        """Begin again, but compare with the same recording."""
        self._jumped, self._other = False, 0
        self.moved = False
        self._calm = 0
        self._recent.clear()

    def add(self, moment: Moments) -> None:
        self._recent.append(moment)
        if len(self._recent) < STILL_AT_ONCE_S * _SECOND:
            return
        seen = join_moments([*self._recent])
        restless = _jumps(seen, _RESTLESS_DB, _AIR_DB)
        self._calm = 0 if restless else self._calm + 1
        if self._recorded is None:
            return
        self._jumped |= _jumps(seen, _AT_ONCE * _MOVED_DB, _AT_ONCE * _AIR_DB)
        other = self._jumped and _is_other(self._recorded, seen)
        self._other = self._other + 1 if other else 0
        self.moved |= self._other >= _AGREED
