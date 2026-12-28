"""One fan's recordings in, its loudness and bad speeds out."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

from .dsp.arrays import Bools, Floats
from .dsp.badspeeds import BadRange, FixedTone, bad_steps, fixed_tones, merge_ranges
from .dsp.loudness import Loudness, above_background, is_steady, measure_loudness
from .dsp.spectrum import Correction, Spectrum, compute_spectrum
from .dsp.thresholds import Thresholds
from .dsp.tones import (
    Series,
    Tone,
    constant_frequencies,
    find_series,
    find_series_without_rpm,
    find_tones,
    without,
)


@dataclass(frozen=True)
class Recording:
    spectrum: Spectrum
    loudness: Loudness


@dataclass(frozen=True)
class Step:
    percent: float
    rpm: float | None
    recording: Recording
    repeat: Recording | None = None


@dataclass(frozen=True)
class StepResult:
    percent: float
    rpm: float | None
    level_db: float
    at_background: bool
    """The background hides the fan, so its level is at most this."""
    steady: bool
    tones: list[Tone]


@dataclass(frozen=True)
class FanResult:
    name: str
    identifier: str | None
    """FanControl's name for the fan, when known."""
    steps: list[StepResult]
    bad: list[BadRange]
    unconfirmed: list[FixedTone]
    """Heard at some speeds but not in a second recording; may be the room."""
    unavoidable: list[FixedTone]
    """Heard at most speeds, so no speed avoids them."""
    notes: list[str]


def record(
    samples: Floats, rate: int, correction_db: Correction | None = None
) -> Recording:
    return Recording(
        compute_spectrum(samples, rate, correction_db),
        measure_loudness(samples, rate, correction_db),
    )


def choose_background(candidates: Sequence[Recording], th: Thresholds) -> Recording:
    """The quietest steady recording."""
    steady = [c for c in candidates if is_steady(c.loudness, th)]
    if not steady:
        raise ValueError("no steady background recording")
    return min(steady, key=lambda c: c.loudness.level_db)


def analyse_fan(
    name: str,
    identifier: str | None,
    steps: Sequence[Step],
    room: Recording,
    reference: Recording,
    th: Thresholds | None = None,
) -> FanResult:
    """room: every fan off. reference: only the other fans running."""
    th = th or Thresholds()
    backgrounds = [room.spectrum, reference.spectrum]
    constants = constant_frequencies(
        [s.recording.spectrum for s in steps], backgrounds, th
    )
    results = [_step_result(s, reference.loudness, constants, th) for s in steps]
    result = FanResult(name, identifier, results, [], [], [], _notes(steps, th))

    has_rpm = any(s.rpm for s in steps)
    # A stalled step has nothing to say about how tones follow speed.
    usable = [i for i, s in enumerate(steps) if s.rpm or not has_rpm]
    if len(usable) < th.min_trend_steps:
        return replace(result, notes=[*result.notes, "Too few speeds to judge hums"])

    spectra = [steps[i].recording.spectrum for i in usable]
    repeats = [r.spectrum if (r := steps[i].repeat) else None for i in usable]
    percents = [steps[i].percent for i in usable]
    rpms = [steps[i].rpm if has_rpm else None for i in usable]
    speeds, series = _follow([results[i].tones for i in usable], percents, rpms, th)

    bad = bad_steps(spectra, speeds, series, constants, th)
    fixed = fixed_tones(spectra, repeats, speeds, series, constants, th)
    for tone in fixed:
        if tone.confirmed:
            bad[list(tone.steps)] = True
    return replace(
        result,
        bad=merge_ranges(percents, rpms, bad),
        unconfirmed=[
            replace(t, steps=tuple(usable[i] for i in t.steps))
            for t in fixed
            if not t.confirmed
        ],
        unavoidable=_at_most_speeds(steps, backgrounds, constants, th),
    )


def _step_result(
    step: Step, reference: Loudness, constants: Sequence[float], th: Thresholds
) -> StepResult:
    loudness = step.recording.loudness
    level, hidden = above_background(loudness.level_db, reference.level_db, th)
    tones = find_tones(step.recording.spectrum, th.tone_excess_db)
    return StepResult(
        step.percent,
        step.rpm,
        level,
        hidden,
        is_steady(loudness, th),
        without(tones, constants, th),
    )


def _notes(steps: Sequence[Step], th: Thresholds) -> list[str]:
    notes: list[str] = []
    for step in steps:
        if step.recording.loudness.silent:
            notes.append(f"No signal at {step.percent:g} %: was the microphone muted?")
        elif not is_steady(step.recording.loudness, th):
            notes.append(f"The recording at {step.percent:g} % was unsteady")
    return notes


def _follow(
    tones: Sequence[Sequence[Tone]],
    percents: Sequence[float],
    rpms: Sequence[float | None],
    th: Thresholds,
) -> tuple[Floats, list[Series]]:
    known = [rpm for rpm in rpms if rpm is not None]
    if len(known) < len(rpms):
        return find_series_without_rpm(tones, np.array(percents, dtype=np.float64), th)
    speeds: Floats = np.array(known, dtype=np.float64) / 60
    return speeds, find_series(tones, speeds, th.follow_min_steps, th)


def _at_most_speeds(
    steps: Sequence[Step],
    backgrounds: Sequence[Spectrum],
    constants: Sequence[float],
    th: Thresholds,
) -> list[FixedTone]:
    """Constant tones that the background does not have, so they come with the fan."""
    known = [
        t.freq_hz
        for b in backgrounds
        for t in find_tones(b, th.background_tone_excess_db)
    ]
    heard = [find_tones(s.recording.spectrum, th.tone_excess_db) for s in steps]
    found: list[FixedTone] = []
    for freq in constants:
        if any(abs(freq - k) <= th.same_frequency_hz for k in known):
            continue
        where: Bools = np.array(
            [
                any(abs(t.freq_hz - freq) <= th.same_frequency_hz for t in h)
                for h in heard
            ]
        )
        if np.count_nonzero(where) >= len(steps) // 2:
            indexes = tuple(int(i) for i in np.flatnonzero(where))
            found.append(FixedTone(freq, indexes, confirmed=True))
    return found
