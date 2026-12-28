"""When a part of the PC is too warm to slow its fans, and what people call it."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .guards import GUARD_BAND_C
from .model import Temperature

NO_TEMPERATURE = (
    "FanControl shows no processor or graphics card temperature, and your "
    "curves use no other temperature, so the fans cannot be slowed safely."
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
    (r"cpu", Part("CPU", "CPU", "the CPU", source="cpu")),
    (r"memory|dimm", Part("Memory", "Memory", "the memory")),
)


def part_of(temperature: Temperature) -> Part:
    for pattern, part in _PARTS:
        if re.search(pattern, temperature.identifier, re.IGNORECASE):
            return part
    name = temperature.name
    return Part(name, name, name, known=False)


def nothing_to_watch(
    temperatures: Sequence[Temperature], values: Mapping[str, float | None]
) -> str | None:
    """Why no test can start, for the user.

    The processor has to show a temperature. Others may show none, as a graphics card
    does while it sleeps, as long as one is left to watch.
    """
    if not temperatures:
        return NO_TEMPERATURE
    silent = [t for t in temperatures if values.get(t.identifier) is None]
    processor = next((t for t in silent if part_of(t).source == "cpu"), None)
    if processor is None and len(silent) < len(temperatures):
        return None
    name = part_of(processor or silent[0]).in_text
    return (
        f"{name[0].upper()}{name[1:]} shows no temperature right now, "
        "so the fans cannot be slowed safely."
    )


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
