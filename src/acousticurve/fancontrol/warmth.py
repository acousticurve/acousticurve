"""When a part of the PC is too warm to slow its fans, and what people call it."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .guards import GUARD_BAND_C, is_believable
from .model import Temperature
from .options import DRIVE, device_of

NO_CPU_HELP = (
    "The test slows your fans down, so it needs to monitor the "
    "CPU temperature. In FanControl's settings, make sure the "
    "CPU source is on, then restart FanControl."
)


@dataclass(frozen=True)
class Part:
    name: str
    short: str
    in_text: str
    """Within a sentence, such as "the drive"."""
    known: bool = True
    source: Literal["cpu", "gpu"] | None = None
    """What a load can warm."""


_GPU = Part("GPU", "GPU", "the GPU", source="gpu")
_PARTS = (
    (r"gpu|nvapi|adlx", _GPU),
    # Not a file, which shows what some program once wrote into it.
    (r"^(?!File/).*cpu", Part("CPU", "CPU", "the CPU", source="cpu")),
    (r"memory|dimm", Part("RAM", "RAM", "the RAM")),
    (f"^{DRIVE.pattern}", Part("Drive", "Drive", "the drive")),
)
_INTEGRATED = re.compile(
    r"^/gpu-intel-integrated/"
    r"|Radeon(\(TM\))? ((RX )?Vega \d+ |R\d )?Graphics\b"
    r"|Radeon(\(TM\))? ([67]\d0M|8[4-9]0M|80[456]0S)\b",
    re.IGNORECASE,
)
"""The GPU in a CPU, by its identifier or by AMD's names for it: "AMD Radeon(TM)
Graphics" and "Radeon 780M" are one, "Radeon RX 7800 XT" is a card."""
_ORDER = ("CPU", "GPU", "RAM", "Drive")


def part_of(temperature: Temperature) -> Part:
    if temperature.shows_gpu:
        return _GPU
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


def separate_gpus(temperatures: Sequence[Temperature]) -> list[Temperature]:
    """Those that can be of a separate GPU. One that is a part of the CPU says nothing
    about the heat of a card beside it.

    Some old AMD ones cannot be told apart by their names, and count as separate.
    """
    return [
        t
        for t in temperatures
        if t.shows_gpu
        or (
            part_of(t).source == "gpu"
            and not _INTEGRATED.search(f"{t.identifier} {t.device or t.name}")
        )
    ]


def why_unprotected(
    temperatures: Sequence[Temperature], values: Mapping[str, float | None]
) -> str | None:
    """Why no test can start, for the user; NO_CPU_HELP says what to do.

    Others than the processor may show nothing, as a graphics card does while it sleeps.
    """
    shown = [values.get(identifier) for identifier in processors(temperatures)]
    if not shown or None in shown:
        return "FanControl does not show a CPU temperature."
    if not all(is_believable(value) for value in shown):
        return "FanControl shows an invalid CPU temperature."
    return None


def ended_by_heat(temperature: Temperature) -> str:
    return (
        f"The test stopped because {part_of(temperature).in_text} got "
        "too hot. Close demanding programs, let the PC cool down and "
        "start again."
    )


def starts_below_c(temperature: Temperature) -> float:
    """A test starts only below this. The guard of a sound test acts from there."""
    return temperature.limit_c - GUARD_BAND_C


def too_warm(temperature: Temperature, celsius: float | None) -> bool:
    return celsius is not None and celsius >= starts_below_c(temperature)
