"""Readings once a second, and whether they have stopped changing."""

import math
from collections.abc import Collection, Iterable, Mapping

import numpy as np

from ..dsp.arrays import Floats
from .cooling_model import HeatSource, TemperatureLog

INTERVAL_S = 1.0
WINDOW = 120
"""Readings that must be steady, and that are averaged."""
_OFTEN_S = 10.0
"""Sensors read less often repeat their last value for a while."""
_STEADY_PER_MINUTE = 0.1
_STEADY_POWER = 0.25
_LEAST_SLOWING, _MOST_SLOWING = 0.5, 0.9
"""How much of one third's rise the next third has, at the end of a long step. Below the
first, a part would have settled; above the second, nobody can tell where it ends."""
_JUMPED = 1.5
"""A last third with more of a rise than that is no cooler getting warm, but something
that just happened, such as a graphics card whose own fans stopped for a moment."""
_FALLS_C = 0.1
"""From one window to the next. A slow cooler that cools less than that is nearly as
cool as it gets."""
_CHIP_S = 20
"""Seconds until a chip has followed its load or the fans. What still changes then is
its cooler, or a part without one."""
_SLOWNESSES_S = np.geomspace(30, 1200, 24)
"""What is tried to find out how slow a part is."""
_USUAL_SLOWNESS_S = 120.0
_UNSURE = 1.75
"""How many times as slow or as quick a part may be as is known. With less air it gets
slower: on one PC the memory took 75 to 210 s, and the drives 170 to 370 s."""
_UNKNOWN = 2.5
"""The same while nothing is known yet."""
_UNKNOWN_AT_FIRST = 10.0
"""And while it can still be a big water loop."""
_LATEST = 240
"""Readings that tell where a part ends up. With more, it would matter for longer if the
slowness is wrong."""
_CHANGED_C = 2.0
_MISSED = 0.1
"""How much of a change may differ from the curve that shows how slow a part is."""
_SOONEST = 60
"""Readings before anybody can tell where a temperature ends up."""
_PARTS = 4
"""The window's power is compared in parts, so that short spikes do not count."""


