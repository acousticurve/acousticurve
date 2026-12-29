"""Following a fan's own tones from each speed to the next."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from .arrays import Bools, Floats
from .thresholds import Thresholds
from .tones import Series, Tone, same_speeds

HARMONICS = 12
"""Multiples of a fan's own frequency that are taken to belong to it."""
_SAME_LINE = 0.02
_MULTIPLE = 0.01
_ORDERS = (2.0, 20.0)
_HIGHEST_HZ = 1000.0
"""The blades of a small, fast fan reach about 700."""
_STEEPEST = 2.5
"""How fast speed may rise with percent, as an exponent. 1 is in proportion."""
_REACH = 3
"""How many steps on a tone may be heard again: past two that hide it."""
_KINK = 0.05
"""A tone this far from where it was heading may as well be another one."""
_WORST_KINK = 0.8
_SKIPPED = 0.3
_LEAST_SCORE = 4.5
_LEAST_SMOOTH = 0.7
"""The least score for each tone of a chain; tones by chance bend all the time."""


@dataclass(frozen=True, eq=False)
class Line:
    """Where a fan's tone is at each step."""

    freqs: Floats
    """nan where it is not known."""
    heard: Bools
    """Where it was found, and not only expected."""

    def speeds(self, th: Thresholds) -> int:
        """How many different ones it was found at."""
        freqs = self.freqs[self.heard]
        return len(np.unique(same_speeds(freqs, th.same_speed, th.same_frequency_hz)))

    def series(self, rev_per_s: Floats) -> Series:
        order = float(np.nanmedian(self.freqs / rev_per_s))
        return Series(order, int(np.count_nonzero(self.heard)))


def belongs(freq_hz: float, own_hz: float) -> bool:
    """Whether it is a fan's own tone or one of its multiples."""
    return any(
        abs(freq_hz / (k * own_hz) - 1) <= _SAME_LINE for k in range(1, HARMONICS + 1)
    )


def find_lines(
    tones: Sequence[Sequence[Tone]],
    percents: Floats,
    rev_per_s: Floats | None,
    constants: Sequence[float],
    th: Thresholds,
) -> list[Line]:
    """The tones that rise with the speed, one for each fan that turns on its own.

    rev_per_s: from the speed signal. Another fan on the same header may still turn
    differently, so what is left is followed from step to step by its frequency alone.
    constants: tones that are not among these, and may hide one of them at some steps.
    """
    left = [np.array([t.freq_hz for t in step], dtype=np.float64) for step in tones]
    found: list[Line] = []
    while (line := _next_line(left, percents, rev_per_s, constants, th)) is not None:
        line = _lowest(left, line, th)
        found.append(line)
        left = [
            np.array([f for f in step.tolist() if not belongs(f, own)])
            for step, own in zip(left, line.freqs.tolist(), strict=True)
        ]
    return [a for a in found if not any(_is_multiple(a, b) for b in found)]


def _next_line(
    steps: Sequence[Floats],
    percents: Floats,
    rev_per_s: Floats | None,
    constants: Sequence[float],
    th: Thresholds,
) -> Line | None:
    by_speed = (
        None
        if rev_per_s is None
        else _in_proportion(steps, rev_per_s, np.array(constants), th)
    )
    if by_speed is not None:
        missed = sum(len(s) > 0 for s in steps) - np.count_nonzero(by_speed.heard)
        if missed < _REACH:
            return by_speed
    by_ear = _smoothest(steps, percents, th)
    if by_speed is None or by_ear is None:
        return by_speed or by_ear
    # Two fans that turn differently still keep in proportion for a few steps.
    further = np.count_nonzero(by_ear.heard) - np.count_nonzero(by_speed.heard)
    return by_ear if further >= _REACH else by_speed


def _lowest(steps: Sequence[Floats], line: Line, th: Thresholds) -> Line:
    """The fan's own tone, if the line is a multiple of it.

    The multiple can be the louder one, so that its own tone is missing at most speeds.
    Tones that fit at several speeds are no chance.
    """
    for divisor in (3, 2):
        expected = line.freqs / divisor
        nearest = _nearest(steps, expected)
        found = abs(nearest / expected - 1) <= _SAME_LINE
        freqs = np.where(found, nearest, expected)
        shared = np.count_nonzero(found & line.heard)
        mostly = 2 * shared > np.count_nonzero(line.heard)
        if mostly or Line(freqs, found).speeds(th) >= th.follow_min_steps:
            return Line(freqs, line.heard | found)
    return line


def _is_multiple(line: Line, other: Line) -> bool:
    ratio = line.freqs / other.freqs
    ratio = ratio[np.isfinite(ratio)]
    if not len(ratio):
        return False
    multiple = round(float(np.median(ratio)))
    return multiple >= 2 and float(np.median(abs(ratio / multiple - 1))) <= _MULTIPLE


# With a speed signal


