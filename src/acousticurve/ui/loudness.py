"""How loud the fans are, in words: only what was measured, and in whole dB."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from ..analysis import FanResult, StepResult
from ..measure.soundtest import CHANGED_DB
from ..profile.store import Profile
from .state import listed, ranges_text

type Ranges = list[tuple[float, float]]

NO_SIGNAL_DB = -150.0
"""Lower than any microphone's own noise: that step was muted."""
_FULL = 100.0
_SLOWER = (80.0, 60.0, 40.0)


@dataclass(frozen=True)
class _Difference:
    db: float
    """Above 0 if the first is louder."""
    at_least: bool
    """The room hides the quieter one."""

    @property
    def alike(self) -> bool:
        return abs(self.db) < CHANGED_DB

    @property
    def size(self) -> str:
        if self.at_least:
            return f"at least {math.floor(abs(self.db))} dB"
        return f"{abs(self.db):.0f} dB"


def fan_loudness(profile: Profile, fan: FanResult) -> str:
    """At its fastest speed, and where the room hides it."""
    hidden = hidden_where(fan)
    others = "background noise" if fan.alone else "the other fans"
    masked = f"it is masked by {others}."
    hides = f"{hidden[0].upper()}{hidden[1:]}, {masked}" if hidden else ""
    return f"{at_the_fastest(profile, fan)} {hides}".strip()


def at_the_fastest(profile: Profile, fan: FanResult) -> str:
    steps = heard(fan)
    if not steps or steps[-1].at_background:
        return ""
    fastest = steps[-1]
    where = _at(fastest.percent)
    if not fastest.steady:
        return f"The recording {where} was disturbed by noise."
    where = f"{where[0].upper()}{where[1:]}"
    known: list[str] = []
    if profile.loudness_compares:
        if profile.dba_offset_db is not None:
            level = fastest.level_db + profile.dba_offset_db
            known.append(f"{level:.0f} dB(A) (estimated)")
        if profile.room_db is not None:
            above = round(fastest.level_db - profile.room_db)
            louder = f"{above} dB above" if above > 0 else "no louder than"
            known.append(
                f"{louder} {'background noise' if fan.alone else 'the other fans'}"
            )
    if not known:
        slowest = steps[0]
        itself = compared(fastest, slowest, _at(slowest.percent))
        return f"{where}: {itself}." if itself else ""
    return f"{where}: {', '.join(known)}."


def loudest_fan(profile: Profile) -> str:
    """Empty unless one stands out by more than two recordings of one fan differ."""
    if not profile.loudness_compares:
        return ""
    full = [
        (step, fan.name)
        for fan in profile.fans
        if (step := _step(fan, _FULL)) is not None and _is_known(step)
    ]
    if len(full) < 2:
        return ""
    (first, name), (second, other) = sorted(
        full, key=lambda one: one[0].level_db, reverse=True
    )[:2]
    found = _difference(first, second)
    if found is None or found.alike:
        return ""
    whole = len(full) == len(profile.fans) and not profile.remaining
    where = "At full speed,"
    if not whole:
        where = f"Of the {len(full)} fans measured at full speed,"
    return (
        f"{where} {name} is the loudest fan at the microphone, {found.size} louder "
        f"than {other}."
    )


def slower_text(fan: FanResult, hums: Ranges) -> str:
    """How much quieter it is at some slower speeds that do not hum."""
    full = _step(fan, _FULL)
    saved: list[str] = []
    for percent in _SLOWER:
        slower = _step(fan, percent)
        if full is None or slower is None or within(percent, hums):
            continue
        found = _difference(full, slower)
        if found is None or found.alike or found.db < 0:
            continue
        quieter = "" if saved else " quieter"
        saved.append(f"{found.size}{quieter} at {percent:g}%")
        if found.at_least:
            break
    return f"Compared with full speed, it is {listed(saved)}." if saved else ""


def compared(step: StepResult, other: StepResult, name: str = "") -> str:
    """Such as "7 dB louder than at 40%". Empty where it is not known.

    name: what to call the other.
    """
    found = _difference(step, other)
    if found is None:
        return ""
    if found.alike:
        return f"about as loud as {name}" if name else "about as loud"
    text = f"{found.size} {'louder' if found.db > 0 else 'quieter'}"
    return f"{text} than {name}" if name else text


def hidden_where(fan: FanResult) -> str:
    """Such as "up to 35%". Empty if the room hides it nowhere. A hum was heard, also
    where the whole sound is no louder than the room."""
    steps = heard(fan)
    hums = [(b.low_percent, b.high_percent) for b in fan.bad]
    hides = [s.at_background and not within(s.percent, hums) for s in steps]
    hidden = runs([(s.percent, h) for s, h in zip(steps, hides, strict=True)])
    if not hidden:
        return ""
    if all(hides):
        return "at every measured speed"
    (low, high), *others = hidden
    if low == steps[0].percent < high and not others:
        return f"up to {high:g}%"
    return f"at {ranges_text(hidden)}"


def heard(fan: FanResult) -> list[StepResult]:
    return [s for s in fan.steps if s.level_db > NO_SIGNAL_DB]


def within(percent: float, ranges: Ranges) -> bool:
    return any(low <= percent <= high for low, high in ranges)


def runs(steps: Sequence[tuple[float, bool]]) -> Ranges:
    """The speeds marked True, neighbours together."""
    found: Ranges = []
    previous = False
    for percent, marked in steps:
        if marked:
            start = found.pop()[0] if previous else percent
            found.append((start, percent))
        previous = marked
    return found


def _difference(step: StepResult, other: StepResult) -> _Difference | None:
    """None where it is not known: a level that the room hides is only a limit."""
    if not (_is_known(step) and _is_known(other)):
        return None
    db = step.level_db - other.level_db
    louder, quieter = (step, other) if db >= 0 else (other, step)
    found = _Difference(db, quieter.at_background)
    if louder.at_background or (found.at_least and found.alike):
        return None
    return found


def _is_known(step: StepResult) -> bool:
    return step.steady and step.level_db > NO_SIGNAL_DB


def _step(fan: FanResult, percent: float) -> StepResult | None:
    return next((s for s in fan.steps if s.percent == percent), None)


def _at(percent: float) -> str:
    return "at full speed" if percent == _FULL else f"at {percent:g}%"
