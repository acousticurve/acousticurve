"""Simulated fan recordings. Later tests depend on these exact levels."""

from collections.abc import Mapping, Sequence

import numpy as np

from acousticurve.dsp.arrays import Floats

RATE = 48000


def _noise(rng: np.random.Generator, n: int, amp: float) -> Floats:
    w = np.fft.rfft(rng.normal(size=n))
    f = np.fft.rfftfreq(n, 1 / RATE)
    return np.fft.irfft(w / np.sqrt(1 + f / 300), n) * amp


def room_rumble(seed: int, n: int) -> Floats:
    """As every real room has, at pitches below those of fans."""
    noise = np.fft.rfft(np.random.default_rng(seed).normal(size=n))
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    return np.fft.irfft(noise / (1 + (freqs / 35) ** 4), n) * 4e-2


def fan_audio(
    rpm: float,
    *,
    seed: int,
    blades: int = 9,
    seconds: int = 8,
    bumps: Mapping[int, float] = {},
    second_fan: bool = False,
    second_ratio: float = 1.045,
    constant: Sequence[tuple[float, float]] = (),
    clicks: bool = False,
) -> Floats:
    """One fan's recording.

    bumps: {harmonic: extra dB}; constant: [(hz, amplitude)]
    second_fan: one more on the header, second_ratio times as fast
    """
    rng = np.random.default_rng(seed)
    n = seconds * RATE
    t = np.arange(n) / RATE
    g = (rpm / 1500) ** 2.5
    x = _noise(rng, n, 1e-3) + _noise(rng, n, 2e-2 * g)
    for rev in [rpm / 60] + ([rpm / 60 * second_ratio] if second_fan else []):
        for k, a in ((1, 3e-3), (2, 1e-3), (3, 6e-4)):
            a *= g * 10 ** (bumps.get(k, 0) / 20)
            x += a * np.sin(2 * np.pi * rev * blades * k * t + rng.uniform(0, 6))
    for f, a in [
        (2000, 1.5e-4),
        (3000, 1.5e-4),
        (6000, 1.5e-4),
        (7000, 1.5e-4),
        *constant,
    ]:  # the mic's own tones
        x += a * np.sin(2 * np.pi * f * t)
    if clicks:
        for p in rng.integers(0, n - 500, 6):
            x[p : p + 400] += rng.normal(size=400) * 0.05
    return x
