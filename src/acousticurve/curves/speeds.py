"""At which speeds a fan may run, from its sound test."""

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace

from ..analysis import FanResult, StepResult

FULL = 100.0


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
    hums_everywhere: bool = False


def usable_speeds(fan: FanResult, slowest_cooled: float) -> Speeds:
    """slowest_cooled: its slowest speed in the cooling test.

    Without a speed signal, a slower one might mean a fan that stands still unnoticed.
    """
    steps = [s for s in fan.steps if s.steady] or fan.steps
    if any(s.rpm for s in steps):
        turning = [s for s in steps if s.rpm is None or s.rpm > 0]
    else:
        turning = [s for s in steps if s.percent >= slowest_cooled] or steps
    good = [s for s in turning if not _hums(fan, s.percent)]
    hums_everywhere = not good
    usable = good or turning

    faintest = min(s.level_db for s in usable)

    def loudness(step: StepResult) -> tuple[float, float]:
        # The room hides these alike; their levels differ only by the room's noise.
        level = faintest if step.at_background else step.level_db
        return level, step.percent

    quiet = min(usable, key=loudness).percent
    levels = {s.percent: s.level_db for s in usable if s.percent >= quiet}
    levels[FULL] = _full_level(steps)
    gaps = () if hums_everywhere else _gaps(fan, sorted(levels))
    return Speeds(quiet, tuple(sorted(levels)), gaps, levels, hums_everywhere)


def at_least(speeds: Speeds, percent: float) -> Speeds:
    """Without the slower ones. Full speed is always left."""
    levels = {p: db for p, db in speeds.levels.items() if p >= percent}
    return replace(speeds, allowed=tuple(sorted(levels)), levels=levels)


def total_level(levels_db: Iterable[float]) -> float:
    """Of several fans together."""
    return 10 * math.log10(sum(power(level) for level in levels_db))


def power(level_db: float) -> float:
    return math.pow(10, level_db / 10)


def _hums(fan: FanResult, percent: float) -> bool:
    return any(b.low_percent <= percent <= b.high_percent for b in fan.bad)


def _gaps(fan: FanResult, allowed: list[float]) -> tuple[Gap, ...]:
    """They reach to the next good speeds, as nobody measured where the hum starts."""
    gaps: list[Gap] = []
    for bad in fan.bad:
        below = [p for p in allowed if p < bad.low_percent]
        above = [p for p in allowed if p > bad.high_percent]
        if below:
            gaps.append(Gap(max(below), min(above, default=FULL)))
    return tuple(sorted(gaps, key=lambda gap: gap.low))


def _full_level(steps: list[StepResult]) -> float:
    """Measured, or from the fastest speed: fans gain 50 dB for ten times the speed."""
    fastest = max(steps, key=lambda s: s.percent)
    return fastest.level_db + 50 * math.log10(FULL / max(fastest.percent, 1))
