"""Simulated places for a microphone: fans, a room, air on the microphone, people.

The levels of the fans and of the room are those of real recordings, from their averaged
spectra. The moving air is made up: a broad rumble that falls off above its corner and
whose strength follows gusts.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import cache, lru_cache
from pathlib import Path

import numpy as np
from synth import sine

from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.spectrum import Spectrum
from acousticurve.dsp.tones import find_tones
from acousticurve.dsp.weighting import a_weighting_db
from acousticurve.measure.model import MicrophoneKind

RATE = 48000
SECONDS = 8
DATA = Path(__file__).parent / "data" / "owner-2026-11-11.npz"

type Density = Callable[[Floats], Floats]
"""Power in dB per Hz, relative to full scale, at each frequency."""


@dataclass(frozen=True)
class Mic:
    kind: MicrophoneKind
    lowest_hz: float
    """Weaker below this, by 6 dB an octave for each order."""
    order: int
    highest_hz: float
    hiss_db: float
    """Its own, per Hz."""

    @property
    def hears_lowest(self) -> bool:
        return self.lowest_hz * self.order <= 60


MICS = (
    Mic("measurement", 5, 1, 20000, -133),
    Mic("desk", 20, 1, 18000, -130),
    Mic("webcam", 100, 2, 12000, -124),
    Mic("headset", 150, 3, 7500, -122),
)
MEASUREMENT, DESK, WEBCAM, HEADSET = MICS


@dataclass(frozen=True)
class Air:
    rumble_db: float
    """Per Hz at the lowest pitches. The quiet room has about -97 there."""
    gusts_db: float = 5.0
    """How far its strength strays, as a standard deviation."""
    corner_hz: float = 40.0
    slope: float = 2.2


@dataclass(frozen=True)
class Place:
    fans: Sequence[str] = ("exhaust", "front_intake", "cpu", "bottom_intakes")
    nearer_db: float = 0.0
    """How much louder the fans are than where the real recordings were made."""
    air: Air | None = None
    conditioner_db: float | None = None
    """Per Hz at 100 Hz, in both recordings."""
    conditioner_stops: bool = False
    """It runs only while the fans are at full speed."""
    talking: bool = False
    bumps: int = 0
    big_fan: bool = False
    """One that turns slowly, with a strong tone at 62 Hz."""
    volume: float = 0.0
    """How much of every change the microphone's automatic volume takes back."""
    gain: float = 1.0

    def louder(self, gain: float) -> Place:
        return replace(self, gain=gain)


@dataclass(frozen=True, eq=False)
class _Real:
    freqs: Floats
    room: Floats
    """Per Hz, without A-weighting, as all of these."""
    fans: dict[str, Floats]
    tones: dict[str, tuple[tuple[float, float], ...]]
    """Frequency and amplitude."""


@cache
def _real(percent: float = 100) -> _Real:
    with np.load(DATA) as data:
        freqs: Floats = data["freqs"].astype(np.float64)
        levels: Floats = data["level_db"].astype(np.float64)
        groups = [str(g) for g in data["group"].tolist()]
        percents: list[float] = data["percent"].tolist()
        spreads: list[float] = data["spread_db"].tolist()
    weighting = a_weighting_db(freqs)
    steady = [i for i, g in enumerate(groups) if g == "baseline" and spreads[i] <= 5]
    room = Spectrum(freqs, np.mean(levels[steady], axis=0)).floor_db - weighting
    fans: dict[str, Floats] = {}
    tones: dict[str, tuple[tuple[float, float], ...]] = {}
    for i, group in enumerate(groups):
        if percents[i] != percent:
            continue
        spectrum = Spectrum(freqs, levels[i])
        added = 10 ** ((spectrum.floor_db - weighting) / 10) - 10 ** (room / 10)
        fans[group] = 10 * np.log10(np.maximum(added, 1e-15))
        width = 1.5 * float(freqs[1])
        tones[group] = tuple(
            (
                t.freq_hz,
                float(np.sqrt(2 * width * 10 ** (_plain(t.level_db, t.freq_hz) / 10))),
            )
            for t in find_tones(spectrum, 8.0)
            if min(t.freq_hz % 1000, -t.freq_hz % 1000) > 3
        )
    fans["hum-free"], tones["hum-free"] = fans["exhaust"], ()
    return _Real(freqs, room, fans, tones)


def _plain(level_db: float, freq_hz: float) -> float:
    return level_db - float(a_weighting_db(np.array([freq_hz]))[0])


