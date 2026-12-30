"""Which tones people hear in noise, and how much of a swelling.

The ear compares a tone with all noise in its critical band, not with the noise at one
frequency. Bands and threshold are those of the Joint Nordic Method, as in ISO
1996-2:2007, Annex C, and in ETSU-R-97, which is free to read.
"""

import math

LINE_HZ = 2.2
"""The level of a tone in a spectrum, for one Hz, times this is its power: the window
spreads it over 1.5 lines of 1.46 Hz."""


DEEPEST_DB = 40.0
"""Deeper swells sound the same."""


def critical_band_hz(freq_hz: float) -> float:
    return max(100.0, 0.2 * freq_hz)


def is_audible(tone: float, noise: float, freq_hz: float) -> bool:
    """noise: in the whole critical band. Both as power."""
    if tone <= 0:
        return False
    least_db = -2 - math.log10(1 + (freq_hz / 502) ** 2.5)
    return noise <= 0 or 10 * math.log10(tone / noise) > least_db


def swell_db(one: float, other: float, noise: float) -> float:
    """From the quietest to the loudest moment of two tones together, with the noise in
    their critical band. All as power."""
    both, swing = one + other + noise, 2 * math.sqrt(one * other)
    return level_range_db(both, swing)


def level_range_db(mean: float, swing: float) -> float:
    """Of a power that goes up and down by swing."""
    if swing >= mean * (1 - 2 / (1 + 10 ** (DEEPEST_DB / 10))):
        return DEEPEST_DB
    return 10 * math.log10((mean + swing) / (mean - swing))
