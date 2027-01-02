"""A cooling test's result as answers: which fan keeps which part cool."""

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from functools import wraps
from typing import Concatenate

from ..curves.few_cores import OnFewCores, on_few_cores
from ..fancontrol.board import is_board
from ..fancontrol.model import Readings
from ..fancontrol.warmth import by_part, part_of
from ..measure.board_sensors import (
    MATTERS_ON_BOARD_C,
    case_warmed_c,
    wrong_sensors,
)
from ..measure.cooling_model import (
    ALL_AT_FULL,
    ENDED_EARLY,
    ENDED_EARLY_0_0_1,
    LESS_LOAD,
    MATTERS_C,
    CoolingResult,
    CoolingStep,
    LeftOutStep,
    less_load,
)
from ..measure.cooling_resume import FULL, open_steps
from ..measure.cooling_time import estimate_range
from ..measure.cooling_together import compared_with, is_shared
from ..measure.drift import Drift
from ..profile.store import Profile
from ..units import format_temperature
from .heat import ON_BOARD, along_bar, heat_rows
from .pages import CoolingFan, HeatRow, Message
from .results import split_reason
from .state import hours_range_text, isolated, listed

_UNCHECKED = (
    "The new speeds were not checked",
    "The new speeds are not confirmed",
)
"""How the test's notes about that begin."""
_WARMED_C = 1.5
"""The PC did, from the start of the test to its end. Less can be chance."""
_WARMER_AT_THE_END = "at the end than at the start with the same fan speeds. The room"
"""In notes of 0.1.0, one for each sensor."""
_NO_MARK = -1.0
"""Along the bar of a temperature without a limit."""
_COOLER_C = 2.0
"""So far below every limit, slower fans make a difference that people hear."""


def _once[**P, T](
    calculate: Callable[Concatenate[CoolingResult, P], T],
) -> Callable[Concatenate[CoolingResult, P], T]:
    """Remembers the answers about the last result. The window asks 30 times a second,
    and a result never changes: the test makes a new one for each step."""
    last: tuple[CoolingResult, dict[object, T]] | None = None

    @wraps(calculate)
    def answer_for(result: CoolingResult, *args: P.args, **options: P.kwargs) -> T:
        nonlocal last
        known = last
        if known is None or known[0] is not result:
            answers: dict[object, T] = {}
            last = known = (result, answers)
        question = (args, tuple(sorted(options.items())))
        if question not in known[1]:
            known[1][question] = calculate(result, *args, **options)
        return known[1][question]

    return answer_for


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
    on_board: bool = False
    """By a sensor of the motherboard."""

    @property
    def matters(self) -> bool:
        return self.degrees >= (MATTERS_ON_BOARD_C if self.on_board else MATTERS_C)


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
    below_c: float = MATTERS_C
    """No other part got this much warmer."""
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


