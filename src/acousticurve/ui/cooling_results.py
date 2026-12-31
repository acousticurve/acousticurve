"""A cooling test's result as answers: which fan keeps which part cool."""

from collections.abc import Mapping
from dataclasses import dataclass, replace

from ..curves.few_cores import OnFewCores, on_few_cores
from ..fancontrol.model import Readings
from ..fancontrol.warmth import part_of
from ..measure.cooling_model import (
    ALL_AT_FULL,
    ENDED_EARLY,
    ENDED_EARLY_0_0_1,
    LESS_LOAD,
    MATTERS_C,
    CoolingResult,
    LeftOutStep,
    less_load,
)
from ..measure.cooling_resume import FULL, open_steps
from ..measure.cooling_time import estimate_range
from ..measure.cooling_together import compared_with, is_shared
from ..measure.drift import Drift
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
_COOLER_C = 2.0
"""So far below every limit, slower fans make a difference that people hear."""


@dataclass(frozen=True)
class Warmer:
    """What a slower fan did to one part."""

    part: str
    degrees: float
    percent: float
    settled: bool
    than: float | None = None
    """The speed that this is compared with. None: 100%, as that of all other fans."""
    others: float = FULL
    """What the other fans in the test ran at, both times."""


@dataclass(frozen=True)
class TooHot:
    """A speed that was left out, because a part got above its limit."""

    part: str
    percent: float
    others: float = FULL
    """What the other fans in the test ran at."""


@dataclass(frozen=True)
class FanFinding:
    """What the test knows of one fan."""

    warmer: tuple[Warmer, ...] = ()
    """The parts to which it makes a difference, the largest first."""
    percent: float | None = None
    """The slowest speed that was measured."""
    than: float | None = None
    """What that is compared with, as for Warmer."""
    too_hot: tuple[TooHot, ...] = ()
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
    everything = Drift.of(result.steps, result.load_rises).corrected()
    steps = [s for s in everything if s.fan == fan]
    good = [s for s in steps if s.power_change != "disturbed"]
    names = _part_names(result)
    most: dict[str, Warmer] = {}
    for loads in dict.fromkeys(s.loads for s in good):
        slowest = min((s for s in good if s.loads == loads), key=lambda s: s.asked)
        before = compared_with(everything, slowest)
        if before is None:
            continue
        # The overheat protection may have held it faster than asked.
        percent = slowest.percents.get(fan, slowest.asked)
        than = before.percents.get(fan, FULL) if is_shared(before) else None
        slow, fast = slowest, before
        if than is not None and percent > than:
            # One that cannot run slower than the others was measured at 100% instead.
            percent, than = than, percent
            slow, fast = before, slowest
        for sensor, part in names.items():
            if sensor not in result.limits:
                # Such as that of a voltage regulator in the CPU.
                continue
            if sensor not in slow.temperatures or sensor not in fast.temperatures:
                continue
            degrees = slow.temperatures[sensor] - fast.temperatures[sensor]
            known = most.get(part)
            if known is None or degrees > known.degrees:
                others = FULL if than is None else before.asked
                most[part] = Warmer(
                    part, degrees, percent, slowest.settled, than, others
                )
    left = [
        _too_hot(one, names[one.sensor], spins_at)
        for one in result.left_out
        if one.fan == fan and one.why == "too-warm" and one.sensor in names
    ]
    fastest = {one.part: one for one in sorted(left, key=lambda one: one.percent)}
    first = min(most.values(), key=lambda w: w.percent, default=None)
    return FanFinding(
        tuple(
            sorted(
                (w for w in most.values() if w.degrees >= MATTERS_C),
                key=lambda w: -w.degrees,
            )
        ),
        None if first is None else first.percent,
        None if first is None else first.than,
        tuple(fastest.values()),
        disturbed=bool(steps) and not good,
    )


def _too_hot(left: LeftOutStep, part: str, spins_at: float) -> TooHot:
    ran_at = left.percents.get(left.fan)
    if ran_at is None:
        return TooHot(part, max(left.percent, spins_at))
    others = [p for fan, p in left.percents.items() if fan != left.fan]
    return TooHot(part, ran_at, min(others, default=FULL))


def finding_text(found: FanFinding, *, fahrenheit: bool) -> str:
    """Such as "GPU 4 °C and RAM 2 °C warmer at 40%." Empty for one without any."""

    def at(percent: float, than: float | None) -> str:
        return f"{percent:.0f}%" + ("" if than is None else f" than at {than:.0f}%")

    texts: list[str] = []
    for percent, than in dict.fromkeys((w.percent, w.than) for w in found.warmer):
        parts = [
            f"{w.part} {'' if w.settled else 'at least '}"
            f"{difference_text(w.degrees, fahrenheit=fahrenheit)}"
            for w in found.warmer
            if (w.percent, w.than) == (percent, than)
        ]
        texts.append(f"{listed(parts)} warmer at {at(percent, than)}.")
    if not found.warmer and found.percent is not None:
        least = difference_text(MATTERS_C, fahrenheit=fahrenheit)
        where = at(found.percent, found.than)
        texts.append(f"No part more than {least} warmer at {where}.")
    for hot in found.too_hot:
        others = "" if hot.others >= FULL else _with_others_at(hot.others)
        texts.append(f"{hot.part} got above its limit at {hot.percent:.0f}%{others}.")
    if found.is_empty and found.disturbed:
        texts.append("Not measured, because something else changed the load.")
    return " ".join(texts)


