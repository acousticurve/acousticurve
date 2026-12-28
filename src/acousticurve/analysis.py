"""One fan's recordings in, its loudness and bad speeds out."""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

import numpy as np

from .dsp.arrays import Bools, Floats
from .dsp.badspeeds import BadRange, FixedTone, bad_steps, fixed_tones, merge_ranges
from .dsp.loudness import Loudness, above_background, is_steady, measure_loudness
from .dsp.pulsing import Pulse, find_pulses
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
    pulses: tuple[Pulse, ...] = ()
    """Measured from the audio itself: the averaged spectrum cannot show them."""


@dataclass(frozen=True)
class Step:
    percent: float
    rpm: float | None
    recording: Recording
    repeat: Recording | None = None
    background: Recording | None = None
    """Its own, where the reference no longer fits: another fan has changed since."""
    disturbance: str | None = None
    """What else changed the sound meanwhile, such as "Card fan changed its speed"."""


@dataclass(frozen=True)
class StepResult:
    percent: float
    rpm: float | None
    level_db: float
    spread_db: float
    at_background: bool
    """The background hides the fan, so its level is at most this."""
    steady: bool
    """Nothing spoiled the recording; a regular pulse does not."""
    tones: list[Tone]
    pulses: list[Pulse]


@dataclass(frozen=True)
class FanResult:
    name: str
    identifier: str | None
    """FanControl's name for the fan, when known."""
    steps: list[StepResult]
    series: list[Series]
    """More than one means fans that turn at different speeds."""
    bad: list[BadRange]
    fixed: list[FixedTone]
    """Rattles and the like, at some speeds. Unconfirmed ones may be the room."""
    unavoidable: list[FixedTone]
    """Heard at most speeds, so no speed avoids them."""
    notes: list[str]
    followed: bool = True
    """False when its tones rise with its speed in no clear way and no speed signal
    helps. Any of them may be its usual sound, so none is called a hum."""
    silent: list[float] = field(default_factory=list)
    """Percents at which the fan is known to stand still, so nobody recorded them."""


def record(
    samples: Floats, rate: int, correction_db: Correction | None = None
) -> Recording:
    th = Thresholds()
    spectrum = compute_spectrum(samples, rate, correction_db)
    pulses = find_pulses(samples, rate, find_tones(spectrum, th.tone_excess_db), th)
    return Recording(
        spectrum,
        measure_loudness(samples, rate, correction_db),
        tuple(pulses),
    )


def is_unspoiled(recording: Recording, th: Thresholds) -> bool:
    """Steady, but for the regular pulsing of two fans at nearly one speed."""
    pulsing = max((p.depth_db for p in recording.pulses), default=0.0)
    loudness = recording.loudness
    return is_steady(loudness, th) or (
        pulsing > 0 and loudness.spread_db <= pulsing + th.max_spread_db
    )


