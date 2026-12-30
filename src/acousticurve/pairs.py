"""Two fans whose tones are a few Hz apart sound like one tone that swells and fades.

From the sweeps of the single fans, this tells at which speeds two of them do.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from typing import TYPE_CHECKING

import numpy as np
from scipy.stats import siegelslopes

from .analysis import FanResult, StepResult, turning
from .dsp.arrays import Floats
from .dsp.following import HARMONICS
from .dsp.thresholds import Thresholds

if TYPE_CHECKING:
    from .profile.store import Profile

FASTEST_HZ = 10.0
"""Swells a second. Any faster, they sound rough rather than as pulsing."""
DEEPEST_DB = 40.0
_SAME = 0.03
"""How far a tone may be from a multiple of the fan's own."""
_FAR_OFF = 0.15
"""The same without an RPM reading, before it is known how the speed rises."""
_NEAR = 12.5
"""Percent. A tone that is heard this close by also sounds here, but hardly."""
AIM_HZ = 2.5
"""Swells a second that are easy to hear and to count. A fan that then turns 1% faster
or slower still leaves some."""
_WHOLE_PERCENTS = tuple(float(p) for p in range(1, 101))
_LEAST_CLEAR_DB = 7.5
"""Nobody hears two tones pulse that hardly stand out by themselves."""
_NOT_HEARD_DB = 7.0
"""Above the noise around it: the most that a tone has where it was not found, unless it
was at a slower and at a faster speed."""
_STANDS_OUT_DB = 5.0
"""Above all noise, that of the other fans as well. Ears need less than the search for
tones, which looks at every pitch."""
_LOUDER_WITH_SPEED = 50.0
"""dB for ten times the speed."""
_NOISE_DB = -31.0
"""The noise at the pitches of the blades, for one Hz, compared with the loudness of all
of the fan. On a real PC it was 29 to 31 dB below at speeds that stood out. Only for
speeds at which no tone was found, as each tone tells the noise beside it."""

type Noise = Sequence[tuple[float, float]]
"""Of one fan: Hz, and the level for one Hz there."""


@dataclass(frozen=True)
class ListenedPair:
    """What was heard of two fans when they ran together."""

    fans: tuple[str, str]
    """Identifiers."""
    percents: tuple[float, float]
    freq_hz: float
    """Of the louder tone."""
    rate_hz: float | None
    """Swells a second; None: not heard."""
    depth_db: float | None


@dataclass(frozen=True)
class Pulsing:
    fans: tuple[str, str]
    percents: tuple[float, float]
    freq_hz: float
    rate_hz: float
    depth_db: float
    heard: bool
    """False: only predicted."""


@dataclass(frozen=True)
class Meeting:
    """Two fans at speeds at which they should pulse clearly."""

    fans: tuple[str, str]
    percents: tuple[float, float]
    freqs_hz: tuple[float, float]
    """Of the two tones."""
    rpms: tuple[float | None, float | None]
    """At which the fans have these tones; None without an RPM reading."""
    louder: int = 0
    """Which of the two tones is."""


@dataclass(frozen=True)
class FanTone:
    freq_hz: float
    level_db: float
    noise_db: float
    """Around it, while no other fan ran."""


def pulsing(profile: Profile, percents: Mapping[str, float]) -> list[Pulsing]:
    """The pairs that pulse with the fans at these speeds, the deepest first. Without
    those that were listened to and not heard."""
    return Pulses(profile).at(percents)


