"""What the new curves do and why, in words for the user."""

from collections.abc import Iterable, Mapping, Sequence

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
