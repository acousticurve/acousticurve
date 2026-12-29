"""Speeds at which a fan's tone stands out from its own trend: hums to avoid."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.stats import siegelslopes

from .arrays import Bools, Floats, Indexes
from .following import Line, belongs
from .spectrum import Spectrum
from .thresholds import Thresholds
from .tones import Tone, find_tones, same_speeds, without

_HARMONICS = 8
_HIGHEST_HZ = 8000.0
_NOT_STANDING_OUT_DB = 4.0
_TWIN = 0.08
"""Two like fans on one header turn at nearly the same speed: within this share."""
_TWIN_HARMONICS = 3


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
    lines: Sequence[Line],
    constants: Sequence[float],
    th: Thresholds,
) -> Bools:
    judged = [
        _judge(steps, line, harmonic, lines, constants, th)
        for line in lines
        for harmonic in range(1, _HARMONICS + 1)
    ]
    bad: Bools = np.zeros(len(steps), dtype=np.bool_)
    for one in judged:
        above = one.above_db
        for other in judged:
            if other.line is not one.line:
                # Where two fans' tones meet, only what is too loud for both is a hum.
                meet = abs(other.peaks_hz - one.peaks_hz) <= th.same_frequency_hz
                above = np.where(meet, np.fmin(above, other.above_db), above)
        # Comparisons with nan, a step that could not be measured, are False.
        bad |= (above >= th.bad_above_trend_db) & (one.excess_db >= th.tone_excess_db)
    return bad


@dataclass(frozen=True, eq=False)
class _Judged:
    """One multiple of a fan's own tone, at each step."""

    line: Line
    peaks_hz: Floats
    """Where it was measured; nan where it could not be."""
    above_db: Floats
    """How much louder it is than its trend."""
    excess_db: Floats


def _judge(
    steps: Sequence[Spectrum],
    line: Line,
    harmonic: int,
    lines: Sequence[Line],
    constants: Sequence[float],
    th: Thresholds,
) -> _Judged:
    freqs = line.freqs * harmonic
    others = [
        other.freqs * k
        for other in lines
        if other is not line
        for k in range(1, _HARMONICS + 1)
    ]
    measured = [
        _level_at(spec, freq, constants, [float(o[i]) for o in others], th)
        for i, (spec, freq) in enumerate(zip(steps, freqs.tolist(), strict=True))
    ]
    speeds = same_speeds(line.freqs, th.same_speed, th.same_frequency_hz)
    level = _at_each_speed(np.array([m[0] for m in measured]), speeds)
    excess = _at_each_speed(np.array([m[1] for m in measured]), speeds)
    above = np.full(len(level), np.nan)
    known = np.isfinite(level)
    alone = ~_is_beside(known)
    if np.count_nonzero(known) >= th.min_trend_steps:
        log_speed = np.log10(_at_each_speed(line.freqs, speeds))
        # Below the speed where a quiet fan comes out of the room, its trend is unknown.
        heard = excess >= _NOT_STANDING_OUT_DB
        if heard[-1] and np.count_nonzero(heard) >= th.min_trend_steps:
            known = heard
        above = _above_trend(log_speed, level, known, th.min_trend_steps)
        # It may be as loud at the next speeds, where something else hides it.
        above[alone] = np.nan
    peaks_hz = np.array([m[2] for m in measured])
    # Another step at this speed cannot speak for one that was not measured.
    above = np.where(np.isfinite(peaks_hz), above[speeds], np.nan)
    return _Judged(line, peaks_hz, above, excess[speeds])


def _is_beside(measured: Bools) -> Bools:
    """Whether the speed just below or just above each one was measured."""
    beside: Bools = np.zeros(len(measured), dtype=np.bool_)
    beside[1:] |= measured[:-1]
    beside[:-1] |= measured[1:]
    return beside