class Pulses:
    """The same for many sets of speeds of one result, as what stays is found once."""

    def __init__(self, profile: Profile, th: Thresholds | None = None) -> None:
        self._th = th or Thresholds()
        self._fans = {f.identifier: _FanSound(f) for f in profile.fans if f.identifier}
        self._heard = {
            frozenset(pair.fans): pair.rate_hz is not None for pair in profile.pairs
        }

    def at(self, percents: Mapping[str, float]) -> list[Pulsing]:
        running = {fan: p for fan, p in percents.items() if fan in self._fans}
        tones = {fan: self._fans[fan].tones(p) for fan, p in running.items()}
        noise = {fan: self._fans[fan].noise(p) for fan, p in running.items()}
        found: list[Pulsing] = []
        for one, other in combinations(running, 2):
            heard = self._heard.get(frozenset((one, other)))
            if heard is False:
                continue
            others = [n for fan, n in noise.items() if n and fan not in (one, other)]
            best = self._clearest(tones[one], tones[other], others)
            if best is not None:
                freq, rate, depth = best
                fans, speeds = (one, other), (running[one], running[other])
                found.append(Pulsing(fans, speeds, freq, rate, depth, bool(heard)))
        return sorted(found, key=lambda pair: pair.depth_db, reverse=True)

    def meetings(self, fans: Sequence[str]) -> list[Meeting]:
        """Where to listen to each pair of these fans that could pulse at all, the
        clearest first. Without the pairs that were listened to."""
        tones = {
            fan: {p: sound.tones(p) for p in _WHOLE_PERCENTS}
            for fan in fans
            if (sound := self._fans.get(fan)) is not None
        }
        found = [
            meeting
            for one, other in combinations(tones, 2)
            if frozenset((one, other)) not in self._heard
            and (meeting := self._meeting(one, other, tones)) is not None
        ]
        return [m for _, m in sorted(found, key=lambda m: m[0], reverse=True)]

    def _meeting(
        self, one: str, other: str, tones: Mapping[str, Mapping[float, list[FanTone]]]
    ) -> tuple[float, Meeting] | None:
        best: tuple[float, Meeting] | None = None
        sounds = self._fans[one], self._fans[other]
        at = [(q, _table(found)) for q, found in tones[other].items() if found]
        for p in sounds[0].percents:
            if not (own := sounds[0].tones(p)):
                continue
            mine = _table(own)
            for q, others in at:
                clear = _how_clear(mine, others)
                i, j = np.unravel_index(int(np.argmax(clear)), clear.shape)
                if clear[i, j] < _LEAST_CLEAR_DB or (best and clear[i, j] <= best[0]):
                    continue
                freqs = float(mine[i, 0]), float(others[j, 0])
                rpms = sounds[0].rpm(p), sounds[1].rpm(q)
                louder = int(others[j, 1] > mine[i, 1])
                meeting = Meeting((one, other), (p, q), freqs, rpms, louder)
                best = float(clear[i, j]), meeting
        return best

    def _clearest(
        self,
        tones: Sequence[FanTone],
        others: Sequence[FanTone],
        noise_of_others: Sequence[Noise],
    ) -> tuple[float, float, float] | None:
        """Frequency, rate and depth where the weaker one of two tones is loudest: that
        is how far the sound goes up and down."""
        best: tuple[float, tuple[float, float, float]] | None = None
        for a in tones:
            for b in others:
                rate = abs(a.freq_hz - b.freq_hz)
                if rate > FASTEST_HZ:
                    continue
                weak, loud = sorted((a, b), key=lambda tone: tone.level_db)
                depth = depth_of(loud.level_db - weak.level_db)
                if depth < self._th.min_pulse_depth_db:
                    continue
                noise = 10 ** (max(a.noise_db, b.noise_db) / 10)
                noise += sum(_noise_at(n, weak.freq_hz) for n in noise_of_others)
                if weak.level_db - 10 * math.log10(noise) < _STANDS_OUT_DB:
                    continue
                if best is None or weak.level_db > best[0]:
                    best = weak.level_db, (loud.freq_hz, rate, depth)
        return None if best is None else best[1]


def _noise_at(noise: Noise, freq_hz: float) -> float:
    """For one Hz, as power."""
    _, level_db = min(noise, key=lambda one: abs(math.log((one[0] or 1) / freq_hz)))
    return float(10 ** (level_db / 10))


def _table(tones: Sequence[FanTone]) -> Floats:
    """A row for each: Hz, level and noise."""
    rows = [(t.freq_hz, t.level_db, t.noise_db) for t in tones]
    return np.array(rows, dtype=np.float64)


def _how_clear(tones: Floats, others: Floats) -> Floats:
    """For each two tones, how far the weaker one stands out of the noise, in dB. Less
    where they swell so fast or so slowly that this is harder to hear."""
    freqs, levels, noise = tones.T[:, :, None]
    freqs2, levels2, noise2 = others.T[:, None, :]
    weaker = np.minimum(levels, levels2) - np.maximum(noise, noise2)
    off = np.abs(np.abs(freqs - freqs2) - AIM_HZ)
    off = np.where(off > AIM_HZ, np.inf, 3 * np.maximum(off - 0.75, 0))
    far = np.maximum(np.abs(levels - levels2) - 6, 0)
    clear: Floats = weaker - off - far
    return clear


def depth_of(apart_db: float) -> float:
    """From the quietest to the loudest moment of two tones that differ by this much."""
    weaker = 10 ** (-abs(apart_db) / 20)
    if weaker >= 1:
        return DEEPEST_DB
    return min(DEEPEST_DB, 20 * math.log10((1 + weaker) / (1 - weaker)))


@dataclass(frozen=True, eq=False)
class _Heard:
    """One multiple of a tone, at the speeds where it was found."""

    percents: Floats
    level_db: Floats
    noise_db: Floats


@dataclass(frozen=True, eq=False)
class _Voice:
    """The tones of one fan. Two on a header can turn at different speeds."""

    percents: Floats
    own_hz: Floats
    """At each of them."""
    multiples: Mapping[int, _Heard] = field(default_factory=dict)

    def tones(self, percent: float) -> list[FanTone]:
        own = float(np.interp(percent, self.percents, self.own_hz))
        found: list[FanTone] = []
        for multiple, heard in self.multiples.items():
            away = np.abs(heard.percents - percent)
            if np.min(away) > _NEAR:
                continue
            level = self._at(percent, own, heard.percents, heard.level_db)
            noise = self._at(percent, own, heard.percents, heard.noise_db)
            step = self.percents[np.argmin(np.abs(self.percents - percent))]
            at = heard.percents[away <= _NEAR]
            between = at[0] < percent < at[-1]
            if step not in at and not between:
                level = min(level, noise + _NOT_HEARD_DB)
            found.append(FanTone(multiple * own, level, noise))
        return found

    def _at(self, percent: float, own: float, at: Floats, values: Floats) -> float:
        """Between two speeds where it was found, or as much louder or quieter as the
        fan is faster or slower than where it was."""
        near = np.abs(at - percent) <= _NEAR
        value = float(np.interp(percent, at[near], values[near]))
        edge = min(max(percent, float(at[near][0])), float(at[near][-1]))
        there = float(np.interp(edge, self.percents, self.own_hz))
        return value + _LOUDER_WITH_SPEED * math.log10(own / there)