class Recording:
    """Values by sensor, one of each a second."""

    def __init__(
        self,
        sensors: Iterable[str],
        read_every_s: Mapping[str, float] | None = None,
    ) -> None:
        """read_every_s: where it is not every second."""
        self._values: dict[str, list[float]] = {sensor: [] for sensor in sensors}
        self._power: dict[HeatSource, list[float]] = {"cpu": [], "gpu": []}
        self._length = 0
        self._step_start = 0
        self._seldom = {
            sensor: every
            for sensor, every in (read_every_s or {}).items()
            if sensor in self._values and every > _OFTEN_S
        }

    def add(
        self, values: Mapping[str, float], power: Mapping[HeatSource, float | None]
    ) -> None:
        for sensor, seen in self._values.items():
            seen.append(values[sensor])
        for source, watts in self._power.items():
            known = power.get(source)
            watts.append(np.nan if known is None else known)
        self._length += 1

    def start_step(self) -> None:
        """What came before no longer counts for settling and averages."""
        self._step_start = self._length

    @property
    def step_length(self) -> int:
        return self._length - self._step_start

    def settled(self) -> bool:
        if self.step_length < WINDOW:
            return False
        seconds = np.arange(WINDOW) * INTERVAL_S
        seconds -= seconds.mean()
        often = [sensor not in self._seldom for sensor in self._values]
        per_minute = 60 * (seconds @ self._latest()[often].T) / (seconds @ seconds)
        return bool(np.all(np.abs(per_minute) < _STEADY_PER_MINUTE)) and all(
            self._seldom_settled(sensor, every)
            for sensor, every in self._seldom.items()
        )

    def _seldom_settled(self, sensor: str, every_s: float) -> bool:
        """By two different readings, both of this step."""
        apart = 2 * round(every_s / INTERVAL_S)
        if self.step_length <= apart:
            return False
        seen = self._values[sensor]
        moved = abs(seen[-1] - seen[-1 - apart])
        return moved < _STEADY_PER_MINUTE * apart * INTERVAL_S / 60

    def around_start(
        self, sensor: str, before: int, latest: int
    ) -> tuple[list[float], list[float]]:
        """This many values from just before the step, and its latest ones."""
        seen, start = self._values[sensor], self._step_start
        return seen[max(start - before, 0) : start], seen[start:][-latest:]

    def power_around_start(
        self, source: HeatSource, before: int, latest: int
    ) -> tuple[float | None, float | None]:
        """Averages; None where it was not known."""
        seen, start = self._power[source], self._step_start
        parts = seen[max(start - before, 0) : start], seen[start:][-latest:]
        known = [[w for w in part if not math.isnan(w)] for part in parts]
        old, new = (sum(part) / len(part) if part else None for part in known)
        return old, new

    def averages(self) -> dict[str, float]:
        means = self._latest().mean(axis=1)
        return {
            sensor: float(mean)
            for sensor, mean in zip(self._values, means, strict=True)
        }

    def falls(self, sensor: str) -> bool:
        """Whether it still gets cooler. Also true until there is enough to tell."""
        seen = self._values[sensor][-2 * WINDOW :]
        if len(seen) < 2 * WINDOW:
            return True
        return sum(seen[:WINDOW]) - sum(seen[WINDOW:]) >= _FALLS_C * WINDOW

    def ends(
        self, slowness: Mapping[str, float], *, first: bool = False
    ) -> dict[str, tuple[float, float]]:
        """Where each temperature ends up, and how far off that can be.

        A part nears its final temperature by the same share in every second. So once
        its slowness is known, a few minutes tell where that is. A reading that jumps
        about does not follow such a curve, and then its latest average counts more.

        slowness: the seconds that parts take for 63% of a change, where that is known.
        first: the load has just started, and a slight rise can be the start of a long
        one.
        """
        if self.step_length < _SOONEST:
            return {s: (seen[-1], math.inf) for s, seen in self._values.items() if seen}
        seen, seconds = self._after_chips(_LATEST)
        lately = seen[-_SOONEST:].mean(axis=0)
        spread = np.maximum(seen.var(axis=0), 1e-9)
        slowest = {s for s, slow in slowness.items() if slow == math.inf}
        usual = np.array(
            [
                _USUAL_SLOWNESS_S
                if s in slowest
                else slowness.get(s, _USUAL_SLOWNESS_S)
                for s in self._values
            ]
        )
        found: list[Floats] = []
        unknown = _UNKNOWN_AT_FIRST if first else _UNKNOWN
        unsure = np.array([_UNSURE if s in slowness else unknown for s in self._values])
        for times in (1.0, 1 / unsure, unsure):
            end, _, missed = _nearing(seen, seconds, usual * times)
            found.append(lately + (1 - np.minimum(missed / spread, 1)) * (end - lately))
        middle, *others = found
        off = np.max([np.abs(other - middle) for other in others], axis=0)
        return {
            sensor: (
                end,
                math.inf if sensor in slowest or self._read_once(sensor) else within,
            )
            for sensor, end, within in zip(
                self._values, middle.tolist(), off.tolist(), strict=True
            )
        }

    def slowness(self) -> dict[str, float]:
        """The seconds that parts take for 63% of a change, where this step shows it.
        Infinite for one that is too slow to tell, such as a big water loop."""
        if self.step_length < WINDOW:
            return {}
        seen, seconds = self._after_chips()
        tries = [_nearing(seen, seconds, slow) for slow in _SLOWNESSES_S]
        missed = np.array([one[2] for one in tries])
        best = missed.argmin(axis=0)
        found: dict[str, float] = {}
        for at, sensor in enumerate(self._values):
            slow = float(_SLOWNESSES_S[best[at]])
            away = abs(float(tries[best[at]][1][at]))
            changed = away * (1 - math.exp(-len(seconds) * INTERVAL_S / slow))
            clear = missed[best[at], at] <= _MISSED * seen[:, at].var()
            if changed >= _CHANGED_C and clear and best[at] > 0:
                slowest = best[at] == len(tries) - 1
                found[sensor] = math.inf if slowest else slow
        return found

    def _after_chips(self, latest: int = 0) -> tuple[Floats, Floats]:
        start = self._step_start + _CHIP_S
        if latest:
            start = max(start, self._length - latest)
        seen: Floats = np.array([v[start:] for v in self._values.values()], float).T
        seconds: Floats = np.arange(len(seen), dtype=float) * INTERVAL_S
        return seen, seconds

    def _read_once(self, sensor: str) -> bool:
        """Or not even that, in this step."""
        every = self._seldom.get(sensor, 0.0)
        return self.step_length <= 2 * round(every / INTERVAL_S)

    def ends_at(self) -> dict[str, float]:
        """Where each temperature ends up, for a step that ran out of time: rather too
        high than too low. One that no longer rises ends at its average.

        The nearer a cooler gets to its final temperature, the slower it warms. So the
        rises over the thirds of the step get smaller by the same factor each time.
        """
        third = self.step_length // 3
        width = min(third, WINDOW)
        found = self.averages()
        if not width:
            return found
        for sensor, seen in self._values.items():
            first, second, last = (
                sum(seen[end - width : end]) / width
                for end in (
                    self._length - 2 * third,
                    self._length - third,
                    self._length,
                )
            )
            rise = last - second
            if rise <= 0:
                continue
            before = second - first
            if rise > _JUMPED * max(before, 0.0):
                found[sensor] = max(last + rise, seen[-1])
                continue
            factor = min(max(rise / before, _LEAST_SLOWING), _MOST_SLOWING)
            found[sensor] = max(last + rise * factor / (1 - factor), seen[-1])
        return found

    def power(self) -> dict[HeatSource, float]:
        """Averages of the sources that were known at least half of the time."""
        known = {
            source: watts[~np.isnan(watts)]
            for source, watts in self._latest_power().items()
        }
        return {
            source: float(watts.mean())
            for source, watts in known.items()
            if 0 < len(watts) >= self._window() / 2
        }

    def heat_is_steady(self, loaded: Collection[HeatSource]) -> bool:
        """No source's power moved by over a quarter.

        That is a quarter of its own where a load runs on it. An idle one can double
        its few watts at any time, so it is compared with the loaded ones.
        """
        averages = self.power()
        most = max((averages[s] for s in loaded if s in averages), default=None)
        if most is None:
            return True
        latest = self._latest_power()
        for source, average in averages.items():
            parts = [
                part[~np.isnan(part)] for part in np.array_split(latest[source], _PARTS)
            ]
            means = [float(part.mean()) for part in parts if len(part)]
            level = average if source in loaded else most
            if max(means) - min(means) > _STEADY_POWER * level:
                return False
        return True

    def log(self) -> TemperatureLog:
        power = {source: np.array(seen, float) for source, seen in self._power.items()}
        return TemperatureLog(
            INTERVAL_S,
            {sensor: np.array(seen, float) for sensor, seen in self._values.items()},
            {s: watts for s, watts in power.items() if not np.all(np.isnan(watts))},
        )

    def _window(self) -> int:
        return min(self.step_length, WINDOW)

    def _latest(self) -> Floats:
        start = self._length - self._window()
        return np.array([seen[start:] for seen in self._values.values()], float)

    def _latest_power(self) -> dict[HeatSource, Floats]:
        start = self._length - self._window()
        return {s: np.array(seen[start:], float) for s, seen in self._power.items()}


def _nearing(
    seen: Floats, seconds: Floats, slowness: Floats | float
) -> tuple[Floats, Floats, Floats]:
    """Where each column ends up if it is this slow, how far from there it began, and
    the mean square of what that misses."""
    falls = np.exp(-seconds[:, None] / slowness) * np.ones(seen.shape[1])
    around = falls - falls.mean(axis=0)
    means = seen.mean(axis=0)
    away: Floats = (around * (seen - means)).sum(axis=0) / (around**2).sum(axis=0)
    missed: Floats = np.square(seen - means - around * away).mean(axis=0)
    end: Floats = means - away * falls.mean(axis=0)
    return end, away, missed