def _with_others_at(percent: float) -> str:
    return f", with the other fans at {percent:.0f}%"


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

    advice: what to do if a part got above its limit with them."""
    nearest = _nearest(result, fahrenheit=fahrenheit)
    if may_be_quieter(result):
        return Message(
            "unknown",
            "The new speeds are 100% for all fans.",
            "Slower fans may be enough. An earlier version of AcoustiCurve made this "
            'test and tried nothing in between. "Check the new speeds" does.',
        )
    if cooler := kept_cooler(result):
        return cooler
    if result.checked and (at_full := _why_at_full(result)):
        fact, why = split_reason(at_full)
        return Message("unknown", fact, f"{why} {nearest}".strip())
    if result.checked:
        return Message(
            "good",
            "The new speeds were tried together under load.",
            nearest,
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


def _why_at_full(result: CoolingResult) -> str:
    """The test's own sentences. Empty if slower fans were confirmed, or without any."""
    return next((n for n in result.notes if n.startswith(ALL_AT_FULL)), "")


def may_be_quieter(result: CoolingResult) -> bool:
    """By a version that did not look for the slowest speeds that are enough."""
    at_full = min(result.checked.values(), default=0.0) >= FULL
    return (at_full and not _why_at_full(result)) or kept_cooler(result) is not None


def kept_cooler(result: CoolingResult) -> Message | None:
    """If an earlier version confirmed speeds that keep every part well below its limit,
    although people let it get that warm."""
    if result.up_to_limits or min(result.checked.values(), default=FULL) >= FULL:
        return None
    shown = [step.temperatures for step in result.checks]
    room = [
        limit - max((t[s] for t in shown if s in t), default=limit)
        for s, limit in result.limits.items()
        if any(s in t for t in shown)
    ]
    if min(room, default=0.0) < _COOLER_C:
        return None
    return Message(
        "unknown",
        "These speeds keep every part some degrees below its limit.",
        "An earlier version of AcoustiCurve chose them. Slower fans may be enough for "
        'the limits that you set. "Check the new speeds" on the Cooling test page '
        "tries them.",
    )


def is_unconfirmed(result: CoolingResult) -> bool:
    """A part got above its limit with every speed that was tried."""
    return bool(why_unconfirmed(result))


def why_unconfirmed(result: CoolingResult) -> str:
    """The test's own sentence, with the name of that part. Empty without one."""
    if result.checked:
        return ""
    found = (note for note in result.notes if note.startswith(_UNCHECKED[1]))
    return next(found, "")


def _nearest(result: CoolingResult, *, fahrenheit: bool) -> str:
    """How close to the limits the last round got."""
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


def few_cores_message(result: CoolingResult, *, fahrenheit: bool) -> Message | None:
    """If a few busy cores get the CPU to its limit, whatever the fans do."""
    found = on_few_cores(result)
    if found is None or found.room != "none":
        return None
    reached = format_temperature(found.reached_c, fahrenheit=fahrenheit)
    least = "at least " if found.hotter_c is None else ""
    return Message(
        "unknown",
        f"With only {busy_cores(found.cores)}, your CPU reaches {least}{reached} even "
        "with all fans at 100%.",
        "Faster fans can't prevent that. Many games keep only a few cores busy. If one "
        "gets your CPU that hot, the new curves run your fans at up to 100%. With a "
        "higher limit for the CPU, they would run slower.",
    )


def _few_cores_note(found: OnFewCores, *, fahrenheit: bool) -> str:
    start = f"With only {busy_cores(found.cores)}, as in many games, your CPU"
    reached = format_temperature(found.reached_c, fahrenheit=fahrenheit)
    if found.room == "unknown":
        return (
            f"{start} got to at least {reached} with all fans at 100%. The test "
            "stopped that load there for the limit at that time, so nobody knows how "
            "hot it gets. Above its limit, the new curves run all fans at 100%."
        )
    if found.room == "little":
        limit = format_temperature(found.limit_c, fahrenheit=fahrenheit)
        return (
            f"{start} reaches {reached} even with all fans at 100%. That is close to "
            f"its limit of {limit}, so the new curves can then run your fans at nearly "
            "100%."
        )
    hotter = difference_text(found.hotter_c or 0.0, fahrenheit=fahrenheit)
    text = f"{start} gets {hotter} hotter than with all cores busy."
    if found.checked:
        text += " The new curves take that into account."
    elif found.checked is False:
        text += (
            " The new speeds are only confirmed for all cores. If a few get your CPU "
            "above its limit, the new curves run the fans that cool it faster, up to "
            "100%, and then all fans if that is not enough."
        )
    return text


def few_cores_notes(result: CoolingResult, *, fahrenheit: bool) -> tuple[str, ...]:
    """Unless there is a message about it."""
    found = on_few_cores(result)
    if found is None or found.room == "none":
        return ()
    return (_few_cores_note(found, fahrenheit=fahrenheit),)


def busy_cores(count: int) -> str:
    return "1 busy core" if count == 1 else f"{count} busy cores"


def notes(result: CoolingResult, *, fahrenheit: bool = False) -> tuple[str, ...]:
    found = [
        note
        for note in result.notes
        if not note.startswith(
            (ENDED_EARLY, ENDED_EARLY_0_0_1, ALL_AT_FULL, *_UNCHECKED)
        )
    ]
    less = less_load(result.load_shares)
    if less and not any(LESS_LOAD in note for note in found):
        found.insert(
            0,
            f"The test used {less}, because with more a part got above its limit "
            "even with all fans at 100%.",
        )
    found += few_cores_notes(result, fahrenheit=fahrenheit)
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
        full = [s for s in result.steps if s.fan is None and not is_shared(s)]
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
