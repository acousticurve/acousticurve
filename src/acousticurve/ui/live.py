"""What the microphone hears right now."""

import threading
from collections import deque
from dataclasses import dataclass

import numpy as np

from ..dsp.arrays import Bools, Floats
from ..dsp.loudness import measure_loudness
from ..dsp.spectrum import Correction, Spectrum, compute_spectrum
from ..dsp.tones import Tone, find_tones

LOWEST_HZ = 20.0
HIGHEST_HZ = 20000.0

_WINDOW_S = 2
_MOST_TONES = 5
_TONE_EXCESS_DB = 10.0
"""More than a sound test asks for: two seconds average out less of the noise."""
_COLUMNS = 500
"""Points in a drawn curve; a screen shows no more."""
_BOTTOM_DB = -170.0
"""Silence is drawn no lower."""
_QUIETEST_DB = -100.0
"""The empty end of the level bar; the other end is full scale."""
_RECENT_BLOCKS = 3
_BLOCKS_PER_S = 10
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


@dataclass(frozen=True, eq=False)
class LiveSnapshot:
    spectrum: Spectrum
    peak_hold_db: Floats
    level_db: float
    """The loudest tenth of the last 0.3 s, so that a tap on the desk shows."""
    silent: bool
    """No signal at all: muted, not quiet."""
    clipped: bool
    tones: tuple[Tone, ...]
    """The strongest, loudest first. One moment cannot tell a fan's from others."""


class LiveView:
    """The last two seconds of sound. add and snapshot may be on different threads."""

    def __init__(self, rate: int, correction_db: Correction | None = None) -> None:
        self._rate = rate
        self._correction_db = correction_db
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

    def snapshot(self) -> LiveSnapshot | None:
        """None until two seconds have arrived."""
        with self._lock:
            if self._received < len(self._buffer):
                return None
            samples = np.roll(self._buffer, -self._next)
            clipped = self._received < self._clipped_until
        spectrum = compute_spectrum(samples, self._rate, self._correction_db)
        size = self._rate // _BLOCKS_PER_S
        level = max(
            measure_loudness(block, self._rate, self._correction_db).level_db
            for block in samples[-_RECENT_BLOCKS * size :].reshape(-1, size)
        )
        with self._lock:
            held = self._peaks
            peaks = (
                spectrum.level_db
                if held is None
                else np.maximum(held, spectrum.level_db)
            )
            self._peaks = peaks
        tones = find_tones(spectrum, _TONE_EXCESS_DB)
        tones.sort(key=lambda t: t.level_db, reverse=True)
        return LiveSnapshot(
            spectrum,
            peaks,
            level,
            not np.any(samples),
            clipped,
            tuple(tones[:_MOST_TONES]),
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
    freqs: tuple[float, ...]
    live_db: tuple[float, ...]
    peak_freqs: tuple[float, ...]
    peak_db: tuple[float, ...]
    limits: tuple[float, float]
    tones: tuple[Tone, ...]
    """Those of the snapshot, or for a moment still those before."""
    at: float
    tones_at: float


def pause_after(took_s: float, *, watched: bool) -> float:
    """Until the next spectrum, when the last one took this long."""
    every_s = _EVERY_S if watched else _UNWATCHED_EVERY_S
    return max(every_s - took_s, _REST * took_s)


def make_frame(
    snapshot: LiveSnapshot, earlier: LiveFrame | None, at: float
) -> LiveFrame:
    """The axis only grows from the earlier frame's, so that it does not jump about.

    at: in seconds, of any clock.
    """
    tones, tones_at = snapshot.tones, at
    if earlier is not None and at - earlier.tones_at < _TONES_EVERY_S:
        tones, tones_at = earlier.tones, earlier.tones_at
    freqs, live = outline(snapshot.spectrum.freqs, snapshot.spectrum.level_db)
    peak_freqs, peaks = outline(snapshot.spectrum.freqs, snapshot.peak_hold_db)
    low, high = axis_range(freqs, np.maximum(live, _BOTTOM_DB))
    high = max(high, axis_range(peak_freqs, np.maximum(peaks, _BOTTOM_DB))[1])
    if earlier is not None:
        low = min(low, earlier.limits[0])
        high = max(high, earlier.limits[1])
    return LiveFrame(
        snapshot,
        tuple(freqs.tolist()),
        tuple(live.tolist()),
        tuple(peak_freqs.tolist()),
        tuple(peaks.tolist()),
        (low, high),
        tones,
        at,
        tones_at,
    )


def outline(freqs: Floats, level_db: Floats) -> tuple[Floats, Floats]:
    """The curve in few enough points to draw: the highest of each narrow band."""
    shown = np.flatnonzero((freqs >= LOWEST_HZ) & (freqs <= HIGHEST_HZ))
    position = np.log(freqs[shown] / LOWEST_HZ) / np.log(HIGHEST_HZ / LOWEST_HZ)
    column = np.minimum((position * _COLUMNS).astype(np.int64), _COLUMNS - 1)
    starts = np.flatnonzero(np.diff(column, prepend=-1))
    ends = np.append(starts[1:], len(shown))
    tops = [
        int(shown[start + np.argmax(level_db[shown[start:end]])])
        for start, end in zip(starts.tolist(), ends.tolist(), strict=True)
    ]
    return freqs[tops], level_db[tops]


def axis_range(freqs: Floats, level_db: Floats) -> tuple[float, float]:
    """Round limits around a curve, without the depths at either end of hearing."""
    middle: Bools = (freqs >= 100) & (freqs <= 10000)
    low = np.floor(np.min(level_db[middle]) / 10) * 10
    high = np.ceil(np.max(level_db) / 10) * 10
    return float(low), float(high + 10)


def level_fraction(level_db: float) -> float:
    """How far to fill the level bar, from 0 to 1."""
    return min(max(1 - level_db / _QUIETEST_DB, 0.0), 1.0)
