"""When a part of the PC is too warm to slow its fans, and what people call it."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .guards import GUARD_BAND_C, device_of, is_believable
from .model import Temperature
from .options import DRIVE

NO_CPU_HELP = (
    "The test slows your fans, so it has to see that the CPU stays cool. In "
    "FanControl's settings, check that the source CPU is switched on, and restart "
    "FanControl."
)


@dataclass(frozen=True)
class Part:
    name: str
    short: str
    in_text: str
    """Within a sentence, such as "the graphics card"."""
    known: bool = True
    source: Literal["cpu", "gpu"] | None = None
    """What a load can warm."""


_PARTS = (
    (
        r"gpu|nvapi|adlx",
        Part("Graphics card", "Graphics", "the graphics card", source="gpu"),
    ),
    # Not a file, which shows what some program once wrote into it.
    (r"^(?!File/).*cpu", Part("CPU", "CPU", "the CPU", source="cpu")),
    (r"memory|dimm", Part("Memory", "Memory", "the memory")),
    (f"^{DRIVE.pattern}", Part("Drive", "Drive", "the drive")),
)
_ORDER = ("CPU", "Graphics card", "Memory", "Drive")


def part_of(temperature: Temperature) -> Part:
    for pattern, part in _PARTS:
        if re.search(pattern, temperature.identifier, re.IGNORECASE):
            return part
    name = temperature.name
    return Part(name, name, name, known=False)


def by_part(
    temperatures: Sequence[Temperature],
) -> list[tuple[Part, list[Temperature]]]:
    """Those of a known part first, in the order in which people want to see them."""
    groups: dict[Part, list[Temperature]] = {}
    for temperature in temperatures:
        groups.setdefault(part_of(temperature), []).append(temperature)

    def place(part: Part) -> int:
        return _ORDER.index(part.name) if part.known else len(_ORDER)

    return [(part, groups[part]) for part in sorted(groups, key=place)]


def processors(temperatures: Sequence[Temperature]) -> list[str]:
    """The sensor of each whole processor: its first one, as the user's curves can use
    more of its sensors."""
    first: dict[str, str] = {}
    for temperature in temperatures:
        if part_of(temperature).source == "cpu":
            identifier = temperature.identifier
            first.setdefault(device_of(identifier), identifier)
    return [*first.values()]


def why_unprotected(
    temperatures: Sequence[Temperature], values: Mapping[str, float | None]
) -> str | None:
    """Why no test can start, for the user; NO_CPU_HELP says what to do.

    Others than the processor may show nothing, as a graphics card does while it sleeps.
    """
    shown = [values.get(identifier) for identifier in processors(temperatures)]
    if not shown or None in shown:
        return "FanControl shows no CPU temperature."
    if not all(is_believable(value) for value in shown):
        return "FanControl shows a CPU temperature that cannot be right."
    return None


def ended_by_heat(temperature: Temperature) -> str:
    return (
        f"The test ended, because {part_of(temperature).in_text} got too warm. "
        "Close heavy programs, let the PC cool down and start again."
    )


def starts_below_c(temperature: Temperature) -> float:
    """A test starts only below this, where the guard would act."""
    return temperature.limit_c - GUARD_BAND_C


def too_warm(temperature: Temperature, celsius: float | None) -> bool:
    return celsius is not None and celsius >= starts_below_c(temperature)
