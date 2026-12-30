"""Pulsing: a tone that swells and fades because two fans turn at almost one speed."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .arrays import Floats
from .audible import critical_band_hz, is_audible, level_range_db
from .spectrum import compute_spectrum
from .thresholds import Thresholds
from .tones import Tone
from .weighting import a_weighting_db

_ENVELOPE_RATE = 32
"""Envelope values per second: enough for pulses up to 10 a second."""
_FEWEST_SWELLS = 4
"""Fewer than this in a recording may be a chance drift."""
_FASTEST_HZ = 10.0
_REACH_HZ = 12.0
"""Tones closer than this cannot be told apart by their envelopes."""
_STRAYS_HZ = 0.6
_DEEPEST_DB = 40.0
_ENVELOPE_BAND_HZ = 1.5 * _ENVELOPE_RATE / 3
"""How much noise the envelope lets through, as wide a band of it."""


@dataclass(frozen=True)
class Pulse:
    freq_hz: float
    rate_hz: float
    """Swells a second: blade count times the difference in turns a second."""
    depth_db: float
    """From the quietest to the loudest moment."""


def find_pulses(
    samples: Floats, rate: int, tones: Sequence[Tone], th: Thresholds
) -> list[Pulse]:
    """The pulses of these tones, each credited to the loudest tone around it."""
    loudest = [
        t
        for t in tones
        if not any(
            other.level_db > t.level_db and abs(other.freq_hz - t.freq_hz) <= _REACH_HZ
            for other in tones
        )
    ]
    pulses = [find_pulse(samples, rate, t.freq_hz, th) for t in loudest]
    return [p for p in pulses if p is not None]


def find_pulse(
    samples: Floats, rate: int, freq_hz: float, th: Thresholds
) -> Pulse | None:
    envelope = _envelope(samples, rate, freq_hz)
    mean = float(np.mean(envelope))
    if mean <= 0:
        return None
    # The envelope of two equal tones is |cos|, so its regular part has multiples too.
    size = 8 * len(envelope)
    window = np.hanning(len(envelope))
    power = np.abs(np.fft.rfft((envelope - mean) * window, size)) ** 2
    freqs = np.fft.rfftfreq(size, 1 / _ENVELOPE_RATE)
    pulse_hz = float(freqs[np.argmax(power)])
    slowest = _FEWEST_SWELLS * _ENVELOPE_RATE / len(envelope)
    if not slowest <= pulse_hz <= _FASTEST_HZ:
        return None
    width = 2 * _ENVELOPE_RATE / len(envelope)
    regular = np.zeros(len(freqs), dtype=np.bool_)
    for multiple in (1, 2, 3):
        regular |= np.abs(freqs - multiple * pulse_hz) <= width
    total = float(np.sum(power))
    if total <= 0 or float(np.sum(power[regular])) / total < th.pulse_share:
        return None
    quiet, loud = np.percentile(envelope, [5, 95])
    depth = min(
        _DEEPEST_DB, 20 * float(np.log10(loud / max(float(quiet), 1e-12 + loud / 100)))
    )
    if depth < th.min_pulse_depth_db:
        return None
    return Pulse(freq_hz, pulse_hz, depth)


def _envelope(samples: Floats, rate: int, freq_hz: float) -> Floats:
    """The strength over time of what sounds within about 15 Hz of a frequency."""
    # A Hann-shaped average, because a plain one lets loud tones far away through.
    weights = np.hanning(3 * rate // _ENVELOPE_RATE)
    weights /= np.sum(weights)
    turn = 2 * np.pi * freq_hz * np.arange(len(weights)) / rate
    pieces = sliding_window_view(samples, len(weights))[:: rate // _ENVELOPE_RATE]
    envelope: Floats = np.hypot(
        pieces @ (weights * np.cos(turn)), pieces @ (weights * np.sin(turn))
    )
    return envelope


@dataclass(frozen=True)
class Swelling:
    """What two tones do together."""

    rate_hz: float
    depth_db: float
    """From the quietest to the loudest moment, as the ear gets it: with the noise in
    the critical band."""
    regular: float
    """How many times stronger than what noise alone does at a rate."""
    audible: bool
    """Whether the louder tone is."""


def find_swelling(
    samples: Floats, rate: int, freq_hz: float, slowest_hz: float, fastest_hz: float
) -> Swelling | None:
    """The clearest swelling around a frequency, in a range of swells a second. None if
    the recording is too short for the range.

    Unlike find_pulse it is told what to look for, so it can find it in more noise.
    """
    # The power of two tones together is a plain sine, without multiples.
    power = _envelope(samples, rate, freq_hz) ** 2
    count, mean = len(power), float(np.mean(power))
    window = np.hanning(count)
    size = 8 * count
    found = np.abs(np.fft.rfft((power - mean) * window, size)) ** 2
    found *= 2 / (size * np.sum(window**2))
    rates = np.fft.rfftfreq(size, 1 / _ENVELOPE_RATE)
    width = 2 * _ENVELOPE_RATE / count
    slowest_hz = max(slowest_hz, _FEWEST_SWELLS * _ENVELOPE_RATE / count)
    looked_at = (rates >= slowest_hz) & (rates <= fastest_hz)
    if mean <= 0 or not np.any(looked_at):
        return None
    # A cough or a drift is strongest at the slowest rates and has no peak of its own.
    peaks = np.zeros(len(found), dtype=np.bool_)
    peaks[1:-1] = (found[1:-1] >= found[:-2]) & (found[1:-1] >= found[2:])
    if not np.any(looked_at & peaks):
        return Swelling(slowest_hz, 0.0, 0.0, audible=False)
    rate_hz = float(rates[np.argmax(np.where(looked_at & peaks, found, 0.0))])
    regular = np.abs(rates - rate_hz) <= width
    others = (rates > width) & (rates < _REACH_HZ) & (abs(rates - rate_hz) > 2 * width)
    # The median of noise is ln 2 times its mean.
    noise = float(np.median(found[others])) / math.log(2) * np.count_nonzero(regular)
    strength = float(np.sum(found[regular]))
    # Fans stray from their speeds a little, so some of the swell is at rates beside it.
    beside = (np.abs(rates - rate_hz) <= max(_STRAYS_HZ, width)) & (rates > width)
    more = float(np.sum(found[beside])) - noise * (
        np.count_nonzero(beside) / np.count_nonzero(regular)
    )
    # A sine shows as a quarter of its square in the envelope's, that is half its power.
    swing = 2 * math.sqrt(2 * max(strength - noise, more, 0.0))
    around = _noise_per_hz(samples, rate, freq_hz)
    tones = max(2 * mean - around * _ENVELOPE_BAND_HZ, swing)
    louder = (tones + math.sqrt(tones**2 - swing**2)) / 2
    band = around * critical_band_hz(freq_hz)
    return Swelling(
        rate_hz,
        level_range_db(tones + band, swing),
        strength / max(noise, 1e-30),
        audible=is_audible(louder, band, freq_hz),
    )


def _noise_per_hz(samples: Floats, rate: int, freq_hz: float) -> float:
    """Beneath the tones, without the weighting for loudness."""
    spectrum = compute_spectrum(samples, rate)
    near = int(np.argmin(np.abs(spectrum.freqs - freq_hz)))
    weighting = float(a_weighting_db(spectrum.freqs[near : near + 1])[0])
    return float(10 ** ((spectrum.floor_db[near] - weighting) / 10))
