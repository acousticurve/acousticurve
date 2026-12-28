"""Simulated fan recordings. Later tests depend on these exact levels."""

import numpy as np

RATE = 48000


def _noise(rng, n, amp):
    w = np.fft.rfft(rng.normal(size=n))
    f = np.fft.rfftfreq(n, 1 / RATE)
    return np.fft.irfft(w / np.sqrt(1 + f / 300), n) * amp


def fan_audio(rpm, *, seed, blades=9, seconds=8, bumps={}, second_fan=False, constant=(), clicks=False):
    """bumps: {harmonic: extra dB}; constant: [(hz, amplitude)]; second_fan runs 4.5 % faster."""
    rng = np.random.default_rng(seed)
    n = seconds * RATE
    t = np.arange(n) / RATE
    g = (rpm / 1500) ** 2.5
    x = _noise(rng, n, 1e-3) + _noise(rng, n, 2e-2 * g)
    for rev in [rpm / 60] + ([rpm / 60 * 1.045] if second_fan else []):
        for k, a in ((1, 3e-3), (2, 1e-3), (3, 6e-4)):
            a *= g * 10 ** (bumps.get(k, 0) / 20)
            x += a * np.sin(2 * np.pi * rev * blades * k * t + rng.uniform(0, 6))
    for f, a in [(2000, 1.5e-4), (3000, 1.5e-4), (6000, 1.5e-4), (7000, 1.5e-4), *constant]:  # the mic's own tones
        x += a * np.sin(2 * np.pi * f * t)
    if clicks:
        for p in rng.integers(0, n - 500, 6):
            x[p : p + 400] += rng.normal(size=400) * 0.05
    return x
