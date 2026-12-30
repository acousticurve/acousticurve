"""At which speeds a fan may run, from its sound test."""

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from ..analysis import FanResult, StepResult

FULL = 100.0

type Range = tuple[float, float]
"""The slowest and the fastest percent of it."""


@dataclass(frozen=True)
class Gap:
    """Between two good speeds, with humming in between."""

    low: float
    high: float


@dataclass(frozen=True)
class Speeds:
    quiet: float
    allowed: tuple[float, ...]
    """Measured ones without humming, from the quiet speed up, and always full speed."""
    gaps: tuple[Gap, ...]
    levels: Mapping[float, float]
    """Loudness in dB at each allowed speed."""
    skips: tuple[Range, ...] = ()
    """What lies in the gaps: where it was heard to hum, or what the user skips."""
    hums_everywhere: bool = False
    clear: tuple[float, ...] = ()
    """The allowed ones that were measured, and at which nothing hums or is skipped."""


def usable_speeds(
    fan: FanResult,
    slowest_cooled: float,
    starts_at: float = 0.0,
    unwanted: Sequence[Range] = (),
) -> Speeds:
    """slowest_cooled: the slowest speed about which the cooling test tells enough.

    starts_at: FanControl's Start %. A fan that is stopped, as after Windows starts, may
    not start at a slower speed.

    unwanted: speeds that the user has FanControl skip.
    """
    steps = [s for s in fan.steps if s.steady] or fan.steps
    turning = [s for s in _turning(steps, slowest_cooled) if s.percent >= starts_at]
    humming = [(b.low_percent, b.high_percent) for b in fan.bad]
    clear = [s for s in turning if not _inside(humming, s.percent)]
    wanted = [s for s in clear if not _inside(unwanted, s.percent)]
    usable = wanted or clear or turning
    if not usable:
        return Speeds(FULL, (FULL,), (), {FULL: _full_level(steps)})

    faintest = min(s.level_db for s in usable)

    def loudness(step: StepResult) -> tuple[float, float]:
        # The room hides these alike; their levels differ only by the room's noise.
        level = faintest if step.at_background else step.level_db
        return level, step.percent

    quiet = min(usable, key=loudness).percent
    levels = {s.percent: s.level_db for s in usable if s.percent >= quiet}
    levels[FULL] = _full_level(steps)
    skipped = _merged([*humming, *unwanted] if wanted else humming if clear else [])
    return Speeds(
        quiet,
        tuple(sorted(levels)),
        _gaps(skipped, sorted(levels)),
        levels,
        tuple((low, high) for low, high in skipped if quiet < low < FULL),
        not clear,
        tuple(sorted(s.percent for s in wanted if s.percent >= quiet)),
    )


def _turning(steps: Sequence[StepResult], slowest_cooled: float) -> list[StepResult]:
    """Those at which it surely spins: it has an RPM, or it was heard.

    A fan is louder the faster it runs. So if the background noise masks one speed, what
    was heard at a slower one was not the fan.
    """
    masked = max((s.percent for s in steps if s.at_background), default=-1.0)
    heard = [s for s in steps if s.percent > masked]
    if any(s.rpm for s in steps):
        return [s for s in steps if s.rpm or (s.rpm is None and s in heard)]
    return [s for s in heard if s.percent >= slowest_cooled] or heard


def next_from(speeds: Speeds, percent: float) -> float:
    """The slowest allowed speed that is not slower than this."""
    return min((p for p in speeds.allowed if p >= percent), default=FULL)


def at_least(speeds: Speeds, percent: float) -> Speeds:
    """Without the slower ones. Full speed is always left."""
    levels = {p: db for p, db in speeds.levels.items() if p >= percent}
    clear = tuple(p for p in speeds.clear if p >= percent)
    return replace(speeds, allowed=tuple(sorted(levels)), levels=levels, clear=clear)


def total_level(levels_db: Iterable[float]) -> float:
    """Of several fans together."""
    return 10 * math.log10(sum(power(level) for level in levels_db))


def power(level_db: float) -> float:
    return math.pow(10, level_db / 10)


def _inside(ranges: Sequence[Range], percent: float) -> bool:
    return any(low <= percent <= high for low, high in ranges)


def _merged(ranges: Sequence[Range]) -> list[Range]:
    """In order, and as one where they overlap."""
    merged: list[Range] = []
    for low, high in sorted(ranges):
        if merged and low <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(high, merged[-1][1]))
        else:
            merged.append((low, high))
    return merged


def _gaps(skipped: Sequence[Range], allowed: list[float]) -> tuple[Gap, ...]:
    """They reach to the next good speeds, as nobody measured where the hum starts."""
    gaps: dict[Gap, None] = {}
    for low, high in skipped:
        below = [p for p in allowed if p < low]
        above = [p for p in allowed if p > high]
        if below:
            gaps[Gap(max(below), min(above, default=FULL))] = None
    return tuple(gaps)


def _full_level(steps: list[StepResult]) -> float:
    """Measured, or from the fastest speed: fans gain 50 dB for ten times the speed."""
    fastest = max(steps, key=lambda s: s.percent)
    return fastest.level_db + 50 * math.log10(FULL / max(fastest.percent, 1))
