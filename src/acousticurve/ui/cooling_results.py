"""A cooling test's result as answers: which fan keeps which part cool."""

from collections.abc import Mapping
from dataclasses import dataclass, replace

from ..fancontrol.model import Readings
from ..fancontrol.warmth import part_of
from ..measure.cooling_model import (
    ENDED_EARLY,
    ENDED_EARLY_0_0_1,
    LESS_LOAD,
    MATTERS_C,
    CoolingResult,
    CoolingStep,
    less_load,
)
from ..measure.cooling_resume import FULL, open_steps
from ..measure.cooling_time import estimate_range
from ..profile.store import Profile
from ..units import format_temperature
from .heat import heat_rows
from .pages import CoolingFan, HeatRow, Message
from .results import split_reason
from .state import hours_range_text, isolated, listed

_UNCHECKED = (
    "The new speeds were not checked",
    "The new speeds are not confirmed",
)
"""How the test's notes about that begin."""


@dataclass(frozen=True)
class Warmer:
    """What a slower fan did to one part."""

    part: str
    degrees: float
    percent: float
    settled: bool


@dataclass(frozen=True)
class FanFinding:
    """What the test knows of one fan."""

    warmer: tuple[Warmer, ...] = ()
    """The parts to which it makes a difference, the largest first."""
    percent: float | None = None
    """The slowest speed that was measured."""
    too_hot: tuple[tuple[str, float], ...] = ()
    """The parts that came close to their limit, and the speed that was left out."""
    disturbed: bool = False
    """There is no step that counts, as something else changed the load."""

    @property
    def matters(self) -> bool:
        return bool(self.warmer or self.too_hot)

    @property
    def is_empty(self) -> bool:
        return self.percent is None and not self.too_hot


def spins_from(sound: Profile) -> dict[str, float]:
    """The slowest speed at which each fan surely spins, by identifier. Without those of
    which nothing is known.

    It had an RPM, or it was heard. A fan is louder the faster it runs, so if the
    background noise masks one speed, what was heard at a slower one was not the fan.
    """
    found: dict[str, float] = {}
    for fan in sound.fans:
        steps = [s for s in fan.steps if s.steady] or fan.steps
        masked = max((s.percent for s in steps if s.at_background), default=-1.0)
        spins = [s.percent for s in steps if s.percent > masked]
        if any(s.rpm is not None for s in steps):
            spins = [s.percent for s in steps if s.rpm]
        if fan.identifier is not None and spins:
            found[fan.identifier] = min(spins)
    return found


def is_whole(result: CoolingResult) -> bool:
    """All steps are measured. The speeds together may still be missing."""
    return not open_steps(result.plan, result)


def finding(result: CoolingResult, fan: str, spins_at: float = 0.0) -> FanFinding:
    """spins_at: the slowest speed at which it surely spins. The test runs it no slower,
    but a speed that it left out is noted as it was planned."""
    steps = [s for s in result.steps if s.fan == fan]
    good = [s for s in steps if s.power_change != "disturbed"]
    names = _part_names(result)
    most: dict[str, Warmer] = {}
    for loads in dict.fromkeys(s.loads for s in good):
        slowest = min((s for s in good if s.loads == loads), key=lambda s: s.asked)
        full = _full_speed(result, slowest)
        if full is None:
            continue
        for sensor, part in names.items():
            if sensor not in result.limits:
                # Such as that of a voltage regulator in the CPU.
                continue
            if sensor not in slowest.temperatures or sensor not in full.temperatures:
                continue
            degrees = slowest.temperatures[sensor] - full.temperatures[sensor]
            known = most.get(part)
            if known is None or degrees > known.degrees:
                # The overheat protection may have held it faster than asked.
                percent = slowest.percents.get(fan, slowest.asked)
                most[part] = Warmer(part, degrees, percent, slowest.settled)
    left = {
        names[one.sensor]: max(one.percent, spins_at)
        for one in sorted(result.left_out, key=lambda one: one.percent)
        if one.fan == fan and one.why == "too-warm" and one.sensor in names
    }
    return FanFinding(
        tuple(
            sorted(
                (w for w in most.values() if w.degrees >= MATTERS_C),
                key=lambda w: -w.degrees,
            )
        ),
        min((w.percent for w in most.values()), default=None),
        tuple(left.items()),
        disturbed=bool(steps) and not good,
    )


