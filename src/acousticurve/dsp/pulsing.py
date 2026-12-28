"""Pulsing: a tone that swells and fades because two fans turn at almost one speed."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .arrays import Floats
from .thresholds import Thresholds
from .tones import Tone

_ENVELOPE_RATE = 32
"""Envelope values per second: enough for pulses up to 10 a second."""
_FEWEST_SWELLS = 4
"""Fewer than this in a recording may be a chance drift."""
_FASTEST_HZ = 10.0
_REACH_HZ = 12.0
"""Tones closer than this cannot be told apart by their envelopes."""
_DEEPEST_DB = 40.0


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