def _sizes(density: Density, n: int) -> Floats:
    """Of the parts of a noise with this density."""
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    return np.sqrt(10 ** (density(np.maximum(freqs, 1.0)) / 10) * RATE * n / 4)


@lru_cache(maxsize=16)
def _real_sizes(fan: str, n: int, percent: float = 100) -> Floats:
    """Without the name of a fan, those of the room."""
    real = _real(percent)
    levels = real.fans[fan] if fan else real.room
    return _sizes(lambda f: np.interp(f, real.freqs[4:], levels[4:]), n)


@lru_cache(maxsize=16)
def _hiss_sizes(mic: Mic, n: int) -> Floats:
    return _sizes(lambda f: np.full_like(f, mic.hiss_db), n)


def _noise(size: Floats, rng: np.random.Generator, n: int) -> Floats:
    parts = size * (rng.normal(size=len(size)) + 1j * rng.normal(size=len(size)))
    parts[0] = 0
    return np.fft.irfft(parts, n)


def _slow(rng: np.random.Generator, n: int, fastest_hz: float) -> Floats:
    """A smooth random course with a standard deviation of 1."""
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    parts = (rng.normal(size=len(freqs)) + 1j * rng.normal(size=len(freqs))) / (
        1 + (freqs / fastest_hz) ** 2
    )
    parts[0] = 0
    course = np.fft.irfft(parts, n)
    return course / np.std(course)


def moving_air(air: Air, rng: np.random.Generator, n: int) -> Floats:
    def density(f: Floats) -> Floats:
        fall = 5 * air.slope * np.log10(1 + (f / air.corner_hz) ** 2)
        return air.rumble_db - fall

    return _noise(_sizes(density, n), rng, n) * 10 ** (
        air.gusts_db * _slow(rng, n, 2.0) / 20
    )


def _conditioner(level_db: float, rng: np.random.Generator, n: int) -> Floats:
    t = np.arange(n) / RATE
    sizes = _sizes(lambda f: level_db - 6 * np.log2(np.maximum(f, 30) / 100), n)
    sound = _noise(sizes, rng, n)
    for hz in (50, 100, 200):
        sound += 6 * 10 ** (level_db / 20) * np.sin(2 * np.pi * hz * t)
    return sound


def _talk(rng: np.random.Generator, n: int) -> Floats:
    t = np.arange(n) / RATE
    pitch = 130 * (1 + 0.1 * _slow(rng, n, 1.5))
    phase = 2 * np.pi * np.cumsum(pitch) / RATE
    voice: Floats = np.zeros(n)
    for k in range(1, 25):
        strength = 1 / (1 + (k * 130 / 700) ** 2)
        voice += strength * np.sin(k * phase + rng.uniform(0, 6))
    syllables = np.clip(np.sin(2 * np.pi * 3.5 * t + _slow(rng, n, 1.0)), 0, None)
    pauses = _slow(rng, n, 0.7) > -0.3
    return 3e-3 * voice * syllables * pauses


