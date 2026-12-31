"""What the new curves do and why, in words for the user."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from .effects import Effect
from .speeds import FULL, Range, Speeds

_MOST_SENSORS = 3
"""Of one part, to be named one by one."""


ABOVE_A_LIMIT = "a part gets above its limit"
NOT_HEATED_WARMER = "a part that the test did not heat gets warmer"


def why(
    effects: Sequence[Effect],
    follows: Collection[str],
    parts: Mapping[str, str],
    speeds: Speeds,
    needed: float,
    cools_at: float | None,
    averaged: Mapping[str, int],
    names: Mapping[str, str],
    *,
    until: str,
    on_board: Collection[str] = (),
) -> str:
    """follows: the sensors for which it speeds up. parts: what each sensor measures,
    such as "the GPU". cools_at: the speed that the PC needs of it under load, None if
    that is no more than it has in any case; needed can be faster, so that fans do not
    pulse. averaged: over how many seconds, for each sensor whose average the curves
    use. names: of the sensors. until: what makes a fan faster that
    hardly cooled anything. on_board: the parts of the motherboard without a limit that
    it cools."""
    most = sorted(effects, key=lambda e: (e.too_warm, e.degrees), reverse=True)
    followed = dict.fromkeys(parts[e.sensor] for e in most if e.sensor in follows)
    if speeds.quiet >= FULL:
        text = "Always runs at 100%."
    elif followed:
        text = f"Follows {listed(followed)}."
        each: list[str] = []
        for part in followed:
            sensors = [e.sensor for e in effects if parts[e.sensor] == part]
            each += _averages(part, sensors, averaged, names)
        if each:
            text += (
                f" Uses the average temperature {listed(each)}, to smooth out short "
                "spikes."
            )
    elif on_board and cools_at is None:
        text = (
            f"Only cooled parts of your motherboard that have no limit "
            f"({listed(on_board)}), so it stays at {speeds.quiet:g}% until {until}."
        )
    elif cools_at is not None:
        text = (
            "Hardly cooled anything by itself in the test, but all fans together keep "
            f"your PC cool enough with this one at {cools_at:g}% under load."
        )
    else:
        text = (
            "Hardly cooled anything in the test, so it stays at "
            f"{speeds.quiet:g}% until {until}."
        )
    if speeds.skips:
        text += f" Skips {listed(map(_range, speeds.skips))}."
    return text


def _averages(
    part: str,
    sensors: Sequence[str],
    averaged: Mapping[str, int],
    names: Mapping[str, str],
) -> list[str]:
    """A part can have several sensors, such as the hot spot of a GPU. A few are named
    if they are not all averaged over the same time."""
    times = {sensor: averaged.get(sensor) for sensor in sensors}
    if len({*times.values()}) == 1:
        times = {part: times[sensors[0]]}
    known = sorted(seconds for seconds in times.values() if seconds is not None)
    if len(known) > _MOST_SENSORS:
        return [f"of {part}'s sensors over {known[0]} to {known[-1]} seconds"]
    return [
        f"of {names.get(one, one)} over {seconds} seconds"
        for one, seconds in times.items()
        if seconds is not None
    ]


@dataclass(frozen=True)
class Faster:
    """One of the speeds at which a fan rests, if it would pulse with others there."""

    before: float
    after: float
    others: tuple[str, ...]
    """Their names."""
    heard: bool
    """False: only calculated from the tones of each."""


def runs_faster(cool: Faster | None, load: Faster | None) -> str:
    """cool: while the PC is cool. Empty if neither speed had to change."""
    if cool is None and load is None:
        return ""
    if cool is not None and load is not None:
        if (cool.before, cool.after) == (load.before, load.after):
            return f" Runs at {_instead(cool)}, {_because(cool)}."
        if cool.others == load.others and cool.heard == load.heard:
            return (
                f" Runs at {_instead(cool)} while your PC is cool, and at "
                f"{_instead(load)} under load, {_because(cool)}."
            )
    text = ""
    if cool is not None:
        text += f" Runs at {_instead(cool)} while your PC is cool, {_because(cool)}."
    if load is not None:
        text += f" Runs at {_instead(load)} under load, {_because(load)}."
    return text


def _instead(change: Faster) -> str:
    return f"{change.after:g}% instead of {change.before:g}%"


def _because(change: Faster) -> str:
    would = "would" if change.heard else "may"
    return f"because it {would} pulse with {listed(change.others)}"


@dataclass(frozen=True)
class StillPulsing:
    names: Sequence[str]
    """Of the fans. Two can have the same one."""
    percents: Sequence[float]
    """Their speeds, in the same order."""
    when: str
    """They run at these speeds."""
    heard: bool
    most_db: float
    """How much louder all fans may get to end it."""
    unchecked: bool


def still_pulses(times: Sequence[StillPulsing]) -> str:
    """The same fans, while the PC is cool, under load or both. Heard at both or at
    neither."""
    first = times[0]
    at = [
        f"{listed(f'{percent:g}%' for percent in one.percents)} {one.when}"
        for one in times
    ]
    if any(one.unchecked for one in times):
        why = (
            "Faster speeds would avoid that, but a part could then get warmer than in "
            "the cooling test, so these speeds stay."
        )
    else:
        why = (
            "Nothing was found that avoids it without making your fans more than "
            f"{first.most_db:g} dB louder or one of them hum, so these speeds stay."
        )
    may = "" if first.heard else "may "
    return (
        f"{listed(first.names)} {may}pulse together: at {', and at '.join(at)}. {why}"
    )


def not_heated(names: Sequence[str]) -> str:
    them, limit = ("it", "its limit") if len(names) == 1 else ("them", "their limits")
    return (
        f"The test did not heat {listed(names)}, so how well your fans cool {them} is "
        f"not known. All fans with a new curve speed up close to {limit} and run at "
        "100% a little above that."
    )


def only_warmed(names: Sequence[str], *, confirmed: bool) -> str:
    """By the heat of other parts. confirmed: the new speeds, tried together."""
    if len(names) == 1:
        it, they, limit, own = "it", "it", "its limit", "its own"
    else:
        it, they, limit, own = "them", "they", "their limits", "their own"
    keep = (
        f"The new speeds keep {it} from getting warmer than {limit} with that heat."
        if confirmed
        else f"That the new speeds are enough for {it} is not confirmed."
    )
    return (
        f"The test had no load for {listed(names)}, only the heat of other parts. "
        f"{keep} With a load of {own}, "
        f"{they} can get hotter. The fans that cool {it} then speed up close to "
        f"{limit} and run at 100% a little above that."
    )


def part_of_full_load(less: str) -> str:
    """less: how much ran, as less_load says it."""
    return (
        f"The test used {less}, because a part got too hot with more. Under a full "
        "load, your fans run faster than planned here."
    )


def listed(names: Iterable[str]) -> str:
    *first, last = names
    return f"{', '.join(first)} and {last}" if first else last


def _range(skipped: Range) -> str:
    low, high = skipped
    return f"{low:g}%" if low == high else f"{low:g} to {high:g}%"
