"""Two fans whose tones are a few Hz apart sound like one tone that swells and fades.

From the sweeps of the single fans, this tells at which speeds two of them do.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations, product
from typing import TYPE_CHECKING

import numpy as np
from scipy.stats import siegelslopes

from .analysis import FanResult, StepResult, turning
from .dsp.arrays import Floats
from .dsp.audible import (
    LINE_HZ,
    critical_band_hz,
    is_audible,
    level_range_db,
    swell_db,
)
from .dsp.following import HARMONICS
from .dsp.thresholds import Thresholds

if TYPE_CHECKING:
    from .profile.store import Profile

FASTEST_HZ = 10.0
"""Swells a second. Any faster, they sound rough rather than as pulsing."""
_SAME = 0.03
"""How far a tone may be from a multiple of the fan's own."""
_FAR_OFF = 0.15
"""The same without an RPM reading, before it is known how the speed rises."""
_NEAR = 12.5
"""Percent. A tone also sounds between two speeds this close at which it was found."""
_NOT_FOUND_DB = 7.0
"""Above the noise for one Hz: the most that a tone has at a speed where the search did
not find it."""
_FAINTEST_DB = 3.0
"""The same for the fan's own tone where it was not found at any speed close by. It is
there, but nobody knows how loud. On a real PC with two fans on one CPU cooler, it was
10 dB louder with both than with one, so for where to listen it still counts."""
_SAME_ORDER = 0.02
_BLADES = 2.5, 13.5
"""So few and so many of them, for a fan whose tone was only found at a few speeds."""
_FEWEST_SPEEDS = 2
_AS_GOOD_DB = 3.0
"""Full speed is only taken for listening if the tones stand out so much better there,
as fans seldom run at it."""
_ALMOST_AS_GOOD_DB = 1.5
"""So much less is fine if a fan can then stay at a speed that it has already."""
_HEARD_NEAR = 10.0
"""Percent. What was heard of a pair, or not, holds so far from those speeds."""
_SAME_TONES = 0.2
"""How far their pitch can be from the one listened to, so many percent away."""
LEAST_HEARD_DB = 1.5
"""Of a swell in a recording, to be sure of it. Below min_pulse_depth_db it is a fact
that people hardly hear, so nothing is done about it."""
AIM_HZ = 2.5
"""Swells a second that are easy to hear and to count. A fan that then turns 1% faster
or slower still leaves some."""
_WHOLE_PERCENTS = tuple(float(p) for p in range(1, 101))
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
    """Swells a second; None: not found in the recording."""
    depth_db: float | None

    @property
    def pulses(self) -> bool:
        """Deep enough to be heard."""
        return (self.depth_db or 0.0) >= Thresholds().min_pulse_depth_db

    @property
    def is_faint(self) -> bool:
        """Only a microphone tells that they swell."""
        return self.rate_hz is not None and not self.pulses


