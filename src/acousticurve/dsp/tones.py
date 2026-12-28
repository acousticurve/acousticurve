"""Narrow tones in a spectrum, and those that keep their pitch at any speed."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.signal import find_peaks

from .arrays import Floats, Indexes
from .spectrum import Spectrum
from .thresholds import Thresholds


@dataclass(frozen=True)
class Tone:
    freq_hz: float
    level_db: float
    excess_db: float
    """Height above the local noise floor."""


@dataclass(frozen=True)
class Series:
    """A tone whose frequency follows fan speed."""

    order: float
    """Its frequency in Hz at one revolution per second; the blade count, for blades.
    Without a speed signal, 100 % is taken for 25 revolutions."""
    run: int
    """The steps it was followed through."""


_APART = 4


def find_tones(
    spec: Spectrum,
    min_excess_db: float,
    low_hz: float = 20.0,
    high_hz: float = 8000.0,
    apart: int = _APART,
) -> list[Tone]:
    """apart: of tones closer than so many lines of the spectrum, only the strongest."""
    peaks, _ = find_peaks(spec.excess_db, height=min_excess_db, distance=apart)
    return [
        Tone(float(spec.freqs[i]), float(spec.level_db[i]), float(spec.excess_db[i]))
        for i in peaks
        if low_hz <= spec.freqs[i] <= high_hz
    ]


def same_speeds(speeds: Floats, share: float, least: float = 0.0) -> Indexes:
    """A number for each speed, from 0. Those that differ by at most this share, or by
    this least amount, get the same one; nan, an unknown speed, always its own."""
    numbers: Indexes = np.zeros(len(speeds), dtype=np.intp)
    slowest, number = np.nan, -1
    for i in np.argsort(speeds).tolist():
        speed = float(speeds[i])
        if not speed <= max(slowest * (1 + share), slowest + least):
            slowest, number = speed, number + 1
        numbers[i] = number
    return numbers


def constant_frequencies(
    steps: Sequence[Spectrum],
    backgrounds: Sequence[Spectrum],
    speeds: Floats,
    th: Thresholds,
) -> list[float]:
    """Frequencies that are not this fan's: in the background, or at most speeds.

    speeds: the fan's, in any unit; nan where unknown.
    """
    least = th.background_tone_excess_db
    # All of them: which of two close ones is the stronger can change meanwhile.
    found = [t.freq_hz for b in backgrounds for t in find_tones(b, least, apart=1)]
    per_step = [np.array([t.freq_hz for t in find_tones(s, least)]) for s in steps]
    for freqs in per_step:
        for freq in freqs.tolist():
            if any(abs(freq - f) <= th.same_frequency_hz for f in found):
                continue
            seen = [
                bool(np.any(abs(f - freq) <= th.same_frequency_hz)) for f in per_step
            ]
            # At speeds closer than this, a tone of the fan would not seem to move.
            share = max(th.same_speed, th.same_frequency_hz / freq)
            numbers = same_speeds(speeds, share)
            needed = max(th.constant_min_steps, len(np.unique(numbers)) // 2)
            if len(np.unique(numbers[seen])) >= needed:
                found.append(freq)
    return found


def without(
    tones: Sequence[Tone], freqs: Sequence[float], th: Thresholds
) -> list[Tone]:
    return [
        t
        for t in tones
        if not any(abs(t.freq_hz - f) <= th.same_frequency_hz for f in freqs)
    ]
