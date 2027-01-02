"""Simulated fan recordings. Later tests depend on these exact levels."""

from collections.abc import Mapping, Sequence
from copy import deepcopy
from functools import lru_cache

import numpy as np
from numpy.typing import NDArray

from acousticurve.dsp.arrays import Floats

RATE = 48000


@lru_cache(maxsize=4)
def _slope(n: int) -> Floats:
    return np.sqrt(1 + np.fft.rfftfreq(n, 1 / RATE) / 300)


def _kept(sound: Floats) -> Floats:
    """For many tests, so none may change it."""
    sound.setflags(write=False)
    return sound


def _noise(rng: np.random.Generator, n: int) -> Floats:
    return _kept(np.fft.irfft(np.fft.rfft(rng.normal(size=n)) / _slope(n), n))


@lru_cache(maxsize=4)
def _seconds(n: int) -> Floats:
    return _kept(np.arange(n) / RATE)


@lru_cache(maxsize=24)
def _noises(seed: int, n: int) -> tuple[Floats, Floats, np.random.Generator]:
    """The microphone's own and the fan's, and what draws the rest. They are kept, as
    most of the time goes into them and many recordings have the same seed."""
    rng = np.random.default_rng(seed)
    return _noise(rng, n), _noise(rng, n), rng


def sine(hz: float, t: Floats, phase: float = 0.0) -> NDArray[np.float32]:
    """Three times as fast as with 64 bits. What it is off by is 130 dB below the tone,
    as only the part of a turn that has begun is rounded."""
    turns = hz * t + phase / (2 * np.pi)
    turns -= np.floor(turns)
    return np.sin((2 * np.pi * turns).astype(np.float32))


@lru_cache(maxsize=16)
def _own_tone(hz: float, n: int) -> Floats:
    """One of the microphone's."""
    return _kept(1.5e-4 * np.sin(2 * np.pi * hz * _seconds(n)))


@lru_cache(maxsize=24)
def room_rumble(seed: int, n: int) -> Floats:
    """As every real room has, at pitches below those of fans."""
    noise = np.fft.rfft(np.random.default_rng(seed).normal(size=n))
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    return _kept(np.fft.irfft(noise / (1 + (freqs / 35) ** 4), n) * 4e-2)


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
    n = seconds * RATE
    own_noise, noise, rng = _noises(seed, n)
    rng = deepcopy(rng)
    t = _seconds(n)
    g = (rpm / 1500) ** 2.5
    x: Floats = own_noise * 1e-3 + noise * (2e-2 * g)
    for rev in [rpm / 60] + ([rpm / 60 * second_ratio] if second_fan else []):
        for k, a in ((1, 3e-3), (2, 1e-3), (3, 6e-4)):
            a *= g * 10 ** (bumps.get(k, 0) / 20)
            x += a * sine(rev * blades * k, t, rng.uniform(0, 6))
    for f in (2000, 3000, 6000, 7000):
        x += _own_tone(f, n)
    for f, a in constant:
        x += a * sine(f, t)
    if clicks:
        for p in rng.integers(0, n - 500, 6):
            x[p : p + 400] += rng.normal(size=400) * 0.05
    return x
