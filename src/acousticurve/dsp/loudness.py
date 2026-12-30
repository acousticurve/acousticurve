"""How loud a recording is, whether it was steady, and what the fan adds."""

from dataclasses import dataclass

import numpy as np

from .arrays import Floats
from .spectrum import Correction
from .thresholds import Thresholds
from .weighting import a_weighting_db

_SILENT_DB = -200.0


@dataclass(frozen=True)
class Loudness:
    level_db: float
    """Median A-weighted level, relative to full scale."""
    spread_db: float
    """Difference between the 90th and 10th percentile of the 100 ms blocks."""
    silent: bool = False
    """The microphone gave no signal at all: muted, not quiet."""


def measure_loudness(
    samples: Floats, rate: int, correction_db: Correction | None = None
) -> Loudness:
    if not np.any(samples):
        return Loudness(_SILENT_DB, 0.0, silent=True)
    levels = BlockLevels(rate, correction_db).measure(samples)
    low, high = np.percentile(levels, [10, 90])
    return Loudness(float(np.median(levels)), float(high - low))


class BlockLevels:
    """The A-weighted level of each tenth of a second."""

    def __init__(self, rate: int, correction_db: Correction | None = None) -> None:
        self.size = rate // 10
        self._window = np.hanning(self.size)
        freqs = np.fft.rfftfreq(self.size, 1 / rate)
        gain_db = a_weighting_db(freqs)
        if correction_db is not None:
            gain_db = gain_db - correction_db(freqs)
        self._gain = 10 ** (gain_db / 10) * ((freqs >= 20) & (freqs <= 20000))

    def measure(self, samples: Floats) -> Floats:
        size, window = self.size, self._window
        blocks = samples[: len(samples) // size * size].reshape(-1, size) * window
        power = (
            (np.abs(np.fft.rfft(blocks, axis=1)) ** 2 * self._gain).sum(axis=1)
            * 2
            / (np.sum(window**2) * size)
        )
        levels: Floats = 10 * np.log10(np.maximum(power, 10 ** (_SILENT_DB / 10)))
        return levels


def is_steady(loudness: Loudness, th: Thresholds) -> bool:
    return not loudness.silent and loudness.spread_db <= th.max_spread_db


def above_background(
    level_db: float, background_db: float, th: Thresholds
) -> tuple[float, bool]:
    """The fan's own level.

    (level, True) means "at most this": the background hides the fan.
    """
    if level_db - background_db < th.background_margin_db:
        return level_db, True
    return float(
        10 * np.log10(10 ** (level_db / 10) - 10 ** (background_db / 10))
    ), False
