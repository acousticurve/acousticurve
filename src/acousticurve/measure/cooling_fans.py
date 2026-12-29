"""What the fans do while the cooling test asks them for a speed."""

import math
from collections import deque
from collections.abc import Collection, Mapping, Sequence

from ..fancontrol.model import Readings
from .settling import INTERVAL_S, WINDOW

_OFF_BY = 3.0
"""Percent. A fan this far from its setting is held there by something else, or is still
on its way."""
_KEEPS_FOR = 10
"""Readings after which a speed that no longer moves is what the fan keeps."""
_MOVES = 1.0
"""Percent."""
_ON_ITS_WAY = round(60 / INTERVAL_S)
"""Readings. Some boards change what a fan gets by only 2% a second."""


class SpeedRecord:
    """The speeds of all fans during a step, one reading a second."""

    def __init__(self) -> None:
        self._seen: deque[Readings] = deque(maxlen=WINDOW)

    def add(self, readings: Readings) -> None:
        self._seen.append(readings)

    def restart(self) -> None:
        """What came before does not belong to the step."""
        self._seen.clear()

    def arrived(self, asked: Mapping[str, float]) -> bool:
        """Whether each fan shows the speed it was asked for, or keeps another one, as
        when the overheat protection holds it."""
        if not self._seen or len(self._seen) >= _ON_ITS_WAY:
            return bool(self._seen)
        now = self._seen[-1].percent
        off = [
            fan
            for fan, percent in asked.items()
            if (shown := number(now.get(fan))) is not None
            and abs(shown - percent) > _OFF_BY
        ]
        return not off or (len(self._seen) >= _KEEPS_FOR and all(map(self._keeps, off)))

    def _keeps(self, fan: str) -> bool:
        latest = _known([r.percent for r in self._seen][-_KEEPS_FOR:], fan)
        return max(latest) - min(latest) < _MOVES

    def percents(
        self, asked: Mapping[str, float], spun: Collection[str]
    ) -> dict[str, float]:
        """What each fan really ran at: 0 for one that had stopped.

        spun: those that have shown an RPM. The others may only have no reading.
        """
        found: dict[str, float] = {}
        for fan, percent in asked.items():
            shown = _known([r.percent for r in self._seen], fan)
            held = sum(shown) / len(shown) if shown else percent
            found[fan] = held if abs(held - percent) > _OFF_BY else percent
            if fan in spun and self._stood(fan):
                found[fan] = 0.0
        return found

    def _stood(self, fan: str) -> bool:
        """For most of the time that the temperatures are averaged over."""
        rpm = _known([r.rpm for r in self._seen], fan)
        return bool(rpm) and rpm.count(0.0) > len(rpm) / 2

    def rpm(self) -> dict[str, float]:
        return _averages([{**r.other_rpm, **r.rpm} for r in self._seen])

    def others(self, tested: Collection[str]) -> dict[str, float]:
        shown = _averages([r.percent for r in self._seen])
        return {fan: percent for fan, percent in shown.items() if fan not in tested}


def number(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) else None


def _known(seen: Sequence[Mapping[str, float | None]], fan: str) -> list[float]:
    return [v for one in seen if (v := number(one.get(fan))) is not None]


def _averages(seen: Sequence[Mapping[str, float | None]]) -> dict[str, float]:
    names = dict.fromkeys(name for one in seen for name in one)
    values = {name: _known(seen, name) for name in names}
    return {name: sum(known) / len(known) for name, known in values.items() if known}
