"""Speeds at which no two fans pulse together, where that hardly makes them louder.

The curves rest at two sets of speeds, all quiet ones and all needed ones, and pass
through what is between. Fans only get faster for this, so they still cool enough.
"""

import heapq
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import count

from ..pairs import Pulsing
from .speeds import Speeds, at_least, total_level

_HEARD_WORTH_DB, _PREDICTED_WORTH_DB = 3.0, 1.0
"""How much louder all fans together may get so that fans do not pulse: more if that was
heard than if it was only calculated. The owner's choice, as no study tells it."""
_MOST_TRIES = 1000
"""A count and not a time, so that every run finds the same on every PC."""

type Percents = Mapping[str, float]
type FindPairs = Callable[[Percents], Sequence[Pulsing]]
"""Those that pulse with the fans at these speeds. With all fans that run, as the noise
of a third one can hide a pair."""


@dataclass(frozen=True)
class Together:
    """Fans that sound as one tone which swells and fades. Each pulses with another."""

    percents: Mapping[str, float]
    heard: bool
    """Two of them at least. False: only calculated."""


@dataclass(frozen=True)
class Apart:
    percents: dict[str, float]
    because: Mapping[str, tuple[Pulsing, ...]]
    """For each fan that got faster: what would pulse with it at its former speed."""
    left: tuple[Together, ...]
    """These still pulse."""
    unchecked: bool = False
    """Faster speeds would avoid some, but a part could get warmer than in the test."""


def keep_apart(
    pulsing: FindPairs,
    speeds: Mapping[str, Speeds],
    percents: Percents,
    held: Percents,
    louder_db: Callable[[Percents], float],
    is_safe: Callable[[Percents], bool] = lambda _: True,
    is_free: Callable[[Percents], bool] = lambda _: True,
) -> Apart:
    """The least loudness and pulsing, from these speeds up. percents: allowed ones.

    held: fans whose speed cannot be changed. louder_db: how much louder all fans get
    with these speeds. is_safe: whether every part stays as cool with them as it did.
    is_free: whether they also make no fan pulse at the other set of speeds.
    """

    def pairs(at: Percents) -> Sequence[Pulsing]:
        return pulsing({**held, **at})

    refused = False

    def safe(at: Percents) -> bool:
        nonlocal refused
        fine = is_safe(at)
        refused = refused or not fine
        return fine

    search = _Search(speeds, percents, pairs, louder_db, is_free)
    best = search.best(safe)
    left = _together(pairs(best))
    unchecked = False
    if left and refused:
        anyhow = search.best(lambda _: True)
        unchecked = _worth_db(pairs(anyhow)) < _worth_db(pairs(best))
    return Apart(
        best,
        {
            fan: tuple(
                one for one in pairs({**best, fan: percents[fan]}) if fan in one.fans
            )
            for fan in best
            if best[fan] > percents[fan]
        },
        left,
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


def louder_than(
    speeds: Mapping[str, Speeds], before: Percents
) -> Callable[[Percents], float]:
    """How much louder all of these fans are together than at these speeds."""

    def level(percents: Percents) -> float:
        return total_level(speeds[fan].levels[p] for fan, p in percents.items())

    before_db = level(before)
    return lambda percents: level(percents) - before_db


def none_moved(before: Percents, now: Percents, found: Sequence[Pulsing]) -> bool:
    """Whether all fans that pulse run as fast as before."""
    return all(now.get(fan) == before.get(fan) for pair in found for fan in pair.fans)


def most_louder_db(*, heard: bool) -> float:
    """What it may cost to end the pulsing of two fans."""
    return _HEARD_WORTH_DB if heard else _PREDICTED_WORTH_DB


def _together(pairs: Sequence[Pulsing]) -> tuple[Together, ...]:
    """One for all fans that pulse with each other, also by way of a third one."""
    groups: list[Together] = []
    for pair in pairs:
        percents = dict(zip(pair.fans, pair.percents, strict=True))
        heard, others = pair.heard, list[Together]()
        for group in groups:
            if group.percents.keys() & percents.keys():
                percents = {**group.percents, **percents}
                heard = heard or group.heard
            else:
                others.append(group)
        groups = [*others, Together(percents, heard)]
    return tuple(groups)


def _worth_db(pairs: Sequence[Pulsing]) -> float:
    """Of all that pulses. Fewer fans in a group are no gain, as it still pulses."""
    return sum(most_louder_db(heard=group.heard) for group in _together(pairs))


@dataclass(frozen=True)
class _Search:
    speeds: Mapping[str, Speeds]
    start: Percents
    pairs: FindPairs
    louder_db: Callable[[Percents], float]
    is_free: Callable[[Percents], bool]

    def best(self, is_safe: Callable[[Percents], bool]) -> dict[str, float]:
        """From the quietest up, only fans that pulse there get faster."""
        start = dict(self.start)
        found = self.pairs(start)
        at_first = _pairs_of(found)
        if not at_first:
            return start
        best, best_db = start, self.louder_db(start) + _worth_db(found)
        most_db = _most_db(at_first.values())
        order = count()
        waiting = [(self.louder_db(start), next(order), start)]
        seen = {tuple(start.values())}
        for _ in range(_MOST_TRIES):
            if not waiting:
                break
            louder_db, _, now = heapq.heappop(waiting)
            if now != start and not is_safe(now):
                continue
            found = self.pairs(now)
            left = _pairs_of(found)
            ended = [heard for pair, heard in at_first.items() if pair not in left]
            rated_db = louder_db + _worth_db(found)
            free = self._moved_are_free(now, found)
            if rated_db < best_db and louder_db <= _most_db(ended) and free:
                best, best_db = now, rated_db
            if not found and free:
                # The others are louder.
                break
            for faster in self._faster(now, found):
                key = tuple(faster.values())
                if key in seen:
                    continue
                seen.add(key)
                more_db = self.louder_db(faster)
                if more_db <= most_db:
                    heapq.heappush(waiting, (more_db, next(order), faster))
        return self._without_needless(best, is_safe)

    def _faster(
        self, now: Percents, found: Sequence[Pulsing]
    ) -> list[dict[str, float]]:
        fans = dict.fromkeys(fan for pair in found for fan in pair.fans)
        return [
            {**now, fan: percent}
            for fan in fans
            if fan in now
            for percent in self.speeds[fan].clear
            if percent > now[fan]
        ]

    def _without_needless(
        self, percents: dict[str, float], is_safe: Callable[[Percents], bool]
    ) -> dict[str, float]:
        """A fan that got faster first may not need it any more once another one did."""
        for fan, percent in self.start.items():
            back = {**percents, fan: percent}
            if back == percents or not is_safe(back):
                continue
            found = self.pairs(back)
            as_good = _worth_db(found) <= _worth_db(self.pairs(percents))
            if as_good and self._moved_are_free(back, found):
                percents = back
        return percents

    def _moved_are_free(self, now: Percents, found: Sequence[Pulsing]) -> bool:
        """No fan got faster only to go on pulsing, or to pulse with another one."""
        return none_moved(self.start, now, found) and self.is_free(now)


def _pairs_of(found: Sequence[Pulsing]) -> dict[frozenset[str], bool]:
    """Whether each was heard."""
    return {frozenset(pair.fans): pair.heard for pair in found}


def _most_db(heard: Iterable[bool]) -> float:
    """What all fans together may cost where these pairs end."""
    return max((most_louder_db(heard=one) for one in heard), default=0.0)