def _at_each_speed(values: Floats, speeds: Indexes) -> Floats:
    """One value for all steps at which the fan turns equally fast."""
    known = [values[(speeds == n) & np.isfinite(values)] for n in np.unique(speeds)]
    return np.array([np.median(v) if len(v) else np.nan for v in known])


def fixed_tones(
    steps: Sequence[Spectrum],
    repeats: Sequence[Spectrum | None],
    lines: Sequence[Line],
    constants: Sequence[float],
    th: Thresholds,
) -> list[FixedTone]:
    """Tones that are neither the fan's own nor constant."""
    seen: list[tuple[float, int]] = []
    unexplained: list[tuple[float, int]] = []
    for i, spec in enumerate(steps):
        tones = without(find_tones(spec, th.tone_excess_db), constants, th)
        for tone in tones:
            seen.append((tone.freq_hz, i))
            if not any(_is_own(tone, tones, float(o.freqs[i]), th) for o in lines):
                unexplained.append((tone.freq_hz, i))
    found: list[FixedTone] = []
    while unexplained:
        first, _ = unexplained[0]

        def is_same(one: tuple[float, int], first: float = first) -> bool:
            return abs(one[0] - first) <= th.same_frequency_hz

        own = [i for f, i in unexplained if is_same((f, i))]
        unexplained = [u for u in unexplained if not is_same(u)]
        # In between, a harmonic may pass the same frequency; the tone is there too.
        group = [(f, i) for f, i in seen if is_same((f, i)) and own[0] <= i <= own[-1]]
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
    if np.isnan(own_hz):
        return False
    multiple = max(round(tone.freq_hz / own_hz), 1)
    off = abs(tone.freq_hz - multiple * own_hz)
    if multiple <= _HARMONICS and off <= _near_hz(tone.freq_hz):
        return True  # bad_steps judges it
    twin = multiple <= _TWIN_HARMONICS and off <= _TWIN * tone.freq_hz
    if not twin and not belongs(tone.freq_hz, own_hz):
        return False
    # Near a multiple by chance? Nothing else judges it, so it must not be loud.
    own = [t.excess_db for t in tones if t != tone and round(t.freq_hz / own_hz) == 1]
    return tone.excess_db < max(own, default=th.tone_excess_db) + th.bad_above_trend_db


def _near_hz(freq: float) -> float:
    return max(3.0, 0.01 * freq)


def _level_at(
    spec: Spectrum,
    freq: float,
    constants: Sequence[float],
    others: Sequence[float],
    th: Thresholds,
) -> tuple[float, float, float]:
    """Level, excess and frequency of the strongest peak near freq; nan where hidden."""
    if not freq <= _HIGHEST_HZ:  # or it is nan
        return np.nan, np.nan, np.nan
    near = abs(spec.freqs - freq) <= _near_hz(freq)
    free = near.copy()
    for constant in constants:
        free &= abs(spec.freqs - constant) > th.same_frequency_hz
    for other in others:
        if abs(other - freq) > th.same_frequency_hz:  # closer, both read the same peak
            free &= abs(spec.freqs - other) >= abs(spec.freqs - freq)
    if np.count_nonzero(free) < max(2.0, 0.4 * np.count_nonzero(near)):
        return np.nan, np.nan, np.nan
    bins = np.flatnonzero(free)
    top = int(bins[np.argmax(spec.excess_db[bins])])
    is_peak = spec.excess_db[top] >= np.max(spec.excess_db[max(top - 1, 0) : top + 2])
    if not is_peak and spec.excess_db[top] >= _NOT_STANDING_OUT_DB:
        return np.nan, np.nan, np.nan  # the slope of a louder tone beside it
    return (
        float(spec.level_db[top]),
        float(spec.excess_db[top]),
        float(spec.freqs[top]),
    )


def _above_trend(
    log_speed: Floats, level_db: Floats, measured: Bools, min_steps: int
) -> Floats:
    """How far each level is above a straight line through the others.

    Repeated medians keep the line in place even when a hum covers 40% of the steps.
    """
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
