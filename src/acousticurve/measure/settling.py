"""Readings once a second, and whether they have stopped changing."""

from collections.abc import Collection, Iterable, Mapping

import numpy as np

from ..dsp.arrays import Floats
from .cooling_model import HeatSource, TemperatureLog

INTERVAL_S = 1.0
WINDOW = 120
"""Readings that must be steady, and that are averaged."""
_STEADY_PER_MINUTE = 0.1
_STEADY_POWER = 0.25
_PARTS = 4
"""The window's power is compared in parts, so that short spikes do not count."""


class Recording:
    """Values by sensor, one of each a second."""

    def __init__(self, sensors: Iterable[str]) -> None:
        self._values: dict[str, list[float]] = {sensor: [] for sensor in sensors}
        self._power: dict[HeatSource, list[float]] = {"cpu": [], "gpu": []}
        self._length = 0
        self._step_start = 0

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
        per_minute = 60 * (seconds @ self._latest().T) / (seconds @ seconds)
        return bool(np.all(np.abs(per_minute) < _STEADY_PER_MINUTE))

    def averages(self) -> dict[str, float]:
        means = self._latest().mean(axis=1)
        return {
            sensor: float(mean)
            for sensor, mean in zip(self._values, means, strict=True)
        }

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