def finding_text(found: FanFinding, *, fahrenheit: bool) -> str:
    """Such as "GPU 4 °C and RAM 2 °C warmer at 40%." Empty for one without any."""
    texts: list[str] = []
    for percent in dict.fromkeys(w.percent for w in found.warmer):
        parts = [
            f"{w.part} {'' if w.settled else 'at least '}"
            f"{difference_text(w.degrees, fahrenheit=fahrenheit)}"
            for w in found.warmer
            if w.percent == percent
        ]
        texts.append(f"{listed(parts)} warmer at {percent:g}%.")
    if not found.warmer and found.percent is not None:
        least = difference_text(MATTERS_C, fahrenheit=fahrenheit)
        texts.append(f"No part more than {least} warmer at {found.percent:g}%.")
    for part, percent in found.too_hot:
        texts.append(f"{part} got close to its limit at {percent:g}%.")
    if found.is_empty and found.disturbed:
        texts.append("Not measured, because something else changed the load.")
    return " ".join(texts)


def difference_text(celsius: float, *, fahrenheit: bool) -> str:
    """Between two temperatures, so without the 32 degrees."""
    if not fahrenheit:
        return f"{celsius:.0f} °C"
    degrees = celsius * 9 / 5
    return f"{degrees:.1f} °F" if degrees < 3 else f"{degrees:.0f} °F"


def answer(result: CoolingResult, *, fahrenheit: bool) -> tuple[str, str]:
    """For a whole test."""
    count = len(result.plan.fans)
    matter = [f for f in result.plan.fans if finding(result, f).matters]
    least = difference_text(MATTERS_C, fahrenheit=fahrenheit)
    text = f"A part got at least {least} warmer when one of them ran slower."
    if count == 1:
        name = isolated(result.fans.get(result.plan.fans[0], "This fan"))
        if matter:
            text = f"A part got at least {least} warmer when it ran slower."
            return f"{name} makes a difference", text
        text = f"No part got {least} warmer when it ran slower."
        return f"{name} makes little difference", text
    if not matter:
        text = f"No part got {least} warmer when one of them ran slower."
        return f"None of your {count} fans makes a difference on its own", text
    if len(matter) == count:
        return f"All {count} fans make a difference", text
    if len(matter) == 1:
        name = isolated(result.fans.get(matter[0], "One"))
        text = f"A part got at least {least} warmer when {name} ran slower."
        return f"1 of your {count} fans makes a difference", text
    return f"{len(matter)} of your {count} fans make a difference", text


def fan_rows(
    result: CoolingResult, *, fahrenheit: bool, spins: Mapping[str, float]
) -> tuple[CoolingFan, ...]:
    """The fan that makes the largest difference first. spins: as spins_from says."""
    found = {f: finding(result, f, spins.get(f, 0.0)) for f in result.plan.fans}

    def most(fan: str) -> float:
        if found[fan].too_hot:
            return float("inf")
        return max((w.degrees for w in found[fan].warmer), default=0.0)

    rows: list[CoolingFan] = []
    for fan in sorted(found, key=most, reverse=True):
        text = finding_text(found[fan], fahrenheit=fahrenheit) or "Not measured yet."
        name = result.fans.get(fan, fan)
        rows.append(CoolingFan(name, Message("none", "", text)))
    return tuple(rows)


def checked_message(
    result: CoolingResult, *, fahrenheit: bool, advice: str = ""
) -> Message:
    """Of a whole test: what came of the speeds together.

    advice: what to do if a part came too close to its limit with them."""
    if result.checked:
        return Message(
            "good",
            "The new speeds were tried together under load.",
            _nearest(result, fahrenheit=fahrenheit),
        )
    # The test says itself why it could not confirm any.
    if why := why_unconfirmed(result):
        return Message("problem", why, advice)
    for note in result.notes:
        if note.startswith(_UNCHECKED):
            return Message("problem", *split_reason(note))
    if result.checks:
        return Message(
            "problem",
            "The new speeds were tried together, but they are not confirmed.",
            "Check them again.",
        )
    left = hours_range_text(estimate_range(result.plan, result))
    return Message(
        "problem",
        "The new speeds have not been tried together yet.",
        f"That takes {left}. You can save new curves after it.",
    )


def is_unconfirmed(result: CoolingResult) -> bool:
    """A part came too close to its limit with every speed that was tried."""
    return bool(why_unconfirmed(result))


