"""Pulsing: a tone that swells and fades because two fans turn at almost one speed."""

from dataclasses import dataclass

import numpy as np

from .arrays import Floats
from .thresholds import Thresholds

_ENVELOPE_RATE = 32
"""Envelope values per second: enough for pulses up to 10 a second."""
_FEWEST_SWELLS = 4
"""Fewer than this in a recording may be a chance drift."""
_FASTEST_HZ = 10.0
_DEEPEST_DB = 40.0


@dataclass(frozen=True)
class Pulse:
    freq_hz: float
    rate_hz: float
    """Swells a second: blade count times the difference in turns a second."""
    depth_db: float
    """From the quietest to the loudest moment."""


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
    time = np.arange(len(samples)) / rate
    shifted = samples * np.exp(-2j * np.pi * freq_hz * time)
    size = rate // _ENVELOPE_RATE
    count = len(shifted) // size
    blocks = shifted[: count * size].reshape(count, size)
    envelope: Floats = np.abs(blocks.mean(axis=1))
    return envelope
