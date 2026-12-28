"""When a part of the PC is too warm to slow its fans, and what people call it."""

import re
from dataclasses import dataclass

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


_PARTS = (
    (r"gpu|nvapi|adlx", Part("Graphics card", "Graphics", "the graphics card")),
    (r"cpu", Part("CPU", "CPU", "the CPU")),
    (r"memory|dimm", Part("Memory", "Memory", "the memory")),
)


def part_of(temperature: Temperature) -> Part:
    for pattern, part in _PARTS:
        if re.search(pattern, temperature.identifier, re.IGNORECASE):
            return part
    name = temperature.name
    return Part(name, name, name, known=False)


def starts_below_c(temperature: Temperature) -> float:
    """A test starts only below this, where the guard would act."""
    return temperature.limit_c - GUARD_BAND_C


def too_warm(temperature: Temperature, celsius: float | None) -> bool:
    return celsius is not None and celsius >= starts_below_c(temperature)