def why_unconfirmed(result: CoolingResult) -> str:
    """The test's own sentence, with the name of that part. Empty without one."""
    if result.checked:
        return ""
    found = (note for note in result.notes if note.startswith(_UNCHECKED[1]))
    return next(found, "")


def _nearest(result: CoolingResult, *, fahrenheit: bool) -> str:
    """How far below the limits the last round stayed."""
    if not result.checks:
        return ""
    shown = result.checks[-1].temperatures
    known = [(shown[s] - c, s) for s, c in result.limits.items() if s in shown]
    if not known:
        return ""
    _, sensor = max(known)
    part = part_of(result.temperature(sensor))
    reading = format_temperature(shown[sensor], fahrenheit=fahrenheit)
    limit = format_temperature(result.limits[sensor], fahrenheit=fahrenheit)
    name = part.in_text if part.known else isolated(part.name)
    text = f"Closest to its limit of {limit} was {name}, at {reading}."
    missing = [
        isolated(result.names[s])
        for s in result.limits
        if s not in shown and s in result.names
    ]
    if missing:
        text += f" There was no reading of {listed(missing)}."
    return text


def ended_early(result: CoolingResult) -> str:
    """Why, as saved with the result. Empty for a test that ran to its end."""
    for note in result.notes:
        for start in (ENDED_EARLY, ENDED_EARLY_0_0_1):
            if note.startswith(start):
                return note.removeprefix(start).strip() or start
    return ""


def notes(result: CoolingResult) -> tuple[str, ...]:
    found = [
        note
        for note in result.notes
        if not note.startswith((ENDED_EARLY, ENDED_EARLY_0_0_1, *_UNCHECKED))
    ]
    less = less_load(result.load_shares)
    if less and not any(LESS_LOAD in note for note in found):
        found.insert(
            0,
            f"The test used {less}, because with more a part got close to its limit "
            "even with all fans at 100%.",
        )
    if about_power := _without_power(result):
        found.append(about_power)
    return tuple(found)


def _without_power(result: CoolingResult) -> str:
    """It protects nothing, so the test goes on without."""
    loads = {load for step in result.steps for load in step.loads}
    sources = (("cpu", "the CPU", loads), ("gpu", "the GPU", loads & {"gpu"}))
    missing = [
        name
        for source, name, heated in sources
        if heated and not any(source in step.power_w for step in result.steps)
    ]
    if not missing:
        return ""
    return (
        f"There was no power reading for {listed(missing)}, so it is harder to notice "
        "if another program changed the load."
    )


def under_load(
    result: CoolingResult, *, fahrenheit: bool
) -> tuple[str, tuple[HeatRow, ...]]:
    """How hot each part got with the new speeds, or else at full speed. A title, and a
    row for each part."""
    step = result.checks[-1] if result.checked and result.checks else None
    title = "How hot your PC got with the new speeds"
    if step is None:
        title = "How hot your PC got with all fans at 100%"
        full = [s for s in result.steps if s.fan is None]
        if not full:
            return "", ()
        step = max(full, key=lambda s: len(s.loads))
    temperatures = [
        result.temperature(sensor, limit)
        for sensor, limit in result.limits.items()
        if sensor in step.temperatures
    ]
    rows = heat_rows(
        temperatures,
        Readings({}, {}, step.temperatures),
        fahrenheit=fahrenheit,
        limit_words="Your limit:",
    )
    # Hot is what the test was for, so nothing here is a warning.
    return title, tuple(replace(row, warm=False) for row in rows)


def _full_speed(result: CoolingResult, step: CoolingStep) -> CoolingStep | None:
    """The one that this step is compared with."""
    return next(
        (
            one
            for one in result.steps
            if one.fan is None
            and (one.part, one.loads) == (step.part, step.loads)
            and one.power_change != "disturbed"
            and min(one.percents.values(), default=FULL) >= FULL
        ),
        None,
    )


def _part_names(result: CoolingResult) -> Mapping[str, str]:
    """Of each sensor. One of an unknown part counts if it has a limit."""
    names: dict[str, str] = {}
    for sensor, name in result.names.items():
        part = part_of(result.temperature(sensor))
        if part.known:
            names[sensor] = part.short
        elif sensor in result.limits:
            names[sensor] = isolated(name)
    return names