def choose_background(candidates: Sequence[Recording], th: Thresholds) -> Recording:
    """The quietest unspoiled recording."""
    steady = [c for c in candidates if is_unspoiled(c, th)]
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
    own = {id(s.background): s.background.spectrum for s in steps if s.background}
    backgrounds = [room.spectrum, reference.spectrum, *own.values()]
    constants = constant_frequencies(
        [s.recording.spectrum for s in steps], backgrounds, th
    )
    results = [
        _step_result(s, (s.background or reference).loudness, constants, th)
        for s in steps
    ]
    result = FanResult(name, identifier, results, [], [], [], [], _notes(steps, th))

    has_rpm = any(s.rpm for s in steps)
    # A stalled step has nothing to say about how tones follow speed.
    usable = [i for i, s in enumerate(steps) if s.rpm or not has_rpm]
    if len(usable) < th.min_trend_steps:
        return replace(result, notes=[*result.notes, "Too few speeds to judge hums"])

    spectra = [steps[i].recording.spectrum for i in usable]
    repeats = [r.spectrum if (r := steps[i].repeat) else None for i in usable]
    percents = [steps[i].percent for i in usable]
    rpms = [steps[i].rpm if has_rpm else None for i in usable]
    speeds, series = _follow(
        [results[i].tones for i in usable], percents, rpms, constants, th
    )

    bad = bad_steps(spectra, speeds, series, constants, th)
    fixed = fixed_tones(spectra, repeats, speeds, series, constants, th)
    toned = sum(bool(results[i].tones) for i in usable)
    followed = has_rpm or bool(series) or toned < th.follow_min_steps
    if not followed:
        fixed.clear()
    if not has_rpm:
        # Heard at one speed only, it may as well be the fan's own.
        fixed = [replace(t, confirmed=t.confirmed and len(t.steps) > 1) for t in fixed]
    for tone in fixed:
        if tone.confirmed:
            bad[list(tone.steps)] = True
    return replace(
        result,
        series=series,
        bad=merge_ranges(percents, rpms, bad),
        fixed=[replace(t, steps=tuple(usable[i] for i in t.steps)) for t in fixed],
        unavoidable=_at_most_speeds(steps, backgrounds, constants, th),
        followed=followed,
    )


def _step_result(
    step: Step, reference: Loudness, constants: Sequence[float], th: Thresholds
) -> StepResult:
    loudness = step.recording.loudness
    level, hidden = above_background(loudness.level_db, reference.level_db, th)
    tones = find_tones(step.recording.spectrum, th.tone_excess_db)
    own = without(tones, constants, th)
    return StepResult(
        step.percent,
        step.rpm,
        level,
        loudness.spread_db,
        hidden,
        is_unspoiled(step.recording, th) and step.disturbance is None,
        own,
        [
            p
            for p in step.recording.pulses
            if any(p.freq_hz == t.freq_hz for t in own)
            and not _pulses_with_others(p, constants, th)
        ],
    )


def _pulses_with_others(
    pulse: Pulse, constants: Sequence[float], th: Thresholds
) -> bool:
    """Its partner is as many Hz away as it swells a second. A partner that sounds all
    the time is another fan's, at the one speed where they happen to meet."""
    return any(
        abs(abs(pulse.freq_hz - freq) - pulse.rate_hz) <= th.same_frequency_hz
        for freq in constants
    )


def _notes(steps: Sequence[Step], th: Thresholds) -> list[str]:
    notes: list[str] = []
    disturbed: dict[str, list[str]] = {}
    for step in steps:
        if step.disturbance is not None:
            disturbed.setdefault(step.disturbance, []).append(f"{step.percent:g} %")
    for what, speeds in disturbed.items():
        recordings = "recording" if len(speeds) == 1 else "recordings"
        notes.append(f"{what} during the {recordings} at {in_a_row(speeds)}")
    for step in steps:
        if step.recording.loudness.silent:
            notes.append(f"No signal at {step.percent:g} %: was the microphone muted?")
        elif not is_unspoiled(step.recording, th):
            notes.append(f"The recording at {step.percent:g} % was unsteady")
    return notes


def in_a_row(words: Sequence[str]) -> str:
    """Such as "20 %, 25 % and 30 %"."""
    *others, last = words
    return f"{', '.join(others)} and {last}" if others else last


def _follow(
    tones: Sequence[Sequence[Tone]],
    percents: Sequence[float],
    rpms: Sequence[float | None],
    constants: Sequence[float],
    th: Thresholds,
) -> tuple[Floats, list[Series]]:
    known = [rpm for rpm in rpms if rpm is not None]
    if len(known) < len(rpms):
        return find_series_without_rpm(
            tones, np.array(percents, dtype=np.float64), th, constants
        )
    speeds: Floats = np.array(known, dtype=np.float64) / 60
    return speeds, find_series(
        tones, speeds, th.follow_min_steps, th, constants=constants
    )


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
