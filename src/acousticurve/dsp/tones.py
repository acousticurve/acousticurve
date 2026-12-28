"""Narrow tones in a spectrum, and which of them follow the fan's speed."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.signal import find_peaks

from .arrays import Floats
from .spectrum import Spectrum
from .thresholds import Thresholds

HARMONICS = 12
"""Multiples of a series' own frequency that are taken to belong to it."""
_SAME_SERIES = 0.02
_MULTIPLE = 0.01


@dataclass(frozen=True)
class Tone:
    freq_hz: float
    level_db: float
    excess_db: float
    """Height above the local noise floor."""


@dataclass(frozen=True)
class Series:
    """A tone whose frequency is proportional to fan speed."""

    order: float
    """Its frequency in Hz at one revolution per second; the blade count, for blades."""
    run: int
    """The most neighbouring steps it was followed through."""


def find_tones(
    spec: Spectrum, min_excess_db: float, low_hz: float = 20.0, high_hz: float = 8000.0
) -> list[Tone]:
    peaks, _ = find_peaks(spec.excess_db, height=min_excess_db, distance=4)
    return [
        Tone(float(spec.freqs[i]), float(spec.level_db[i]), float(spec.excess_db[i]))
        for i in peaks
        if low_hz <= spec.freqs[i] <= high_hz
    ]


def constant_frequencies(
    steps: Sequence[Spectrum], backgrounds: Sequence[Spectrum], th: Thresholds
) -> list[float]:
    """Frequencies that are not this fan's: in the background, or in most steps."""
    least = th.background_tone_excess_db
    found = [t.freq_hz for b in backgrounds for t in find_tones(b, least)]
    per_step = [np.array([t.freq_hz for t in find_tones(s, least)]) for s in steps]
    needed = max(th.constant_min_steps, len(steps) // 2)
    for freqs in per_step:
        for freq in freqs.tolist():
            if any(abs(freq - f) <= th.same_frequency_hz for f in found):
                continue
            seen = sum(
                bool(np.any(abs(f - freq) <= th.same_frequency_hz)) for f in per_step
            )
            if seen >= needed:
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


def belongs(order: float, series_order: float) -> bool:
    """Whether a tone of this order is a series' own tone or one of its multiples."""
    return any(
        abs(order / (k * series_order) - 1) <= _SAME_SERIES
        for k in range(1, HARMONICS + 1)
    )


def find_series(
    tones: Sequence[Sequence[Tone]],
    rev_per_s: Floats,
    min_run: int,
    th: Thresholds,
    orders: tuple[float, float] = (2.0, 20.0),
) -> list[Series]:
    """Follow tones through the steps, strongest evidence first."""
    # From here on a tone is only its order: its frequency per revolution per second.
    left = [
        np.array([t.freq_hz for t in step]) / rev
        for step, rev in zip(tones, rev_per_s.tolist(), strict=True)
    ]
    found: list[Series] = []
    while (
        best := _longest_run(left, min_run, th.follow_tolerance, orders)
    ) is not None:
        found.append(best)
        left = [
            np.array([q for q in step.tolist() if not belongs(q, best.order)])
            for step in left
        ]
    return [s for s in found if not any(_is_multiple(s, other) for other in found)]


def find_series_without_rpm(
    tones: Sequence[Sequence[Tone]], percents: Floats, th: Thresholds
) -> tuple[Floats, list[Series]]:
    """For a fan with no speed signal: assume speed is proportional to percent + offset.

    Returns a made-up speed per step, right only up to a constant factor.
    """
    best_speeds: Floats = percents / 4
    best: list[Series] = []
    for offset in range(-5, 21):
        if np.any(percents + offset <= 0):
            continue
        speeds: Floats = (percents + offset) / 4
        series = find_series(tones, speeds, th.follow_min_steps_no_rpm, th, (1.0, 40.0))
        if series and (not best or _run(series) > _run(best)):
            best_speeds, best = speeds, series
    return best_speeds, best


def _run(series: Sequence[Series]) -> int:
    return max(s.run for s in series)


def _is_multiple(series: Series, other: Series) -> bool:
    ratio = series.order / other.order
    return round(ratio) >= 2 and abs(ratio / round(ratio) - 1) <= _MULTIPLE


def _longest_run(
    steps: Sequence[Floats], min_run: int, tolerance: float, orders: tuple[float, float]
) -> Series | None:
    best: tuple[int, float, float] | None = None
    for step in steps:
        for order in step[(step >= orders[0]) & (step <= orders[1])].tolist():
            nearest = [
                float(s[np.argmin(abs(s / order - 1))]) if len(s) else np.inf
                for s in steps
            ]
            hits = [abs(q / order - 1) <= tolerance for q in nearest]
            run = _streak(hits)
            if run < min_run:
                continue
            followed = [q for q, hit in zip(nearest, hits, strict=True) if hit]
            error = float(np.mean([abs(q / order - 1) for q in followed]))
            candidate = (run, -error, float(np.median(followed)))
            if best is None or candidate > best:
                best = candidate
    return None if best is None else Series(order=best[2], run=best[0])


def _streak(hits: Sequence[bool]) -> int:
    longest = current = 0
    for hit in hits:
        current = current + 1 if hit else 0
        longest = max(longest, current)
    return longest