def _in_proportion(
    steps: Sequence[Floats], rev_per_s: Floats, constants: Floats, th: Thresholds
) -> Line | None:
    """The tone that keeps in proportion to the speed for the most speeds in a row."""
    speeds = same_speeds(rev_per_s, th.same_speed).tolist()
    orders = [step / rev for step, rev in zip(steps, rev_per_s.tolist(), strict=True)]
    best: tuple[int, float, float] | None = None
    for step in orders:
        for order in step[(step >= _ORDERS[0]) & (step <= _ORDERS[1])].tolist():
            nearest = _nearest(orders, order)
            hits = abs(nearest / order - 1) <= th.follow_tolerance
            if np.count_nonzero(hits) < th.follow_min_steps:
                continue
            away = abs(constants - order * rev_per_s[:, np.newaxis])
            hidden = np.any(away <= th.same_frequency_hz, axis=1)
            run = _streak(hits.tolist(), hidden.tolist(), speeds)
            if run < th.follow_min_steps:
                continue
            followed = nearest[hits]
            error = float(np.mean(abs(followed / order - 1)))
            candidate = (run, -error, float(np.median(followed)))
            if best is None or candidate > best:
                best = candidate
    if best is None:
        return None
    expected = best[2] * rev_per_s
    nearest = _nearest(steps, expected)
    heard = abs(nearest / expected - 1) <= th.follow_tolerance
    # The signal tells it more finely than a spectrum, unless the fan strays from it.
    strays = heard & (abs(nearest - expected) > th.same_frequency_hz)
    return Line(np.where(strays, nearest, expected), heard)


def _nearest(steps: Sequence[Floats], wanted: float | Floats) -> Floats:
    """The tone nearest to what is wanted at each step."""
    each = np.broadcast_to(wanted, len(steps)).tolist()
    return np.array(
        [
            s[np.argmin(abs(s / one - 1))] if len(s) else np.inf
            for s, one in zip(steps, each, strict=True)
        ]
    )


def _streak(hits: Sequence[bool], hidden: Sequence[bool], speeds: Sequence[int]) -> int:
    """The most different speeds in a row. A hidden step neither counts nor ends it."""
    longest = 0
    current: set[int] = set()
    for hit, unknown, speed in zip(hits, hidden, speeds, strict=True):
        if hit:
            current.add(speed)
            longest = max(longest, len(current))
        elif not unknown:
            current.clear()
    return longest


# By its frequency alone


@dataclass(frozen=True, eq=False)
class _Link:
    """The last tone of a chain."""

    step: int
    freq: float
    before: _Link | None = None
    slope: float = 0.0
    """How fast it rose since the one before, as an exponent of the percent."""
    score: float = 1.0


def _smoothest(
    steps: Sequence[Floats], percents: Floats, th: Thresholds
) -> Line | None:
    """The longest chain of tones that rises steadily, as a fan's speed does.

    It may stay level at either end, as many fans do.
    """
    left = [step[step <= _HIGHEST_HZ] for step in steps]
    logs = np.log(percents)
    while (end := _best_chain(left, logs.tolist(), th)) is not None:
        freqs = np.full(len(steps), np.nan)
        link: _Link | None = end
        while link is not None:
            freqs[link.step] = link.freq
            left[link.step] = left[link.step][left[link.step] != link.freq]
            link = link.before
        heard = np.isfinite(freqs)
        between = np.interp(
            logs, logs[heard], np.log(freqs[heard]), left=np.nan, right=np.nan
        )
        line = Line(np.where(heard, freqs, np.exp(between)), heard)
        smooth = end.score >= _LEAST_SMOOTH * np.count_nonzero(heard)
        if smooth and line.speeds(th) >= th.follow_min_steps:
            return line
    return None


def _best_chain(
    steps: Sequence[Floats], logs: Sequence[float], th: Thresholds
) -> _Link | None:
    """Each tone counts one, less for a bend or a skipped step.

    logs: of the percents.
    """
    ends: list[list[list[_Link]]] = []
    for step, tones in enumerate(steps):
        ends.append([])
        for freq in tones.tolist():
            blur = th.same_frequency_hz / freq
            links = [_Link(step, freq)]
            for i in range(max(0, step - _REACH), step):
                width = logs[step] - logs[i]
                for chains in ends[i]:
                    rise = math.log(freq / chains[0].freq)
                    if -blur <= rise <= _STEEPEST * width + blur:
                        links.append(_extended(chains, step, freq, rise, width, blur))
            ends[step].append(links)
    best = max(
        (link for tones in ends for links in tones for link in links),
        key=lambda link: link.score,
        default=None,
    )
    return None if best is None or best.score < _LEAST_SCORE else best


def _extended(
    chains: Sequence[_Link],
    step: int,
    freq: float,
    rise: float,
    width: float,
    blur: float,
) -> _Link:
    """The best of these chains, which end at one tone, with one more tone."""
    slope = rise / width

    def score(chain: _Link) -> float:
        gain = 1 - _SKIPPED * (step - chain.step - 1)
        if chain.before is None:
            return chain.score + gain
        off = abs(slope - chain.slope) * width - blur
        return chain.score + gain - min(max(off / _KINK, 0.0), _WORST_KINK)

    before = max(chains, key=score)
    return _Link(step, freq, before, slope, score(before))
