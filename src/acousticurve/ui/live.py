"""What the microphone hears right now."""

import threading
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property

import numpy as np

from ..dsp.arrays import Bools, Floats
from ..dsp.lasting import LEAST_EXCESS_DB, Lasting, follow, name_loudest, named
from ..dsp.loudness import BlockLevels
from ..dsp.spectrum import Correction, QuickSpectrum, Spectrum
from ..dsp.tones import Tone, find_tones
from .pages import Curve, ToneMark

LOWEST_HZ = 20.0
HIGHEST_HZ = 20000.0

_WINDOW_S = 2
_MOST_TONES = 5
_COLUMNS = 500
"""Points in a drawn curve; a screen shows no more."""
_BOTTOM_DB = -170.0
"""Silence is drawn no lower."""
_QUIETEST_DB = -100.0
"""The empty end of the level bar; the other end is full scale."""
_RECENT_BLOCKS = 3
_TAP_DB = 10.0
_TAP_WITHIN_S = 2.0
"""What rises more slowly than this is no tap."""
_EVERY_S = 0.03
"""About 30 pictures a second. With 10, the curve visibly jumped."""
_UNWATCHED_EVERY_S = 0.1
"""Enough for the level bar."""
_REST = 2
"""Times what a spectrum took: on a slow PC they take a third of a core at most."""
_TONES_EVERY_S = 0.3
"""The curve moves all the time, but names have to stay long enough to be read."""
_BESIDE = 0.003
"""So far from a tone, as a part of the chart, the curve still has its peak."""


class Outline:
    """A spectrum in few enough points to draw: the highest of each narrow band."""

    def __init__(self, freqs: Floats) -> None:
        first = int(np.searchsorted(freqs, LOWEST_HZ))
        self._heard = slice(first, int(np.searchsorted(freqs, HIGHEST_HZ, "right")))
        heard = freqs[self._heard]
        column = np.minimum((_across(heard) * _COLUMNS).astype(np.int64), _COLUMNS - 1)
        self._starts = np.flatnonzero(np.diff(column, prepend=-1))
        sizes = np.diff(self._starts, append=len(heard))
        self.freqs: Floats = np.add.reduceat(heard, self._starts) / sizes
        self.across: Floats = _across(self.freqs)

    def tops(self, level_db: Floats) -> Floats:
        return np.maximum.reduceat(level_db[self._heard], self._starts)

    def curve(self, tops_db: Floats, limits: tuple[float, float]) -> Curve:
        low, high = limits
        return Curve(self.across, np.clip((high - tops_db) / (high - low), 0, 1))


def _across(freqs: Floats) -> Floats:
    across: Floats = np.log(freqs / LOWEST_HZ) / np.log(HIGHEST_HZ / LOWEST_HZ)
    return across


@dataclass(frozen=True, eq=False)
class LiveSnapshot:
    spectrum: Spectrum
    outline: Outline
    peak_hold_db: Floats
    level_db: float
    """The loudest tenth of the last 0.3 s, so that a tap on the desk shows."""
    silent: bool
    """No signal at all: muted, not quiet."""
    clipped: bool


class LiveView:
    """The last two seconds of sound. add and snapshot may be on different threads."""

    def __init__(self, rate: int, correction_db: Correction | None = None) -> None:
        self._rate = rate
        self._spectrum = QuickSpectrum(rate, correction_db)
        self._outline: Outline | None = None
        self._levels = BlockLevels(rate, correction_db)
        self._lock = threading.Lock()
        self._buffer: Floats = np.zeros(_WINDOW_S * rate)
        self._next = 0
        self._received = 0
        self._clipped_until = 0
        self._peaks: Floats | None = None

    def add(self, samples: Floats, clipped: bool) -> None:
        size = len(self._buffer)
        kept = samples[-size:]
        with self._lock:
            self._received += len(samples)
            if clipped:
                self._clipped_until = self._received + self._rate
            first = kept[: size - self._next]
            self._buffer[self._next : self._next + len(first)] = first
            rest = kept[len(first) :]
            self._buffer[: len(rest)] = rest
            self._next = (self._next + len(kept)) % size

    @property
    def is_full(self) -> bool:
        """Two seconds have arrived."""
        with self._lock:
            return self._received >= len(self._buffer)

    def latest(self, seconds: float) -> Floats:
        """The end of what arrived. Silence where that is less."""
        with self._lock:
            return np.roll(self._buffer, -self._next)[-int(seconds * self._rate) :]

    def snapshot(self) -> LiveSnapshot | None:
        """None until two seconds have arrived."""
        with self._lock:
            if self._received < len(self._buffer):
                return None
            samples = np.roll(self._buffer, -self._next)
            clipped = self._received < self._clipped_until
        spectrum = self._spectrum.compute(samples)
        if self._outline is None:
            self._outline = Outline(spectrum.freqs)
        recent = samples[-_RECENT_BLOCKS * self._levels.size :]
        level = float(np.max(self._levels.measure(recent)))
        with self._lock:
            held = self._peaks
            peaks = (
                spectrum.level_db
                if held is None
                else np.maximum(held, spectrum.level_db)
            )
            self._peaks = peaks
        return LiveSnapshot(
            spectrum, self._outline, peaks, level, not np.any(samples), clipped
        )

    def reset_peaks(self) -> None:
        with self._lock:
            self._peaks = None