def _bumped(rng: np.random.Generator, n: int, count: int) -> Floats:
    sound: Floats = np.zeros(n)
    t = np.arange(RATE // 4) / RATE
    for start in rng.integers(0, n - len(t), count).tolist():
        hz = rng.uniform(25, 90)
        sound[start : start + len(t)] += (
            0.05 * np.exp(-t / 0.04) * np.sin(2 * np.pi * hz * t)
        )
    return sound


@lru_cache(maxsize=8)
def _gain(mic: Mic, n: int) -> Floats:
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    ratio = freqs / mic.lowest_hz
    gain = (ratio / np.sqrt(1 + ratio**2)) ** mic.order
    return gain / np.sqrt(1 + (freqs / mic.highest_hz) ** 80)


def _through(mic: Mic, sound: Floats, rng: np.random.Generator) -> Floats:
    """As the microphone hands it on."""
    n = len(sound)
    heard = np.fft.irfft(np.fft.rfft(sound) * _gain(mic, n), n)
    return heard + _noise(_hiss_sizes(mic, n), rng, n)


def recordings(
    place: Place, mic: Mic, seed: int, seconds: float = SECONDS
) -> tuple[Floats, Floats]:
    """The room with the fans stopped, and the fans at full speed."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    real = _real()
    t = np.arange(n) / RATE
    room, full = (_noise(_real_sizes("", n), rng, n) for _ in range(2))
    for fan in place.fans:
        gain = 10 ** (place.nearer_db / 20)
        full += gain * _noise(_real_sizes(fan, n), rng, n)
        for hz, size in real.tones[fan]:
            full += gain * size * sine(hz, t, rng.uniform(0, 6))
    if place.big_fan:
        full += 4e-3 * np.sin(2 * np.pi * 62 * t)
        full += 1e-3 * np.sin(2 * np.pi * 124 * t)
    if place.air is not None:
        full += moving_air(place.air, rng, n)
    if place.conditioner_db is not None:
        full += _conditioner(place.conditioner_db, rng, n)
        if not place.conditioner_stops:
            room += _conditioner(place.conditioner_db, rng, n)
    if place.talking:
        room += _talk(rng, n)
        full += _talk(rng, n)
    if place.bumps:
        room += _bumped(rng, n, place.bumps)
        full += _bumped(rng, n, place.bumps)
    room, full = (_through(mic, x, rng) for x in (room, full))
    change = float(np.std(room) / np.std(full))
    full *= change**place.volume
    return room * place.gain, full * place.gain


def running(
    place: Place, mic: Mic, seed: int, seconds: float, percent: float = 100
) -> Floats:
    """The fans at this speed. Of the real recordings, there are 25, 40, 55, 75 and
    100%."""
    rng = np.random.default_rng(seed)
    return _through(mic, _running(place, rng, int(seconds * RATE), percent), rng)


def _running(
    place: Place, rng: np.random.Generator, n: int, percent: float = 100
) -> Floats:
    real = _real(percent)
    t = np.arange(n) / RATE
    gain = 10 ** (place.nearer_db / 20)
    sound = _noise(_real_sizes("", n), rng, n)
    for fan in place.fans:
        sound += gain * _noise(_real_sizes(fan, n, percent), rng, n)
        for hz, size in real.tones[fan]:
            sound += gain * size * sine(hz, t, rng.uniform(0, 6))
    if place.air is not None:
        weaker_db = 60 * float(np.log10(percent / 100))
        air = replace(place.air, rumble_db=place.air.rumble_db + weaker_db)
        sound += moving_air(air, rng, n)
    if place.conditioner_db is not None:
        sound += _conditioner(place.conditioner_db, rng, n)
    if place.talking:
        sound += _talk(rng, n)
    if place.bumps:
        sound += _bumped(rng, n, place.bumps)
    return sound


def carried(
    places: tuple[Place, Place],
    mic: Mic,
    seed: int,
    seconds: float,
    at_s: float,
    *,
    takes_s: float = 1.5,
    quietly: bool = False,
) -> Floats:
    """The microphone is moved from one place to the other, at full speed. quietly: no
    hand is heard on it."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    there = np.clip((np.arange(n) / RATE - at_s) / takes_s, 0, 1)
    before, after = (_running(place, rng, n) for place in places)
    sound = before * np.sqrt(1 - there) + after * np.sqrt(there)
    if not quietly:
        first, size = int(at_s * RATE), int(takes_s * RATE)
        sound[first : first + size] += _bumped(rng, size, 4)
        sound[first : first + size] += 3e-3 * rng.normal(size=size)
    return _through(mic, sound, rng)


def with_voice(
    place: Place, mic: Mic, seed: int, seconds: float, from_s: float, to_s: float
) -> Floats:
    """Somebody beside the microphone says something, louder than in talking."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    voice = 3 * _talk(rng, n) * ((t >= from_s) & (t < to_s))
    return _through(mic, _running(place, rng, n) + voice, rng)


def with_door(place: Place, mic: Mic, seed: int, seconds: float, at_s: float) -> Floats:
    rng = np.random.default_rng(seed)
    sound = _running(place, rng, int(seconds * RATE))
    t = np.arange(int(0.6 * RATE)) / RATE
    bang = 0.1 * np.exp(-t / 0.15) * np.sin(2 * np.pi * 55 * t)
    bang += 0.02 * rng.normal(size=len(t)) * np.exp(-t / 0.08)
    first = int(at_s * RATE)
    sound[first : first + len(t)] += bang
    return _through(mic, sound, rng)


def warming(
    place: Place, mic: Mic, seed: int, seconds: float, louder_db: float
) -> Floats:
    """Everything gets louder little by little."""
    sound = running(place, mic, seed, seconds)
    return sound * 10 ** (np.linspace(0, louder_db, len(sound)) / 20)


def suppressed(
    sound: Floats, depth_db: float, fades_s: float, since_s: float = 0.0
) -> Floats:
    """By the noise suppression of a headset, which began since_s before: a steady sound
    fades with this time constant."""
    t = since_s + np.arange(len(sound)) / RATE
    return sound * 10 ** (-depth_db * (1 - np.exp(-t / fades_s)) / 20)