@dataclass(frozen=True)
class Pulsing:
    fans: tuple[str, str]
    percents: tuple[float, float]
    freq_hz: float
    rate_hz: float
    depth_db: float
    """As the ear gets it, with the noise around the two tones."""
    heard: bool
    """At speeds close to these. False: only predicted."""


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
    those that were listened to close to these speeds and not heard."""
    return Pulses(profile).at(percents)


class Pulses:
    """The same for many sets of speeds of one result, as what stays is found once."""

    def __init__(self, profile: Profile, th: Thresholds | None = None) -> None:
        self._th = th or Thresholds()
        self._fans = {f.identifier: _FanSound(f) for f in profile.fans if f.identifier}
        self._listened = {frozenset(pair.fans): pair for pair in profile.pairs}
        self._tried = {
            frozenset(fans): number
            for number, fans in enumerate(profile.undecided_pairs, 1)
        }
        """The pairs without an answer so far, in the order of listening."""
        self._found: dict[tuple[str, str, float], list[tuple[float, Meeting]]] = {}
        """Where to listen, for each speed of the first fan."""
        self._close: dict[
            tuple[str, float, str, float, bool], list[tuple[FanTone, FanTone]]
        ] = {}

    def at(self, percents: Mapping[str, float]) -> list[Pulsing]:
        running = {fan: p for fan, p in percents.items() if fan in self._fans}
        found: list[Pulsing] = []
        for (one, p), (other, q) in combinations(running.items(), 2):
            listened = self._listened.get(frozenset((one, other)))
            if listened and not _is_near(listened, {one: p, other: q}):
                listened = None
            noise = [
                self._fans[fan].noise(percent)
                for fan, percent in running.items()
                if fan not in (one, other)
            ]
            both = self._both_stand_out(one, p, other, q)
            swells = [
                (self._swell_db(a, b, noise, both=both), a, b, False)
                for a, b in self._close_tones(one, p, other, q, faint=False)
                if listened is None or not _is_same(listened, a, b)
            ]
            if listened is not None and listened.pulses:
                swells += [
                    (self._heard_db(listened, a, b, noise, both=both), a, b, True)
                    for a, b in self._close_tones(one, p, other, q, faint=True)
                    if _is_same(listened, a, b)
                ]
            if not swells:
                continue
            depth, a, b, heard = max(swells, key=lambda swell: swell[0])
            if depth:
                loud, rate = max(a, b, key=_level), abs(a.freq_hz - b.freq_hz)
                pair = (one, other), (p, q), loud.freq_hz, rate, depth, heard
                found.append(Pulsing(*pair))
        return sorted(found, key=lambda pair: pair.depth_db, reverse=True)

    def meetings(self, fans: Sequence[str]) -> list[Meeting]:
        """Where to listen to each pair of these fans whose tones can come close, those
        first that are most likely to be heard. Without the pairs that were listened
        to. Nothing is left out for being too faint, as fans can be louder together.
        Those without an answer come last, so that they do not keep others waiting.

        Among pairs that are about as likely, one follows on another with the same fan
        at the same speed, as that saves the time to change it."""
        clearest = {
            (one, other): max(clear for clear, _ in found)
            for one, other in combinations([f for f in fans if f in self._fans], 2)
            if frozenset((one, other)) not in self._listened
            and (found := self._places(one, other, self._fans[one].percents))
        }
        order: list[Meeting] = []
        now: dict[str, float] = {}
        used: dict[str, set[float]] = {}
        while clearest:
            turns = {pair: self._tried.get(frozenset(pair), 0) for pair in clearest}
            first = min(turns.values())
            waiting = {p: c for p, c in clearest.items() if turns[p] == first}
            least = max(waiting.values()) - _AS_GOOD_DB
            options = [
                self._meeting(pair, now, used)
                for pair, clear in waiting.items()
                if clear >= least
            ]
            *_, meeting = max(options, key=lambda option: option[:3])
            order.append(meeting)
            del clearest[meeting.fans]
            now = dict(zip(meeting.fans, meeting.percents, strict=True))
            for fan, percent in now.items():
                used.setdefault(fan, set()).add(percent)
        return order

    def _meeting(
        self,
        pair: tuple[str, str],
        now: Mapping[str, float],
        used: Mapping[str, set[float]],
    ) -> tuple[int, int, float, Meeting]:
        """The best place for this pair. Before it: how many of the two run at that
        speed now, how many did for another pair, and how clear it is there."""
        one, other = pair
        percents = {*self._fans[one].percents, *used.get(one, ())}
        places = self._places(one, other, sorted(percents))
        least = max(clear for clear, _ in places) - _ALMOST_AS_GOOD_DB

        def rank(place: tuple[float, Meeting]) -> tuple[int, int, float]:
            at = dict(zip(pair, place[1].percents, strict=True))
            return (
                sum(now.get(fan) == percent for fan, percent in at.items()),
                sum(percent in used.get(fan, ()) for fan, percent in at.items()),
                place[0],
            )

        best = max((one for one in places if one[0] >= least), key=rank)
        return *rank(best), best[1]

    def _places(
        self, one: str, other: str, percents: Sequence[float]
    ) -> list[tuple[float, Meeting]]:
        """And how far the fainter tone stands above the noise there. Less at full
        speed, and where they swell so fast or so slowly that it is harder to hear."""
        first, second = self._fans[one], self._fans[other]
        # Slower than it was measured, a fan may stand still.
        speeds = second.percents or [0.0]
        found: list[tuple[float, Meeting]] = []
        for p in percents:
            key = one, other, p
            if key not in self._found:
                self._found[key] = [
                    place
                    for q in _WHOLE_PERCENTS
                    if speeds[0] <= q <= speeds[-1]
                    for a, b in self._close_tones(one, p, other, q, faint=True)
                    if (place := _place((one, other), (p, q), (a, b), first, second))
                ]
            found += self._found[key]
        return found

    def _close_tones(
        self, one: str, p: float, other: str, q: float, *, faint: bool
    ) -> list[tuple[FanTone, FanTone]]:
        key = one, p, other, q, faint
        if (known := self._close.get(key)) is None:
            tones = product(
                self._fans[one].tones(p, faint=faint),
                self._fans[other].tones(q, faint=faint),
            )
            known = [
                (a, b) for a, b in tones if abs(a.freq_hz - b.freq_hz) <= FASTEST_HZ
            ]
            self._close[key] = known
        return known

    def _both_stand_out(self, one: str, p: float, other: str, q: float) -> bool:
        """Else the noise of one of them is only the room, which the other has too."""
        return bool(self._fans[one].noise(p) and self._fans[other].noise(q))

    def _swell_db(
        self, a: FanTone, b: FanTone, noise: Sequence[Noise], *, both: bool
    ) -> float:
        """0 if nobody hears it. noise: of the other fans."""
        freq_hz = max(a, b, key=_level).freq_hz
        band = _own_noise(a, b, both=both) + sum(_noise_at(n, freq_hz) for n in noise)
        band *= critical_band_hz(freq_hz)
        one, other = (
            LINE_HZ * max(_power(tone.level_db) - _power(tone.noise_db), 0.0)
            for tone in (a, b)
        )
        if not is_audible(max(one, other), band, freq_hz):
            return 0.0
        depth = swell_db(one, other, band)
        return depth if depth >= self._th.min_pulse_depth_db else 0.0

    def _heard_db(
        self,
        pair: ListenedPair,
        a: FanTone,
        b: FanTone,
        noise: Sequence[Noise],
        *,
        both: bool,
    ) -> float:
        """As deep as it was heard, less what the other fans hide of it, as they stood
        still then."""
        freq_hz = max(a, b, key=_level).freq_hz
        ratio = _power(pair.depth_db or 0.0)
        # The least that the tones can have had, beside the noise of the two fans.
        share = (ratio - 1) / (ratio + 1)
        own = _own_noise(a, b, both=both)
        mean = own / max(1 - share, 1e-4)
        hidden_by = sum(_noise_at(n, freq_hz) for n in noise)
        depth = level_range_db(mean + hidden_by, share * mean)
        return depth if depth >= self._th.min_pulse_depth_db else 0.0


def _place(
    fans: tuple[str, str],
    percents: tuple[float, float],
    tones: tuple[FanTone, FanTone],
    first: _FanSound,
    second: _FanSound,
) -> tuple[float, Meeting] | None:
    a, b = tones
    off = abs(abs(a.freq_hz - b.freq_hz) - AIM_HZ)
    if off > AIM_HZ:
        return None
    clear = min(a.level_db - a.noise_db, b.level_db - b.noise_db)
    clear -= 3 * max(off - 0.75, 0)
    if max(percents) == 100:
        clear -= _AS_GOOD_DB
    freqs = a.freq_hz, b.freq_hz
    rpms = first.rpm(percents[0]), second.rpm(percents[1])
    louder = int(b.level_db > a.level_db)
    return clear, Meeting(fans, percents, freqs, rpms, louder)


def _is_near(pair: ListenedPair, percents: Mapping[str, float]) -> bool:
    return all(
        abs(percents[fan] - percent) <= _HEARD_NEAR
        for fan, percent in zip(pair.fans, pair.percents, strict=True)
    )


def _is_same(pair: ListenedPair, a: FanTone, b: FanTone) -> bool:
    """Whether these are the tones that were listened to."""
    freq_hz = max(a, b, key=_level).freq_hz
    return abs(freq_hz / pair.freq_hz - 1) <= _SAME_TONES


def _own_noise(a: FanTone, b: FanTone, *, both: bool) -> float:
    """For one Hz, as power. both: neither of the fans is hidden by the room."""
    own = _power(a.noise_db), _power(b.noise_db)
    return sum(own) if both else max(own)


def _level(tone: FanTone) -> float:
    return tone.level_db


def _power(level_db: float) -> float:
    return float(10 ** (level_db / 10))


def _noise_at(noise: Noise, freq_hz: float) -> float:
    """For one Hz, as power."""
    if not noise:
        return 0.0
    _, level_db = min(noise, key=lambda one: abs(math.log((one[0] or 1) / freq_hz)))
    return _power(level_db)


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

    def own(self, percent: float) -> float:
        return float(np.interp(percent, self.percents, self.own_hz))

    def tones(self, percent: float, *, faint: bool) -> list[FanTone]:
        own = self.own(percent)
        found: list[FanTone] = []
        for multiple, heard in self.multiples.items():
            away = np.abs(heard.percents - percent)
            if np.min(away) > _NEAR:
                continue
            step = self.percents[np.argmin(np.abs(self.percents - percent))]
            at = heard.percents[away <= _NEAR]
            between = at[0] < percent < at[-1]
            if step in at or between or faint:
                level = self._at(percent, own, heard.percents, heard.level_db)
                noise = self._at(percent, own, heard.percents, heard.noise_db)
                if step not in at and not between:
                    level = min(level, noise + _NOT_FOUND_DB)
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
        self._rough = self._voices
        if not self._rough and (order := _rough_order(self._steps)) is not None:
            rough = _voice(self._steps, order)
            self._rough = [] if rough is None else [rough]
        self._tones: dict[tuple[float, bool], list[FanTone]] = {}
        self._noise: dict[float, Noise] = {}

    def tones(self, percent: float, *, faint: bool) -> list[FanTone]:
        """faint: also those that were found at a few speeds, or not at this one."""
        key = percent, faint
        if key not in self._tones:
            voices = self._rough if faint else self._voices
            turns = voices if self._turns(percent) else []
            found = [t for v in turns for t in v.tones(percent, faint=faint)]
            if faint:
                found += self._not_found(percent, found)
            self._tones[key] = found
        return self._tones[key]

    def _not_found(self, percent: float, found: Sequence[FanTone]) -> list[FanTone]:
        """The fan's own tones that must be there all the same."""
        known = {round(tone.freq_hz, 3) for tone in found}
        turns = self._rough if self._turns(percent) else []
        own = [voice.own(percent) for voice in turns]
        step = self._steps[int(np.argmin(np.abs(self._percents - percent)))]
        noise = _beside(step)
        return [
            FanTone(hz, level_db + _FAINTEST_DB, level_db)
            for hz in own
            if round(hz, 3) not in known
            for level_db in [10 * math.log10(_noise_at(noise, hz))]
        ]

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
        if percent not in self._noise:
            self._noise[percent] = self._noise_now(percent)
        return self._noise[percent]

    def _noise_now(self, percent: float) -> Noise:
        if not self._turns(percent):
            return []
        step = self._steps[int(np.argmin(np.abs(self._percents - percent)))]
        return [] if step.at_background else _beside(step)

    def _turns(self, percent: float) -> bool:
        if not self._steps or percent <= self._stands_below:
            return False
        return percent >= self._steps[0].percent - _NEAR / 2


