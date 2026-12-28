"""Speeds at which a fan's tone stands out from its own trend: hums to avoid."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.stats import siegelslopes

from .arrays import Bools, Floats
from .spectrum import Spectrum
from .thresholds import Thresholds
from .tones import Series, Tone, belongs, find_tones, without

_HARMONICS = 8
_HIGHEST_HZ = 8000.0
_MASK_HZ = 4.0
"""Half the width of a peak in the spectrum, hidden around a constant tone."""
_NOT_STANDING_OUT_DB = 4.0


@dataclass(frozen=True)
class FixedTone:
    """A tone that keeps its frequency but sounds only at some speeds: a rattle, say."""

    freq_hz: float
    steps: tuple[int, ...]
    confirmed: bool
    """Heard again in a second recording of every one of these steps."""


@dataclass(frozen=True)
class BadRange:
    low_percent: float
    high_percent: float
    low_rpm: float | None
    high_rpm: float | None


def bad_steps(
    steps: Sequence[Spectrum],
    rev_per_s: Floats,
    series: Sequence[Series],
    constants: Sequence[float],
    th: Thresholds,
) -> Bools:
    bad: Bools = np.zeros(len(steps), dtype=np.bool_)
    log_speed: Floats = np.log10(rev_per_s)
    speeds = rev_per_s.tolist()
    for one in series:
        others = [
            s.order * k for s in series if s != one for k in range(1, _HARMONICS + 1)
        ]
        for harmonic in range(1, _HARMONICS + 1):
            order = one.order * harmonic
            measured = [
                _level_at(spec, order * rev, constants, [o * rev for o in others])
                for spec, rev in zip(steps, speeds, strict=True)
            ]
            level = np.array([m[0] for m in measured])
            excess = np.array([m[1] for m in measured])
            if np.count_nonzero(np.isfinite(level)) < th.min_trend_steps:
                continue
            above = _above_trend(log_speed, level, th.min_trend_steps)
            # Comparisons with nan, a step that could not be measured, are False.
            bad |= (above >= th.bad_above_trend_db) & (excess >= th.tone_excess_db)
    return bad


def fixed_tones(
    steps: Sequence[Spectrum],
    repeats: Sequence[Spectrum | None],
    rev_per_s: Floats,
    series: Sequence[Series],
    constants: Sequence[float],
    th: Thresholds,
) -> list[FixedTone]:
    """Tones that are neither the fan's own nor constant."""
    seen: list[tuple[float, int]] = []
    unexplained: list[float] = []
    for i, (spec, rev) in enumerate(zip(steps, rev_per_s.tolist(), strict=True)):
        tones = without(find_tones(spec, th.tone_excess_db), constants, th)
        for tone in tones:
            seen.append((tone.freq_hz, i))
            if not any(_is_own(tone, tones, s.order * rev, th) for s in series):
                unexplained.append(tone.freq_hz)
    found: list[FixedTone] = []
    while unexplained:
        first = unexplained[0]
        unexplained = [f for f in unexplained if abs(f - first) > th.same_frequency_hz]
        # At some speed a harmonic may pass the same frequency; the tone is there too.
        group = [(f, i) for f, i in seen if abs(f - first) <= th.same_frequency_hz]
        freq = float(np.median([f for f, _ in group]))
        where = tuple(sorted({i for _, i in group}))
        confirmed = all(_sounds_in(repeats[i], freq, th) for i in where)
        found.append(FixedTone(freq, where, confirmed))
    return found


def merge_ranges(
    percents: Sequence[float], rpms: Sequence[float | None], bad: Bools
) -> list[BadRange]:
    ranges: list[BadRange] = []
    start: int | None = None
    flags = [*bad.tolist(), False]
    for i, flag in enumerate(flags):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            end = i - 1
            ranges.append(
                BadRange(percents[start], percents[end], rpms[start], rpms[end])
            )
            start = None
    return ranges


def _sounds_in(spec: Spectrum | None, freq: float, th: Thresholds) -> bool:
    return spec is not None and any(
        abs(t.freq_hz - freq) <= th.same_frequency_hz
        for t in find_tones(spec, th.tone_excess_db)
    )


def _is_own(tone: Tone, tones: Sequence[Tone], own_hz: float, th: Thresholds) -> bool:
    """Whether a tone comes from the fan whose own tone is at own_hz."""
    multiple = round(tone.freq_hz / own_hz)
    if 1 <= multiple <= _HARMONICS and abs(
        tone.freq_hz - multiple * own_hz
    ) <= _near_hz(tone.freq_hz):
        return True  # bad_steps judges it
    if not belongs(tone.freq_hz, own_hz):
        return False
    # Near a multiple by chance? Nothing else judges it, so it must not be loud.
    own = [t.excess_db for t in tones if round(t.freq_hz / own_hz) == 1]
    return tone.excess_db < max(own, default=th.tone_excess_db) + th.bad_above_trend_db


def _near_hz(freq: float) -> float:
    return max(3.0, 0.01 * freq)


def _level_at(
    spec: Spectrum, freq: float, constants: Sequence[float], others: Sequence[float]
) -> tuple[float, float]:
    """Level and excess of the strongest peak near freq; nan where it is hidden."""
    if freq > _HIGHEST_HZ:
        return np.nan, np.nan
    near = abs(spec.freqs - freq) <= _near_hz(freq)
    free = near.copy()
    for constant in constants:
        free &= abs(spec.freqs - constant) > _MASK_HZ
    for other in others:
        free &= abs(spec.freqs - other) >= abs(spec.freqs - freq)
    if np.count_nonzero(free) < max(2.0, 0.4 * np.count_nonzero(near)):
        return np.nan, np.nan
    bins = np.flatnonzero(free)
    top = int(bins[np.argmax(spec.excess_db[bins])])
    is_peak = spec.level_db[top] >= np.max(spec.level_db[max(top - 1, 0) : top + 2])
    if not is_peak and spec.excess_db[top] >= _NOT_STANDING_OUT_DB:
        return np.nan, np.nan  # the slope of a louder tone beside it
    return float(spec.level_db[top]), float(spec.excess_db[top])


def _above_trend(log_speed: Floats, level_db: Floats, min_steps: int) -> Floats:
    """How far each level is above a straight line through the others.

    Repeated medians keep the line in place even when a hum covers 40 % of the steps.
    """
    measured = np.isfinite(level_db)
    above = _residual(log_speed, level_db, measured)
    for _ in range(3):  # leave out what stands out, so that it cannot lift the line
        kept = measured & (above < _NOT_STANDING_OUT_DB)
        if np.count_nonzero(kept) < max(min_steps, np.count_nonzero(measured) // 2):
            break
        above = _residual(log_speed, level_db, kept)
    return above


def _residual(log_speed: Floats, level_db: Floats, used: Bools) -> Floats:
    fit = siegelslopes(level_db[used], log_speed[used])
    residual: Floats = level_db - (fit.slope * log_speed + fit.intercept)
    return residual
