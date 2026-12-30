"""Speeds at which no two fans pulse together, where that is worth being louder.

The curves rest at two sets of speeds, all quiet ones and all needed ones, and pass
through what is between. Fans only get faster for this, so they still cool enough.
"""

import heapq
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import count

from ..pairs import Pulsing
from .speeds import Speeds, at_least, total_level

_FAINT_DB, _DEEP_DB = 3.0, 10.0
_LEAST_WORTH_DB, _MOST_WORTH_DB = 3.0, 5.0
"""What a pair that pulses may cost. A review of studies for the UK government (WSP and
Parsons Brinckerhoff, 2016) counts sound that swells and fades by 3 dB as 3 dB louder
than it is, and by 10 dB or more as 5 dB louder. That is for all of a sound, so several
pairs together are not worth more than the most either."""
_MOST_TRIES = 1000
"""A count and not a time, so that every run finds the same on every PC."""

type Percents = Mapping[str, float]
type FindPairs = Callable[[Percents], Sequence[Pulsing]]
"""Those that pulse with the fans at these speeds. With all fans that run, as the noise
of a third one can hide a pair."""


@dataclass(frozen=True)
class Apart:
    percents: dict[str, float]
    because: Mapping[str, tuple[Pulsing, ...]]
    """For each fan that got faster: what would pulse with it at its former speed."""
    left: tuple[Pulsing, ...]
    """These still pulse."""
    more_db: float | None
    """How much louder all fans would be without those. None: no speeds avoid them."""
    unchecked: bool = False
    """Faster speeds would avoid them, but a part could get warmer than in the test."""


def keep_apart(
    pulsing: FindPairs,
    speeds: Mapping[str, Speeds],
    percents: Percents,
    held: Percents,
    is_safe: Callable[[Percents], bool] = lambda _: True,
) -> Apart:
    """The least loudness and pulsing, from these speeds up. percents: allowed ones.

    held: fans whose speed cannot be changed. is_safe: whether every part stays as cool
    with these speeds as it did.
    """
    choices = {fan: at_least(speeds[fan], percents[fan]) for fan in percents}

    def pairs(at: Percents) -> list[Pulsing]:
        return [one for one in pulsing({**held, **at}) if _worth_db(one) > 0]

    refused = False

    def safe(at: Percents) -> bool:
        nonlocal refused
        fine = is_safe(at)
        refused = refused or not fine
        return fine

    best, clear_db = _search(choices, percents, pairs, safe)
    best = _without_needless(best, percents, pairs, is_safe)
    left = tuple(pairs(best))
    unchecked = False
    if left and clear_db is None and refused:
        _, elsewhere_db = _search(choices, percents, pairs, lambda _: True)
        unchecked = elsewhere_db is not None
    return Apart(
        best,
        {
            fan: tuple(
                one
                for one in pairs({**best, fan: percents[fan]})
                if fan in one.fans and one not in left
            )
            for fan in best
            if best[fan] > percents[fan]
        },
        left,
        None if clear_db is None else clear_db - _loudness(choices, best),
        unchecked,
    )


def from_quiet(speeds: Speeds, quiet: float) -> Speeds:
    """The same, for a fan that never runs slower than this allowed speed."""
    return replace(
        at_least(speeds, quiet),
        quiet=quiet,
        gaps=tuple(gap for gap in speeds.gaps if gap.low >= quiet),
        skips=tuple((low, high) for low, high in speeds.skips if low > quiet),
    )


def _worth_db(pair: Pulsing) -> float:
    if pair.depth_db < _FAINT_DB:
        return 0.0
    share = min((pair.depth_db - _FAINT_DB) / (_DEEP_DB - _FAINT_DB), 1.0)
    return _LEAST_WORTH_DB + share * (_MOST_WORTH_DB - _LEAST_WORTH_DB)


def _loudness(speeds: Mapping[str, Speeds], percents: Percents) -> float:
    return total_level(speeds[fan].levels[p] for fan, p in percents.items())


def _search(
    speeds: Mapping[str, Speeds],
    start: Percents,
    pairs: FindPairs,
    is_safe: Callable[[Percents], bool],
) -> tuple[dict[str, float], float | None]:
    """The best speeds, and how loud the quietest ones are at which nothing pulses.

    From the quietest up, only fans that pulse there get faster.
    """
    order = count()
    best, best_db = dict(start), float("inf")
    start_db = _loudness(speeds, start)
    waiting = [(start_db, next(order), dict(start))]
    seen = {tuple(start.values())}
    for _ in range(_MOST_TRIES):
        if not waiting:
            break
        loudness, _, now = heapq.heappop(waiting)
        if now != start and not is_safe(now):
            continue
        found = pairs(now)
        rated = loudness + sum(map(_worth_db, found))
        if rated < best_db and loudness <= start_db + _MOST_WORTH_DB:
            best, best_db = now, rated
        if not found:
            return best, loudness
        for fan in dict.fromkeys(fan for pair in found for fan in pair.fans):
            for percent in speeds[fan].allowed if fan in speeds else ():
                faster = {**now, fan: percent}
                key = tuple(faster.values())
                if percent > now[fan] and key not in seen:
                    seen.add(key)
                    level = _loudness(speeds, faster)
                    heapq.heappush(waiting, (level, next(order), faster))
    return best, None


def _without_needless(
    percents: dict[str, float],
    start: Percents,
    pairs: FindPairs,
    is_safe: Callable[[Percents], bool],
) -> dict[str, float]:
    """A fan that got faster first may not need it any more once another one did."""
    for fan, percent in start.items():
        back = {**percents, fan: percent}
        if back == percents or not is_safe(back):
            continue
        if sum(map(_worth_db, pairs(back))) <= sum(map(_worth_db, pairs(percents))):
            percents = back
    return percents
