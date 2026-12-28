"""One fan's recordings in, its loudness and bad speeds out."""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

import numpy as np

from .dsp.arrays import Bools, Floats
from .dsp.badspeeds import BadRange, FixedTone, bad_steps, fixed_tones, merge_ranges
from .dsp.following import Line, find_lines
from .dsp.loudness import Loudness, above_background, is_steady, measure_loudness
from .dsp.pulsing import Pulse, find_pulses
from .dsp.spectrum import Correction, Spectrum, compute_spectrum
from .dsp.thresholds import Thresholds
from .dsp.tones import (
    Series,
    Tone,
    constant_frequencies,
    find_tones,
    same_speeds,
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
    """False when a tone may as well be its usual sound as a hum: without a speed signal
    its tones rise in no clear way, or a faint one is heard only at some speeds."""
    silent: list[float] = field(default_factory=list)
    """Percents at which the fan is known to stand still, so nobody recorded them."""
    alone: bool = True
    """No ticked fan was in the recordings that its sound is compared with."""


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
        raise ValueError("no steady recording of the background noise")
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
    constants, lines = _follow(steps, backgrounds, th)
    results = [
        _step_result(s, (s.background or reference).loudness, constants, th)
        for s in steps
    ]
    result = FanResult(name, identifier, results, [], [], [], [], _notes(steps, th))

    usable = turning(steps)
    has_rpm = any(s.rpm for s in steps)
    if speeds_measured(steps, th) < th.min_trend_steps:
        return replace(
            result, notes=[*result.notes, "Not enough speeds to look for hums"]
        )

    spectra = [steps[i].recording.spectrum for i in usable]
    repeats = [r.spectrum if (r := steps[i].repeat) else None for i in usable]
    percents = [steps[i].percent for i in usable]
    rpms = [steps[i].rpm if has_rpm else None for i in usable]

    bad = bad_steps(spectra, lines, constants, th)
    fixed = fixed_tones(spectra, repeats, lines, constants, th)
    tones = [results[i].tones for i in usable]
    clear = [t for t in fixed if not _may_be_its_own(t, tones, lines, has_rpm, th)]
    followed = len(clear) == len(fixed)
    if not has_rpm:
        known = constant_frequencies([], backgrounds, np.array([]), th)
        toned = sum(
            bool(without(find_tones(s, th.tone_excess_db), known, th)) for s in spectra
        )
        well_followed = any(line.speeds(th) >= th.min_trend_steps for line in lines)
        followed &= well_followed or toned < th.follow_min_steps
        if not lines:
            clear.clear()
    fixed = clear
    for tone in fixed:
        if tone.confirmed:
            bad[list(tone.steps)] = True
    speeds = _rev_per_s(steps, usable)
    return replace(
        result,
        series=[line.series(speeds) for line in lines],
        bad=merge_ranges(percents, rpms, bad),
        fixed=[replace(t, steps=tuple(usable[i] for i in t.steps)) for t in fixed],
        unavoidable=_at_most_speeds(steps, backgrounds, constants, th)
        if followed
        else [],
        followed=followed,
    )


def measured_so_far(
    name: str,
    identifier: str | None,
    steps: Sequence[Step],
    room: Recording,
    reference: Recording,
    silent: Sequence[float] = (),
) -> FanResult:
    """A sweep that did not finish: how loud each speed was, and no verdict."""
    th = Thresholds()
    backgrounds = [room.spectrum, reference.spectrum]
    constants = constant_frequencies([], backgrounds, np.array([]), th)
    results = [
        _step_result(s, (s.background or reference).loudness, constants, th)
        for s in steps
    ]
    notes = _notes(steps, th)
    return FanResult(
        name,
        identifier,
        results,
        [],
        [],
        [],
        [],
        notes,
        followed=False,
        silent=[*silent],
    )


def _may_be_its_own(
    fixed: FixedTone,
    tones: Sequence[Sequence[Tone]],
    lines: Sequence[Line],
    has_rpm: bool,
    th: Thresholds,
) -> bool:
    """Whether a tone heard twice is as likely to be the usual sound of a fan."""
    where = [*fixed.steps]
    if not fixed.confirmed:
        return False
    if not has_rpm and not any(
        np.all(np.isfinite(line.freqs[where])) for line in lines
    ):
        return True
    # A fan's own tone comes out of the room at some speed, but not loudly.
    loudest = max(
        t.excess_db
        for i in where
        for t in tones[i]
        if abs(t.freq_hz - fixed.freq_hz) <= th.same_frequency_hz
    )
    faint = loudest < th.tone_excess_db + th.bad_above_trend_db
    return faint and (not lines or where[-1] == len(tones) - 1)


def turning(steps: Sequence[Step] | Sequence[StepResult]) -> list[int]:
    """Without those where the speed signal shows that the fan stood still."""
    has_rpm = any(s.rpm for s in steps)
    return [i for i, s in enumerate(steps) if s.rpm or not has_rpm]


def speeds_measured(
    steps: Sequence[Step] | Sequence[StepResult], th: Thresholds
) -> int:
    """How many different ones, as far as a speed signal tells."""
    speeds = np.array([steps[i].rpm or np.nan for i in turning(steps)])
    return len(np.unique(same_speeds(speeds, th.same_speed)))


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
            disturbed.setdefault(step.disturbance, []).append(f"{step.percent:g}%")
    for what, speeds in disturbed.items():
        recordings = "recording" if len(speeds) == 1 else "recordings"
        notes.append(f"{what} during the {recordings} at {in_a_row(speeds)}")
    for step in steps:
        if step.recording.loudness.silent:
            notes.append(f"No signal at {step.percent:g}%. Was the microphone muted?")
        elif not is_unspoiled(step.recording, th):
            notes.append(f"The recording at {step.percent:g}% was unsteady")
    return notes


def in_a_row(words: Sequence[str]) -> str:
    """Such as "20%, 25% and 30%"."""
    *others, last = words
    return f"{', '.join(others)} and {last}" if others else last


def _rev_per_s(steps: Sequence[Step], usable: Sequence[int]) -> Floats:
    """Made up where there is no speed signal."""
    return np.array([(steps[i].rpm or 15 * steps[i].percent) / 60 for i in usable])


def _follow(
    steps: Sequence[Step], backgrounds: Sequence[Spectrum], th: Thresholds
) -> tuple[list[float], list[Line]]:
    """The tones that do not move with the fan, and those that do.

    Without a speed signal each needs the other: a tone is constant if the fan's own
    tone moves meanwhile.
    """
    usable = turning(steps)
    has_rpm = any(s.rpm for s in steps)
    spectra = [s.recording.spectrum for s in steps]
    tones = [find_tones(spectra[i], th.tone_excess_db) for i in usable]
    percents: Floats = np.array([steps[i].percent for i in usable], dtype=np.float64)
    rev_per_s = _rev_per_s(steps, usable) if has_rpm else None
    speeds: Floats = np.array(
        [s.rpm if has_rpm else np.nan for s in steps], dtype=np.float64
    )
    known: list[float] = []
    if not has_rpm:
        known = constant_frequencies([], backgrounds, speeds, th)
    while True:
        if has_rpm:
            known = constant_frequencies(spectra, backgrounds, speeds, th)
        lines = find_lines(
            [without(t, known, th) for t in tones], percents, rev_per_s, known, th
        )
        if has_rpm:
            return known, lines
        if lines:
            speeds = lines[0].freqs
        constants = constant_frequencies(spectra, backgrounds, speeds, th)
        if len(constants) <= len(known):
            return known, lines
        known = constants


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
