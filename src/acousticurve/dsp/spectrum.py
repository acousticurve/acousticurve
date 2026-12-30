"""Averaged, A-weighted spectra and the noise floor beneath their peaks."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property

import numpy as np
from scipy import fft
from scipy.ndimage import median_filter
from scipy.signal import get_window, welch

from .arrays import Floats
from .weighting import a_weighting_db

Correction = Callable[[Floats], Floats]
"""Gives the microphone's own gain in dB at each frequency, to be subtracted."""

_FLOOR_BINS = 81
_LOWEST_POWER = 1e-20


@dataclass(frozen=True, eq=False)
class Spectrum:
    freqs: Floats
    level_db: Floats
    """A-weighted power density, relative to full scale."""

    @cached_property
    def floor_db(self) -> Floats:
        return median_filter(self.level_db, size=_FLOOR_BINS)

    @cached_property
    def excess_db(self) -> Floats:
        return self.level_db - self.floor_db


def compute_spectrum(
    samples: Floats, rate: int, correction_db: Correction | None = None
) -> Spectrum:
    if len(samples) < 2 * rate:
        raise ValueError("recording is shorter than 2 seconds")
    segment = _segment(rate)
    freqs, power = welch(
        samples - np.mean(samples),
        rate,
        window="hann",
        nperseg=segment,
        noverlap=segment // 2,
    )
    level = 10 * np.log10(np.maximum(power, _LOWEST_POWER)) + a_weighting_db(freqs)
    if correction_db is not None:
        level = level - correction_db(freqs)
    return Spectrum(freqs, level)


def _segment(rate: int) -> int:
    length: int = 2 ** int(np.ceil(np.log2(0.6 * rate)))
    return length


class QuickSpectrum:
    """compute_spectrum many times a second: what stays the same is calculated once.

    In single precision, which differs by less than 0.01 dB where people hear.
    """

    def __init__(self, rate: int, correction_db: Correction | None = None) -> None:
        self._segment = _segment(rate)
        window: Floats = get_window("hann", self._segment)
        self._window = window.astype(np.float32)
        self._freqs = fft.rfftfreq(self._segment, 1 / rate)
        # Twice, for the negative frequencies. Neither end has one.
        self._gain_db = 10 * np.log10(2 / (rate * np.sum(window**2))) + a_weighting_db(
            self._freqs
        )
        self._gain_db[[0, -1]] -= 10 * np.log10(2)
        if correction_db is not None:
            self._gain_db -= correction_db(self._freqs)

    def compute(self, samples: Floats) -> Spectrum:
        parts = np.lib.stride_tricks.sliding_window_view(
            samples.astype(np.float32), self._segment
        )[:: self._segment // 2]
        level = parts.mean(axis=1, keepdims=True)
        found = fft.rfft((parts - level) * self._window, axis=1)
        power = np.mean(found.real**2 + found.imag**2, axis=0, dtype=np.float64)
        return Spectrum(
            self._freqs, 10 * np.log10(np.maximum(power, _LOWEST_POWER)) + self._gain_db
        )
