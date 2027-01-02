"""Is air blowing on the microphone?

Air that hits a microphone presses on it: a broad rumble, strongest below 100 Hz, that
comes and goes with the gusts, since it grows with about the sixth power of the air's
speed. Fans sound the other way round: steady and strongest above 100 Hz, with at most
single tones below. So this looks between the tones for a rumble that the room does not
have, and that comes in gusts or is very strong and gets weaker further up.
Sources: Nelke, Jax, Vary, DAGA 2016; Strasberg, JASA 83 (1988) 544; Alamshah, Zander,
Lenchine, Acoustics 2013 (the sixth power).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .arrays import Floats
from .thresholds import Thresholds
from .weighting import a_weighting_db

MOMENT_S = 0.25
"""Short enough for gusts, long enough to tell 20 Hz from 40."""
MOMENTS_PER_S = 8
_LOWEST = (20.0, 80.0)
_LOW = (100.0, 250.0)
_MIDDLE = (250.0, 600.0)
_FANS = (100.0, 5000.0)
_OCTAVES = tuple((100.0 * 2**n, 200.0 * 2**n) for n in range(6))
_NOTHING = 1e-20
SILENCE_DB = -150.0
"""No microphone that is on gets as quiet as this, in Moments.fans_db."""

type AirflowState = Literal["blowing", "possible", "none", "unknown"]


@dataclass(frozen=True)
class Airflow:
    state: AirflowState
    """"possible" is a rumble as of air, but steady: something else may make it.
    "unknown" is a microphone that leaves out the lowest pitches."""
    reaches_fans: bool
    """Air blows so strongly that it disturbs the pitches of fans, above 100 Hz."""
    rise_db: float
    """The rumble at the lowest pitches, against the room."""
    gusts_db: float
    """Between its quiet and its strong moments."""
    falls_db: float = 0.0
    """How much less the fans raised the pitches a few octaves higher."""


@dataclass(frozen=True, eq=False)
class Moments:
    """Levels of a recording, a row for each eighth of a second."""

    lowest_db: Floats
    """A column for each frequency from 20 to 80 Hz."""
    low_db: Floats
    """The same from 100 to 250 Hz."""
    middle_db: Floats
    """From 250 to 600 Hz, between the tones."""
    fans_db: Floats
    """All from 100 Hz to 5 kHz, where fans sound, A-weighted."""
    octaves_db: Floats
    """A column for each octave from 100 Hz to 6.4 kHz, between the tones."""

    def __len__(self) -> int:
        return len(self.fans_db)

    def __getitem__(self, part: slice) -> Moments:
        return Moments(
            self.lowest_db[part],
            self.low_db[part],
            self.middle_db[part],
            self.fans_db[part],
            self.octaves_db[part],
        )


def moment_size(rate: int) -> int:
    return int(MOMENT_S * rate)


def hear_moments(samples: Floats, rate: int) -> Moments:
    size = moment_size(rate)
    pieces = sliding_window_view(samples, size)[:: rate // MOMENTS_PER_S]
    window = np.hanning(size)
    pieces = (pieces - np.mean(pieces, axis=1, keepdims=True)) * window
    freqs = np.fft.rfftfreq(size, 1 / rate)
    power = np.abs(np.fft.rfft(pieces, axis=1)) ** 2 * 2 / (np.sum(window**2) * rate)
    fans = _inside(freqs, _FANS)
    weight = 10 ** (a_weighting_db(freqs[fans]) / 10) * float(freqs[1])
    return Moments(
        _db(power[:, _inside(freqs, _LOWEST)]),
        _db(power[:, _inside(freqs, _LOW)]),
        _db(np.median(power[:, _inside(freqs, _MIDDLE)], axis=1)),
        _db(power[:, fans] @ weight),
        np.stack([_between_tones(power, freqs, octave) for octave in _OCTAVES], axis=1),
    )


def join_moments(moments: Sequence[Moments]) -> Moments:
    return Moments(
        np.concatenate([m.lowest_db for m in moments]),
        np.concatenate([m.low_db for m in moments]),
        np.concatenate([m.middle_db for m in moments]),
        np.concatenate([m.fans_db for m in moments]),
        np.concatenate([m.octaves_db for m in moments]),
    )


def detect_airflow(full: Floats, room: Floats, rate: int, th: Thresholds) -> Airflow:
    """full: the fans at full speed. room: the same place while they stand still."""
    return judge_airflow(hear_moments(full, rate), hear_moments(room, rate), th)


def judge_airflow(full: Moments, room: Moments, th: Thresholds) -> Airflow:
    full_lowest, room_lowest = (_typical(m.lowest_db) for m in (full, room))
    full_middle, room_middle = (_typical(m.middle_db) for m in (full, room))
    rise = full_lowest - room_lowest
    gusts = _gusts_db(full.lowest_db)
    falls = _added(full_lowest, room_lowest) - _added(full_middle, room_middle)
    hears_lowest = room_lowest - room_middle >= th.lowest_heard_db
    if not hears_lowest:
        # Its own fall hides that of the air, but not which of the two rose more.
        falls = rise - (full_middle - room_middle) + th.air_cut_db
    rises = rise >= th.air_rise_db
    strong = rise >= th.air_strong_db
    like_air = rises and falls >= th.air_falls_db
    state: AirflowState
    if (rises and gusts >= th.air_gusts_db) or (like_air and strong):
        state = "blowing"
    elif like_air:
        state = "possible"
    elif not hears_lowest:
        state = "unknown"
    else:
        state = "none"
    reaches = strong or _gusts_db(full.low_db) > th.max_spread_db
    return Airflow(state, state == "blowing" and reaches, rise, gusts, falls)


def rumble_db(moments: Moments) -> float:
    """How far the lowest pitches stand above the middle ones."""
    return _typical(moments.lowest_db) - _typical(moments.middle_db)


def gusts_db(moments: Moments) -> float:
    """How much the lowest pitches come and go."""
    return _gusts_db(moments.lowest_db)


def has_gusts(moments: Moments, th: Thresholds) -> bool:
    """A rumble that comes and goes. Without the room, nobody knows what makes it."""
    return gusts_db(moments) >= th.air_gusts_db


def _gusts_db(levels: Floats) -> float:
    """How far all frequencies together stray over time.

    Of twice the quieter half, because knocks on the desk only add strong moments. The
    middle frequency counts, so that neither a tone nor two that beat look like gusts.
    """
    course = np.median(levels - np.median(levels, axis=0), axis=1)
    quiet, middle = np.percentile(course, [10, 50])
    return float(2 * (middle - quiet))


def _between_tones(power: Floats, freqs: Floats, band: tuple[float, float]) -> Floats:
    """Silence above what the sample rate can hold."""
    heard = power[:, _inside(freqs, band)]
    if not heard.shape[1]:
        return np.full(len(power), 10 * np.log10(_NOTHING))
    return _db(np.median(heard, axis=1))


def _inside(freqs: Floats, band: tuple[float, float]) -> slice:
    first, last = np.searchsorted(freqs, band).tolist()
    return slice(first, last)


def _db(power: Floats) -> Floats:
    return 10 * np.log10(np.maximum(power, _NOTHING))


def _typical(levels: Floats) -> float:
    return float(np.median(levels))


def _added(full_db: float, room_db: float) -> float:
    """What the fans brought; at least a tenth of all there is."""
    both, before = (10 ** (x / 10) for x in (full_db, room_db))
    return float(10 * np.log10(max(both - before, both / 10)))