class _FanSound:
    def __init__(self, fan: FanResult) -> None:
        self._stands_below = max(fan.silent, default=0.0)
        steps = [fan.steps[i] for i in turning(fan.steps)]
        # Its steps in order, whatever a file says.
        self._steps = sorted(steps, key=lambda step: step.percent)
        self._percents = np.array([s.percent for s in self._steps], dtype=np.float64)
        voices = [_voice(self._steps, one.order) for one in fan.series if self._steps]
        self._voices = [voice for voice in voices if voice is not None]

    def tones(self, percent: float) -> list[FanTone]:
        if not self._turns(percent):
            return []
        return [tone for voice in self._voices for tone in voice.tones(percent)]

    @property
    def percents(self) -> list[float]:
        found: list[float] = self._percents.tolist()
        return found

    def rpm(self, percent: float) -> float | None:
        rpms = [s.rpm for s in self._steps]
        if None in rpms:
            return None
        known = np.array(rpms, dtype=np.float64)
        return float(np.interp(percent, self._percents, known))

    def noise(self, percent: float) -> Noise:
        """Empty where the room hides the fan."""
        if not self._turns(percent):
            return []
        step = self._steps[int(np.argmin(np.abs(self._percents - percent)))]
        if step.at_background:
            return []
        beside = [(t.freq_hz, t.level_db - t.excess_db) for t in step.tones]
        return beside or [(0.0, step.level_db + _NOISE_DB)]

    def _turns(self, percent: float) -> bool:
        if not self._steps or percent <= self._stands_below:
            return False
        return percent >= self._steps[0].percent - _NEAR / 2


def _voice(steps: Sequence[StepResult], order: float) -> _Voice | None:
    percents: Floats = np.array([s.percent for s in steps], dtype=np.float64)
    if all(s.rpm for s in steps):
        own: Floats = np.array([order * (s.rpm or 0) / 60 for s in steps])
        own = own * _correction(steps, own)
    else:
        found = _by_ear(steps, order * 15 * percents / 60)
        if found is None:
            return None
        own = found
    multiples: dict[int, _Heard] = {}
    for multiple in range(1, HARMONICS + 1):
        at: list[tuple[float, float, float]] = []
        for step, hz in zip(steps, (multiple * own).tolist(), strict=True):
            near = [
                t for t in step.tones if abs(t.freq_hz / hz - 1) <= _SAME / multiple
            ]
            if near:
                tone = max(near, key=lambda t: t.level_db)
                noise = tone.level_db - tone.excess_db
                at.append((step.percent, tone.level_db, noise))
        if at:
            columns: Floats = np.array(at, dtype=np.float64).T
            multiples[multiple] = _Heard(*columns)
    return _Voice(percents, own, multiples) if multiples else None


def _correction(steps: Sequence[StepResult], own: Floats) -> float:
    """The multiples tell the pitch more finely than the tone itself."""
    ratios = [
        ratio
        for step, hz in zip(steps, own.tolist(), strict=True)
        for tone in step.tones
        if abs((ratio := tone.freq_hz / hz / max(round(tone.freq_hz / hz), 1)) - 1)
        <= _SAME / max(round(tone.freq_hz / hz), 1)
        and round(tone.freq_hz / hz) <= HARMONICS
    ]
    return float(np.median(ratios)) if ratios else 1.0


def _by_ear(steps: Sequence[StepResult], guess: Floats) -> Floats | None:
    """The fan's own tone at each step, from the tones alone if they tell."""
    at: list[tuple[float, float]] = [
        (step.percent, tone.freq_hz / multiple)
        for step, hz in zip(steps, guess.tolist(), strict=True)
        for tone in step.tones
        for multiple in (1, 2, 3)
        if abs(tone.freq_hz / multiple / hz - 1) <= _FAR_OFF
    ]
    if len({percent for percent, _ in at}) < 3:
        return None
    x, y = np.array(at, dtype=np.float64).T
    slope, start = siegelslopes(y, x)
    fits = np.abs(y / (start + slope * x) - 1) <= _SAME
    if not np.any(fits) or slope <= 0:
        return None
    percents: Floats = np.array([s.percent for s in steps], dtype=np.float64)
    known = np.unique(x[fits])
    there = np.array([np.median(y[fits & (x == p)]) for p in known])
    line = start + slope * percents
    own: Floats = np.interp(percents, known, there, left=np.nan, right=np.nan)
    own = np.where(np.isnan(own), line, own)
    return own if np.all(own > 0) else None
