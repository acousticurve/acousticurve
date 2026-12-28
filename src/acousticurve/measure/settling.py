"""Readings once a second, and whether they have stopped changing."""

from collections.abc import Iterable, Mapping

import numpy as np

from ..dsp.arrays import Floats
from .cooling_model import TemperatureLog

INTERVAL_S = 1.0
WINDOW = 120
"""Readings that must be steady, and that are averaged."""
_STEADY_PER_MINUTE = 0.1


class Recording:
    """Values by sensor, one of each a second."""

    def __init__(self, sensors: Iterable[str]) -> None:
        self._values: dict[str, list[float]] = {sensor: [] for sensor in sensors}
        self._length = 0
        self._step_start = 0

    def add(self, values: Mapping[str, float]) -> None:
        for sensor, seen in self._values.items():
            seen.append(values[sensor])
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

    def log(self) -> TemperatureLog:
        return TemperatureLog(
            INTERVAL_S,
            {sensor: np.array(seen, float) for sensor, seen in self._values.items()},
        )

    def _latest(self) -> Floats:
        start = max(self._step_start, self._length - WINDOW)
        return np.array([seen[start:] for seen in self._values.values()], float)
