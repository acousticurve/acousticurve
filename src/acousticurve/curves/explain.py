"""What the new curves do and why, in words for the user."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from .effects import Effect
from .speeds import FULL, Range, Speeds


def why(
    effects: Sequence[Effect],
    parts: Mapping[str, str],
    speeds: Speeds,
    needed: float,
    slowest: float,
    averaged: Mapping[str, int],
    names: Mapping[str, str],
) -> str:
    """parts: what each sensor measures, such as "the GPU". slowest: the speed that it
    has under load in any case. averaged: over how many seconds, for each sensor whose
    average the curves use. names: of the sensors."""
    most = sorted(effects, key=lambda e: (e.too_warm, e.degrees), reverse=True)
    followed = dict.fromkeys(parts[e.sensor] for e in most if e.matters)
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
    elif needed > max(speeds.quiet, slowest):
        text = (
            "Hardly cooled anything by itself in the test, but all fans together keep "
            f"your PC cool enough with this one at {needed:g}% under load."
        )
    else:
        text = (
            f"Hardly cooled anything in the test, so it stays at "
            f"{_range((speeds.quiet, needed))} until a part gets close to its limit."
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
    """A part can have several sensors, such as the hot spot of a GPU. Each is named if
    they are not all averaged over the same time."""
    times = {sensor: averaged.get(sensor) for sensor in sensors}
    if len({*times.values()}) == 1:
        times = {part: times[sensors[0]]}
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


def still_pulses(
    names: Sequence[str],
    percents: Sequence[float],
    when: str,
    more_db: float | None,
    *,
    heard: bool,
    unchecked: bool,
) -> str:
    """Two fans. when: they run at these speeds. more_db: how much louder all fans would
    be without that, None if no speeds avoid it."""
    if more_db is not None:
        why = (
            f"To avoid that, your fans would have to be about {more_db:.0f} dB louder, "
            "so these speeds stay."
        )
    elif unchecked:
        why = (
            "Faster speeds would avoid that, but a part could then get warmer than in "
            "the cooling test, so these speeds stay."
        )
    else:
        why = "No faster speeds were found that avoid that."
    return (
        f"{listed(names)} {'' if heard else 'may '}pulse together at "
        f"{listed(f'{percent:g}%' for percent in percents)}, their speeds {when}. {why}"
    )


def not_heated(names: Sequence[str]) -> str:
    them, limit = ("it", "its limit") if len(names) == 1 else ("them", "their limits")
    return (
        f"The test did not heat {listed(names)}, so how well your fans cool {them} is "
        f"not known. All fans with a new curve speed up close to {limit} and run at "
        "100% there."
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