@_once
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
            on_board = is_board(sensor)
            if sensor not in result.limits and not on_board:
                # Such as that of a voltage regulator in the CPU.
                continue
            if sensor not in slow.temperatures or sensor not in fast.temperatures:
                continue
            degrees = slow.temperatures[sensor] - fast.temperatures[sensor]
            known = most.get(part)
            if known is None or degrees > known.degrees:
                others = FULL if than is None else before.asked
                most[part] = Warmer(
                    part, degrees, percent, slowest.settled, than, others, on_board
                )
    left = [
        _too_hot(one, names[one.sensor], spins_at)
        for one in result.left_out
        if one.fan == fan and one.why == "too-warm" and one.sensor in names
    ]
    fastest = {one.part: one for one in sorted(left, key=lambda one: one.percent)}
    first = min(most.values(), key=lambda w: w.percent, default=None)
    warmer = [w for w in most.values() if w.matters]
    is_less = any(w.degrees >= MATTERS_C for w in most.values() if not w.matters)
    return FanFinding(
        tuple(sorted(warmer, key=lambda w: -w.degrees)),
        None if first is None else first.percent,
        None if first is None else first.than,
        MATTERS_ON_BOARD_C if is_less else MATTERS_C,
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
    """Such as "GPU 4 °C and RAM 2 °C warmer at 40%. Motherboard: VRM 5 °C warmer at
    40%." Empty for one without any."""

    def at(percent: float, than: float | None) -> str:
        return f"{percent:.0f}%" + ("" if than is None else f" than at {than:.0f}%")

    texts: list[str] = []
    ordered = dict.fromkeys((w.on_board, w.percent, w.than) for w in found.warmer)
    for kind in sorted(ordered, key=lambda one: one[0]):
        on_board, percent, than = kind
        parts = [
            f"{w.part} {'' if w.settled else 'at least '}"
            f"{difference_text(w.degrees, fahrenheit=fahrenheit)}"
            for w in found.warmer
            if (w.on_board, w.percent, w.than) == kind
        ]
        where = "Motherboard: " if on_board else ""
        texts.append(f"{where}{listed(parts)} warmer at {at(percent, than)}.")
    if not found.warmer and found.percent is not None:
        least = difference_text(found.below_c, fahrenheit=fahrenheit)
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
    found = {f: finding(result, f) for f in result.plan.fans}
    matter = [f for f, one in found.items() if one.matters]
    least = difference_text(MATTERS_C, fahrenheit=fahrenheit)
    if not matter:
        most = max((one.below_c for one in found.values()), default=MATTERS_C)
        least = difference_text(most, fahrenheit=fahrenheit)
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


def why_not_checked(result: CoolingResult) -> str:
    """The test's own words, if it ran to its end without trying any new speeds."""
    return next((note for note in result.notes if note.startswith(_UNCHECKED[0])), "")


def without_new_speeds(result: CoolingResult) -> bool:
    """A test that could not calculate any. Then the note goes on with the error."""
    return why_not_checked(result).startswith(f"{_UNCHECKED[0]}. ")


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


_ONLY_ALL_CORES = (
    "The new speeds are only confirmed for all cores. If a few get your CPU above its "
    "limit, the new curves run the fans that cool it faster, up to 100%, and then all "
    "fans if that is not enough."
)


@_once
def few_cores_message(result: CoolingResult, *, fahrenheit: bool) -> Message | None:
    """If a few busy cores get the CPU to its limit, whatever the fans do. Or if nobody
    knows, as they were stopped below the limit of now."""
    found = on_few_cores(result)
    if found is None or found.room not in ("none", "unknown"):
        return None
    reached = format_temperature(found.reached_c, fahrenheit=fahrenheit)
    if found.room == "unknown":
        # Rounded up, it could look like the limit that it did not get to.
        reached = format_temperature(math.floor(found.reached_c), fahrenheit=fahrenheit)
        limit = format_temperature(found.limit_c, fahrenheit=fahrenheit)
        confirmed = "" if found.checked is None else f"{_ONLY_ALL_CORES} "
        return Message(
            "unknown",
            f"With only {busy_cores(found.cores)}, your CPU got to {reached} with all "
            "fans at 100%.",
            f"The test stopped this load there, so your limit of {limit} was not tried "
            f"with it. {confirmed}Many games keep only a few cores busy. A new test "
            "shows how hot your CPU gets then.",
        )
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
        text += f" {_ONLY_ALL_CORES}"
    return text


def few_cores_notes(result: CoolingResult, *, fahrenheit: bool) -> tuple[str, ...]:
    """Unless there is a message about it."""
    found = on_few_cores(result)
    if found is None or found.room in ("none", "unknown"):
        return ()
    return (_few_cores_note(found, fahrenheit=fahrenheit),)


def busy_cores(count: int) -> str:
    return "1 busy core" if count == 1 else f"{count} busy cores"


@_once
def notes(result: CoolingResult, *, fahrenheit: bool = False) -> tuple[str, ...]:
    found = [
        note
        for note in result.notes
        if not note.startswith(
            (ENDED_EARLY, ENDED_EARLY_0_0_1, ALL_AT_FULL, *_UNCHECKED)
        )
        and _WARMER_AT_THE_END not in note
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
    if about_the_start := _changed_since_the_start(result, fahrenheit=fahrenheit):
        found.append(about_the_start)
    return tuple(found)


def _changed_since_the_start(result: CoolingResult, *, fahrenheit: bool) -> str:
    degrees = case_warmed_c(result)
    if abs(degrees) < _WARMED_C:
        return ""
    about = difference_text(abs(degrees), fahrenheit=fahrenheit)
    return (
        f"Your PC was about {about} {'warmer' if degrees > 0 else 'cooler'} at the end "
        "of the test than at the start, with the same fan speeds. The results allow "
        "for that."
    )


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
    rows = tuple(replace(row, warm=False) for row in rows)
    return title, (*rows, *_without_limit(result, step, fahrenheit=fahrenheit))


def _without_limit(
    result: CoolingResult, step: CoolingStep, *, fahrenheit: bool
) -> tuple[HeatRow, ...]:
    """Those of the motherboard, which can do without."""
    wrong = wrong_sensors(result)
    sensors = [
        result.temperature(s)
        for s in step.temperatures
        if is_board(s) and s in result.names and s not in {*result.limits, *wrong}
    ]
    rows: list[HeatRow] = []
    for part, found in by_part(sensors):
        if part.is_hidden:
            continue
        hottest = max(step.temperatures[t.identifier] for t in found)
        rows.append(
            HeatRow(
                part.short,
                format_temperature(hottest, fahrenheit=fahrenheit),
                along_bar(hottest),
                _NO_MARK,
                "No limit",
                ", ".join(t.name for t in found),
                group=ON_BOARD,
            )
        )
    return tuple(rows)


def _part_names(result: CoolingResult) -> Mapping[str, str]:
    """Of each sensor. One of an unknown part counts if it has a limit, and one of the
    motherboard if it can be right."""
    names: dict[str, str] = {}
    wrong = wrong_sensors(result)
    for sensor, name in result.names.items():
        part = part_of(result.temperature(sensor))
        if part.is_hidden or sensor in wrong:
            continue
        if part.board is not None:
            names[sensor] = part.short if part.known else isolated(part.short)
        elif part.known:
            names[sensor] = part.short
        elif sensor in result.limits:
            names[sensor] = isolated(name)
    return names
