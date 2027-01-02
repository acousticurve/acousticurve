"""Which tones last, from one short look at the sound to the next.

A short look finds other chance peaks each time. A tone counts once it was there in most
looks for a while, and until it was gone for a while.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from .tones import Tone

LEAST_EXCESS_DB = 8.0
"""Enough for a tone that is known already, but not for a new one."""
_NEW_EXCESS_DB = 10.0
_SPAN_S = 2.0
"""If each look is at the last two seconds of sound, that makes four."""
_MOST = 0.7
"""Of the looks in that time."""
_GONE_S = 2.0
_NEAR_HZ, _NEAR = 2.5, 0.008
"""So close to where it was, it is the same tone: this much, or this share of it."""
_MOVES = 0.4
"""How much of each new look counts for its frequency and its level."""
_LOUDER_DB = 3.0
"""One tone takes the place of another only if it is louder by this much."""


@dataclass(frozen=True)
class Lasting:
    """A tone that was heard, and may last."""

    freq_hz: float
    level_db: float
    excess_db: float
    called_hz: float
    """Shown. It follows freq_hz only when that has clearly moved."""
    looks: tuple[tuple[float, bool], ...]
    """When, and whether it was there."""
    lasts: bool = False
    place: int | None = None
    """Among those that have a name, from 0. None: it has none."""

    @property
    def tone(self) -> Tone:
        return Tone(self.called_hz, self.level_db, self.excess_db)


def follow(
    known: Sequence[Lasting], tones: Sequence[Tone], at: float
) -> tuple[Lasting, ...]:
    """tones: all of this look, from LEAST_EXCESS_DB on. at: in seconds."""
    left = list(tones)
    now: list[Lasting] = []
    # Those that last come first, so that a chance peak beside one is not preferred.
    for one in sorted(known, key=lambda k: (not k.lasts, -k.level_db)):
        near = max(_NEAR_HZ, _NEAR * one.freq_hz)
        found = min(left, key=lambda t: abs(t.freq_hz - one.freq_hz), default=None)
        if found is not None and abs(found.freq_hz - one.freq_hz) <= near:
            left.remove(found)
        else:
            found = None
        if (seen := _seen(one, found, at, near)) is not None:
            now.append(seen)
    new = [t for t in left if t.excess_db >= _NEW_EXCESS_DB]
    return (
        *now,
        *(
            Lasting(t.freq_hz, t.level_db, t.excess_db, t.freq_hz, ((at, True),))
            for t in new
        ),
    )


def _seen(one: Lasting, found: Tone | None, at: float, near: float) -> Lasting | None:
    """None: it is gone."""
    looks = (*one.looks, (at, found is not None))
    there = [when for when, was_there in looks if was_there]
    if at - there[-1] >= _GONE_S:
        return None
    # One look from before the span, to know that it was looked for all that time.
    while len(looks) > 1 and looks[1][0] <= at - _SPAN_S:
        looks = looks[1:]
    share = sum(was_there for _, was_there in looks) / len(looks)
    whole = looks[0][0] <= at - _SPAN_S
    if not one.lasts and len(looks) > 2 and share < 0.5:
        return None
    one = replace(one, looks=looks, lasts=one.lasts or (whole and share >= _MOST))
    if found is None:
        return one
    freq = one.freq_hz + _MOVES * (found.freq_hz - one.freq_hz)
    moved = abs(freq - one.called_hz) > near / 2
    return replace(
        one,
        freq_hz=freq,
        level_db=one.level_db + _MOVES * (found.level_db - one.level_db),
        excess_db=found.excess_db,
        called_hz=freq if moved or not one.lasts else one.called_hz,
    )


def name_loudest(known: Sequence[Lasting], most: int) -> tuple[Lasting, ...]:
    """Give a name to so many of those that last. Two that are almost equally loud do
    not take turns, neither for a name nor for the order."""
    shown = sorted(
        (k for k in known if k.place is not None), key=lambda k: k.place or 0
    )
    others = [k for k in known if k.lasts and k.place is None]
    for one in sorted(others, key=lambda k: -k.level_db):
        if len(shown) >= most:
            weakest = min(shown, key=lambda k: k.level_db)
            if one.level_db <= weakest.level_db + _LOUDER_DB:
                break
            shown.remove(weakest)
        at = (i for i, k in enumerate(shown) if k.level_db < one.level_db)
        shown.insert(next(at, len(shown)), one)
    for last in range(len(shown) - 1, 0, -1):
        for i in range(last):
            if shown[i + 1].level_db > shown[i].level_db + _LOUDER_DB:
                shown[i], shown[i + 1] = shown[i + 1], shown[i]
    places = {id(k): i for i, k in enumerate(shown)}
    return tuple(replace(k, place=places.get(id(k))) for k in known)


def named(known: Sequence[Lasting]) -> tuple[Tone, ...]:
    """The loudest first."""
    shown = [(k.place, k.tone) for k in known if k.place is not None]
    return tuple(tone for _, tone in sorted(shown, key=lambda one: one[0]))
