"""Simulated sweeps of one fan, and shorthand for analysing them."""

from collections.abc import Mapping, Sequence
from functools import cache

import numpy as np
from synth import RATE, fan_audio

from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.following import Line, find_lines
from acousticurve.dsp.spectrum import Spectrum, compute_spectrum
from acousticurve.dsp.thresholds import Thresholds
from acousticurve.dsp.tones import Tone, constant_frequencies, find_tones, without

_FREQS: Floats = np.arange(16385) * RATE / 32768
"""Of a real spectrum."""
TH = Thresholds()
PERCENTS: Floats = np.arange(10.0, 101.0, 5.0)
REV_PER_S: Floats = PERCENTS * 15 / 60
"""The simulated fan does 1500 rpm at 100%."""


def drawn(tones: Mapping[float, float]) -> Spectrum:
    """Without any noise. tones: {Hz: dB above everything else}."""
    level_db = np.full(len(_FREQS), -90.0)
    for freq, above_db in tones.items():
        level_db[np.argmin(abs(_FREQS - freq))] += above_db
    return Spectrum(_FREQS, level_db)


@cache
def background() -> Spectrum:
    return compute_spectrum(fan_audio(2, seed=99), RATE)


@cache
def _spectrum(
    rpm: float,
    seed: int,
    bumps: tuple[tuple[int, float], ...],
    constant: tuple[tuple[float, float], ...],
    second_fan: bool,
    clicks: bool,
) -> Spectrum:
    audio = fan_audio(
        rpm,
        seed=seed,
        bumps=dict(bumps),
        constant=constant,
        second_fan=second_fan,
        clicks=clicks,
    )
    return compute_spectrum(audio, RATE)


def sweep(
    bumps: Mapping[float, Mapping[int, float]] | None = None,
    *,
    offset: float = 0,
    second_fan: bool = False,
    constant: Sequence[tuple[float, float]] = (),
    clicks: bool = False,
) -> list[Spectrum]:
    """bumps: {percent: {harmonic: extra dB}}; offset: percent added to the speed."""
    return [
        _spectrum(
            (percent + offset) * 15,
            i,
            tuple((bumps or {}).get(percent, {}).items()),
            tuple(constant),
            second_fan,
            clicks,
        )
        for i, percent in enumerate(PERCENTS.tolist())
    ]


def tones_of(specs: Sequence[Spectrum]) -> list[list[Tone]]:
    constants = constants_of(specs)
    return [without(find_tones(s, TH.tone_excess_db), constants, TH) for s in specs]


def constants_of(specs: Sequence[Spectrum]) -> list[float]:
    return constant_frequencies(specs, [background()], REV_PER_S, TH)


def lines_of(specs: Sequence[Spectrum]) -> list[Line]:
    return find_lines(tones_of(specs), PERCENTS, REV_PER_S, constants_of(specs), TH)
