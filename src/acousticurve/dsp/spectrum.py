"""Averaged, A-weighted spectra and the noise floor beneath their peaks."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property

import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import welch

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
    segment = 2 ** int(np.ceil(np.log2(0.6 * rate)))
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
