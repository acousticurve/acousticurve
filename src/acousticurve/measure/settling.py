"""Readings once a second, and whether they have stopped changing."""

import math
from collections.abc import Callable, Collection, Iterable, Mapping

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
"""Seconds until a chip has followed its load. What still changes then is its cooler."""
_WHOLE_C = 0.9
"""A smaller change, and a sensor does not only show whole degrees. Some show those of
another number, such as 52.85 and 53.85."""
_USUAL_SLOWNESS_S = 120.0
"""How long many parts take for 63% of a change."""
_SOONEST, _LATEST = 60, 240
"""Readings that tell about where a part ends up, at least and at most."""
_PARTS = 4
"""The window's power is compared in parts, so that short spikes do not count."""


def left_to_rise(first: float, second: float, last: float) -> float:
    """How much warmer a part still gets, by its averages at the end of each third of
    the time since its load began."""
    rise, before = last - second, second - first
    if rise <= 0:
        return 0.0
    if rise > _JUMPED * max(before, 0.0):
        return rise
    factor = min(max(rise / before, _LEAST_SLOWING), _MOST_SLOWING)
    return rise * factor / (1 - factor)


class Recording:
    """Values by sensor, one of each a second."""

    def __init__(
        self,
        sensors: Iterable[str],
        read_every_s: Mapping[str, float] | None = None,
        waits_for: Callable[[str], bool] = lambda sensor: True,
        chips: Mapping[str, str] | None = None,
    ) -> None:
        """read_every_s: where it is not every second. waits_for: whether a temperature
        has to settle. chips: which one each sensor of a chip belongs to."""
        self._waits_for = waits_for
        self._chips = chips or {}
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

    def settled(self, windows: int = 1) -> bool:
        """windows: over how many. In a single one, noise can hide a slow rise."""
        waited = filter(self._waits_for, self._values)
        return self.step_length >= windows * WINDOW and not self.changing(
            waited, windows
        )

    def changing(
        self,
        sensors: Iterable[str],
        windows: int = 1,
        steady: float = _STEADY_PER_MINUTE,
    ) -> set[str]:
        """Those of them that are not steady yet, or all if it is too soon to tell.
        steady: degrees a minute below which they are."""
        rates = self.per_minute(sensors, windows)
        return {sensor for sensor, rate in rates.items() if abs(rate) >= steady}

    def per_minute(self, sensors: Iterable[str], windows: int = 1) -> dict[str, float]:
        """By how much each still changes. Infinite if it is too soon to tell.

        The cores of a chip jump by a degree or more all the time, each at another
        moment, and share one cooler. So the average of the chip counts for them.
        """
        length = windows * WINDOW
        found: dict[str, float] = {}
        together: dict[str, list[str]] = {}
        for sensor in sensors:
            if self.step_length < length:
                found[sensor] = math.inf
            elif every := self._seldom.get(sensor):
                found[sensor] = self._seldom_per_minute(sensor, every, windows)
            else:
                together.setdefault(self._chips.get(sensor, sensor), []).append(sensor)
        seconds = np.arange(length) * INTERVAL_S
        seconds -= seconds.mean()
        for several in together.values():
            seen = np.array([self._values[s][-length:] for s in several], float)
            rate = 60 * float(seen.mean(axis=0) @ seconds) / float(seconds @ seconds)
            found |= dict.fromkeys(several, rate)
        return found

    def shows_whole_degrees(self, sensor: str) -> bool:
        """As far as this step tells. Also true if it has not changed at all."""
        changes = np.abs(np.diff(self._values[sensor][self._step_start :]))
        return not np.any((changes > 0) & (changes < _WHOLE_C))

    def risen(self, sensors: Iterable[str]) -> dict[str, float]:
        """How much warmer each is than it was in the middle of the step. That also
        shows a slow rise of a sensor with whole degrees, which stays at the same number
        for many minutes."""
        third = self.step_length // 3
        width = min(third, WINDOW)
        if not width:
            return dict.fromkeys(sensors, 0.0)
        middle = self._length - self.step_length // 2 + width // 2
        found: dict[str, float] = {}
        for sensor in sensors:
            seen = self._values[sensor]
            before, now = seen[middle - width : middle], seen[-width:]
            found[sensor] = (sum(now) - sum(before)) / width
        return found

    def _seldom_per_minute(self, sensor: str, every_s: float, windows: int) -> float:
        """By different readings, all of this step."""
        apart = 2 * windows * round(every_s / INTERVAL_S)
        if self.step_length <= apart:
            return math.inf
        seen = self._values[sensor]
        return 60 * (seen[-1] - seen[-1 - apart]) / (apart * INTERVAL_S)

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

    def moved(self, sensor: str) -> bool:
        """Whether it has shown more than one value in this step."""
        return len({*self._values[sensor][self._step_start :]}) > 1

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

    def about_ends_at(self, sensor: str) -> float | None:
        """Roughly where a part ends up, as if it were as slow as many are. Good enough
        to compare two loads, but not to say that a part stays below its limit. None if
        it is too soon to tell."""
        readings = 2 * round(self._seldom.get(sensor, 0.0) / INTERVAL_S)
        if self.step_length < _SOONEST or self.step_length <= readings:
            return None
        start = max(self._step_start + _CHIP_S, self._length - _LATEST)
        seen: Floats = np.array(self._values[sensor][start:], float)
        falls = np.exp(-np.arange(len(seen), dtype=float) / _USUAL_SLOWNESS_S)
        around = falls - falls.mean()
        away = float(around @ seen / (around @ around))
        return float(seen.mean() - away * falls.mean())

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
            if last > second:
                found[sensor] = max(last + left_to_rise(first, second, last), seen[-1])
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