class LevelMeter:
    """What the level did since the microphone started."""

    def __init__(self) -> None:
        self.highest_db: float | None = None
        self.tapped = False
        """The level jumped at least once, so the microphone hears."""
        self._recent: deque[tuple[float, float]] = deque()

    def add(self, level_db: float, at: float) -> None:
        """at: in seconds, of any clock."""
        self._recent.append((at, level_db))
        while self._recent[0][0] <= at - _TAP_WITHIN_S:
            self._recent.popleft()
        self.tapped |= level_db - min(level for _, level in self._recent) >= _TAP_DB
        highest = self.highest_db
        self.highest_db = level_db if highest is None else max(level_db, highest)


@dataclass(frozen=True, eq=False)
class LiveFrame:
    """A snapshot, and its curves ready to draw."""

    snapshot: LiveSnapshot
    now: Curve
    peaks: Curve
    limits: tuple[float, float]
    heard: tuple[Lasting, ...]
    """All tones of the last looks, also those that may be chance."""
    at: float
    tones_at: float
    """When they were looked for."""
    recorded: tuple[Curve, ...] = ()
    """Of earlier recordings, on the same axis."""

    @cached_property
    def tones(self) -> tuple[Tone, ...]:
        """The strongest of those that last, loudest first."""
        return named(self.heard)

    @property
    def lasting(self) -> tuple[Tone, ...]:
        return tuple(one.tone for one in self.heard if one.lasts)

    def marks(self) -> tuple[ToneMark, ...]:
        return tuple(
            self._mark(tone, f"{'' if i else 'Tone at '}{tone.freq_hz:,.0f} Hz")
            for i, tone in enumerate(self.tones)
        )

    def _mark(self, tone: Tone, text: str) -> ToneMark:
        across = float(_across(np.array(tone.freq_hz)))
        beside = abs(self.now.across - across) < _BESIDE
        down = np.min(self.now.down, where=beside, initial=1.0)
        return ToneMark(across, float(down), text)


def pause_after(took_s: float, *, watched: bool) -> float:
    """Until the next spectrum, when the last one took this long."""
    every_s = _EVERY_S if watched else _UNWATCHED_EVERY_S
    return max(every_s - took_s, _REST * took_s)


def make_frame(
    snapshot: LiveSnapshot,
    earlier: LiveFrame | None,
    at: float,
    recorded: Sequence[Spectrum] = (),
) -> LiveFrame:
    """The axis only grows from the earlier frame's, so that it does not jump about.

    at: in seconds, of any clock. recorded: to draw with it.
    """
    if earlier is not None and at - earlier.tones_at < _TONES_EVERY_S:
        tones, tones_at = earlier.heard, earlier.tones_at
    else:
        known = () if earlier is None else earlier.heard
        found = find_tones(snapshot.spectrum, LEAST_EXCESS_DB)
        tones, tones_at = name_loudest(follow(known, found, at), _MOST_TONES), at
    outline = snapshot.outline
    now = outline.tops(snapshot.spectrum.level_db)
    peaks = outline.tops(snapshot.peak_hold_db)
    low, high = axis_range(outline.freqs, np.maximum(now, _BOTTOM_DB))
    high = max(high, axis_range(outline.freqs, np.maximum(peaks, _BOTTOM_DB))[1])
    if earlier is not None:
        low = min(low, earlier.limits[0])
        high = max(high, earlier.limits[1])
    before = [outline.tops(np.maximum(s.level_db, _BOTTOM_DB)) for s in recorded]
    for tops in before:
        lowest, highest = axis_range(outline.freqs, tops)
        low, high = min(low, lowest), max(high, highest)
    return LiveFrame(
        snapshot,
        outline.curve(now, (low, high)),
        outline.curve(peaks, (low, high)),
        (low, high),
        tones,
        at,
        tones_at,
        tuple(outline.curve(tops, (low, high)) for tops in before),
    )


def axis_range(freqs: Floats, level_db: Floats) -> tuple[float, float]:
    """Round limits around a curve, without the depths at either end of hearing."""
    middle: Bools = (freqs >= 100) & (freqs <= 10000)
    low = np.floor(np.min(level_db[middle]) / 10) * 10
    high = np.ceil(np.max(level_db) / 10) * 10
    return float(low), float(high + 10)


def level_fraction(level_db: float) -> float:
    """How far to fill the level bar, from 0 to 1."""
    return min(max(1 - level_db / _QUIETEST_DB, 0.0), 1.0)