def _beside(step: StepResult) -> Noise:
    """The noise beside the tones of one speed."""
    beside = [(t.freq_hz, t.level_db - t.excess_db) for t in step.tones]
    return beside or [(0.0, step.level_db + _NOISE_DB)]


def _rough_order(steps: Sequence[StepResult]) -> float | None:
    """How many blades the fan seems to have, from the tones of as few as two speeds.
    Good enough to know where to listen, not to say that it hums."""
    known = all(s.rpm for s in steps)
    turns = [(s.rpm or 0) / 60 if known else s.percent / 4 for s in steps]
    orders = [
        [(tone.freq_hz / rev, tone.excess_db) for tone in step.tones]
        for step, rev in zip(steps, turns, strict=True)
        if rev
    ]
    fewest, most = _BLADES
    best: tuple[int, float, float] | None = None
    for guess in {order for step in orders for order, _ in step}:
        if not fewest <= guess <= most:
            continue
        hits = [
            [(o, db) for o, db in step if abs(o / guess - 1) <= _SAME_ORDER]
            for step in orders
        ]
        strongest = [max(step, key=lambda hit: hit[1]) for step in hits if step]
        rank = len(strongest), sum(db for _, db in strongest)
        if best is None or rank > best[:2]:
            order = float(np.median([order for order, _ in strongest]))
            best = *rank, order
    return best[2] if best is not None and best[0] >= _FEWEST_SPEEDS else None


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
        if hz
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
