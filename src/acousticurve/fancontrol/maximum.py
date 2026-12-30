"""How hot a CPU or GPU may get by its manufacturer.

The hardware says it, or a table of the manufacturers' numbers, or else the people at
the window. A wrong number could allow too much heat, so whatever is not certain counts
as unknown.
"""

import json
import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

from ..profile.json_object import JsonObject
from .card_limit import Card
from .options import device_of, is_graphics, is_integrated, is_nvidia, is_processor
from .rpc import Sensor

HOTTEST_C = 105.0
"""A higher one counts as this: the limits stay below it, and the curves of FanControl
end at 100 degrees."""
CPU_TYPED_C = 50.0, 100.0
GPU_TYPED_C = 70.0, 95.0
"""What people may enter. AMD's 110 °C are for the hot spot of a Radeon, while this is
for its cooler main sensor."""
_USUAL_GPU_C = 85.0
"""The highest one that cannot raise a limit: without any, the limits are the same or
higher."""

_NVIDIA = "https://www.nvidia.com/en-us/geforce/graphics-cards/compare/"
_AMD = "https://www.amd.com/en/products/specifications"
_INTEL = "https://www.intel.com/content/www/us/en"
PAGES = {
    ("NVIDIA", "gpu"): _NVIDIA,
    ("AMD", "cpu"): f"{_AMD}/processors.html",
    ("AMD", "gpu"): f"{_AMD}/graphics.html",
    ("Intel", "cpu"): f"{_INTEL}/support/articles/000005597/processors.html",
    ("Intel", "gpu"): f"{_INTEL}/ark.html",
}
"""Where people can look a maximum up. The same for everybody, so opening one tells
nothing about the PC."""

_TABLE = Path(__file__).with_name("maximums.json")
_NOTHING: Mapping[str, float] = MappingProxyType({})
_CPU_SAYS_C = 50.0, 115.0
_SAYS = re.compile(r"CPU Temperature Limit", re.IGNORECASE)
_TO_INTELS_MAXIMUM = " Distance to TjMax"
_OF_CORES = re.compile(
    r"CPU Package|CPU Cores?|Core Max|Core \((Tctl|Tdie|Tctl/Tdie)\)"
    r"|CCD\d+ \(Tdie\)|CCDs Max \(Tdie\)|(CPU |[PE]-)?Core #\d+"
)
"""Other sensors in a processor are of parts whose maximum nobody tells."""
_BESIDE = " | "
"""Before each GPU in what a maximum is kept for."""
_WHOLE_CARD = re.compile(r"GPU( Core| Temperature)?", re.IGNORECASE)
_TCTL, _TDIE = "Core (Tctl)", "Core (Tdie)"
_TCTL_OFFSETS = 10, 20, 27
"""By how much the first Ryzens show Tctl above the real temperature, Tdie."""
_HIGHEST_TCTL_C = 95.0
"""What AMD's numbers for the 2700X and the Threadrippers come to with their offset. For
the 1800X, AMD does not say which of the two its 95 °C are."""
_NOT_THE_MODEL = re.compile(
    r"^NVIDIA (?=GeForce)| (with|w/) Radeon .*$"
    r"| (\d+|Six|Eight|Quad)-Cores?( Processor)?$| Processor$",
    re.IGNORECASE,
)


def find_maximums(
    sensors: Sequence[Sensor],
    gpu_sensor: str = "",
    cards: Sequence[Card] = (),
    said: Mapping[str, float] = _NOTHING,
    *,
    only_nvidia: bool = False,
) -> dict[str, float]:
    """In Celsius, by the identifier of the temperature. Without those that nobody
    knows.

    gpu_sensor: the one that people say shows their separate GPU.
    cards: every NVIDIA card, as the driver tells.
    said: by people, for what entered_for gives.
    only_nvidia: Windows has one separate GPU, and that is an NVIDIA card.
    """
    sensors = [s for s in sensors if s.kind == "Temperature"]
    devices: dict[tuple[str, str], list[Sensor]] = {}
    found: dict[str, float] = {}
    of_cards = by_cards(sensors, gpu_sensor, cards, only_nvidia=only_nvidia)
    for sensor in sensors:
        identifier = sensor.identifier
        if is_processor(identifier):
            device = device_of(identifier), sensor.origin
            devices.setdefault(device, []).append(sensor)
        elif identifier == gpu_sensor or (
            is_graphics(identifier) and _WHOLE_CARD.fullmatch(sensor.name)
        ):
            card = of_cards.get(identifier, _NO_CARD)
            both = card.maximum_c, listed_maximum(sensor.origin)
            entered = said.get(entered_for(sensor, sensors, cards))
            maximum = min(
                (m for m in both if m is not None),
                default=_believable(entered, GPU_TYPED_C),
            )
            if maximum is not None or card.cap_c <= _USUAL_GPU_C:
                found[identifier] = min(maximum or math.inf, card.cap_c)
    for own_sensors in devices.values():
        entered = said.get(entered_for(own_sensors[0], sensors, cards))
        found |= _of_processor(own_sensors, entered)
    return {sensor: min(maximum, HOTTEST_C) for sensor, maximum in found.items()}


class ByCard(NamedTuple):
    """What is known of a GPU by the NVIDIA cards that it can be."""

    limit_c: float | None
    """What the driver says. None if it does not, or if the card is not certain."""
    maximum_c: float | None
    """The same with the table."""
    cap_c: float
    """The lowest number of all these cards. It may only lower what counts without it.
    Infinite if there is none."""


_NO_CARD = ByCard(None, None, math.inf)


def by_cards(
    sensors: Sequence[Sensor],
    gpu_sensor: str,
    cards: Sequence[Card],
    *,
    only_nvidia: bool,
) -> dict[str, ByCard]:
    """By the identifier of the temperature, for those that can be of an NVIDIA card.
    The arguments are those of find_maximums."""
    found: dict[str, ByCard] = {}
    for sensor in sensors:
        own, certain = _cards_of(sensor, sensors, gpu_sensor, cards, only_nvidia)
        if not own:
            continue
        said = [card.limit_c for card in own if card.limit_c is not None]
        names = (listed_maximum(card.name) for card in own)
        listed = [maximum for maximum in names if maximum is not None]
        limit = min(said) if certain and len(said) == len(own) else None
        known = [*([] if limit is None else [limit]), *(listed if certain else [])]
        cap = min((*said, *listed), default=math.inf)
        found[sensor.identifier] = ByCard(limit, min(known, default=None), cap)
    return found


def _cards_of(
    sensor: Sensor,
    sensors: Sequence[Sensor],
    gpu_sensor: str,
    cards: Sequence[Card],
    only_nvidia: bool,
) -> tuple[Sequence[Card], bool]:
    """All that it can be, and whether that is certain. Several are if they have the
    same name."""
    graphics = [s for s in sensors if is_graphics(s.identifier)]
    if is_nvidia(sensor.identifier):
        shown = {
            device_of(s.identifier) or s.identifier: _model(s.origin)
            for s in graphics
            if is_nvidia(s.identifier)
        }
        model = _model(sensor.origin)
        same = [card for card in cards if model and _model(card.name) == model]
        if same and _most_in_a_source(d for d, m in shown.items() if m == model) <= len(
            same
        ):
            return [*same, *(card for card in cards if not _model(card.name))], True
        alone = len(set(shown.values())) == _most_in_a_source(shown) == 1
        return cards, alone and len(cards) == 1
    if sensor.identifier != gpu_sensor or is_graphics(sensor.identifier):
        return (), False
    another = any(
        not is_nvidia(s.identifier) and not is_integrated(s.identifier, s.origin)
        for s in graphics
    )
    return cards, only_nvidia and len(cards) == 1 and not another


def _most_in_a_source(devices: Iterable[str]) -> int:
    """The same card can be in two sources of FanControl, but only once in each."""
    counted = Counter(device.rpartition("/")[0] for device in devices)
    return max(counted.values(), default=0)


def entered_for(
    sensor: Sensor, sensors: Iterable[Sensor], cards: Iterable[Card] = ()
) -> str:
    """What a maximum that people enter is kept for: the CPU or GPU with its place, so
    that another one does not get it. The sensor of another program does not tell which
    GPU it shows. For that, all GPUs that can be seen have to stay the same."""
    identifier = sensor.identifier
    kept = f"{device_of(identifier) or identifier} {name_of(sensor)}"
    if is_processor(identifier) or is_graphics(identifier):
        return kept
    gpus = {s.origin for s in sensors if is_graphics(s.identifier)}
    return _BESIDE.join([kept, *sorted(gpus | {card.name for card in cards})])


def without_entry(said: Mapping[str, float], entered_for: str) -> dict[str, float]:
    """Without every number for the sensor with this key, whichever GPUs were in the PC
    when people entered it."""
    kept, *_ = entered_for.split(_BESIDE)
    return {key: c for key, c in said.items() if key.split(_BESIDE)[0] != kept}


def name_of(sensor: Sensor) -> str:
    """What people give a maximum to: the hardware, or a sensor of unknown origin."""
    return sensor.origin or sensor.name


def listed_maximum(name: str) -> float | None:
    """By the table. Only for the whole name of a model: a longer one can be another
    model, such as that of a laptop."""
    return _table().get(_model(name))


def _model(name: str) -> str:
    model = " ".join(name.split())
    while (shorter := _NOT_THE_MODEL.sub("", model)) != model:
        model = shorter
    return model.casefold()


def count_listed() -> int:
    """How many CPUs and GPUs the table has."""
    return len(_table())


def maker_of(identifier: str) -> tuple[str, str]:
    """Who made the CPU or GPU with this temperature, and the page where its maximum
    can be looked up. Both empty if that is not known."""
    kind = "cpu" if is_processor(identifier) else "gpu"
    lower = identifier.lower()
    maker = ""
    if is_nvidia(identifier):
        maker = "NVIDIA"
    elif "amd" in lower or "adlx" in lower:
        maker = "AMD"
    elif "intel" in lower:
        maker = "Intel"
    return maker, PAGES.get((maker, kind), "")


@cache
def _table() -> Mapping[str, float]:
    table = JsonObject(json.loads(_TABLE.read_text(encoding="utf-8")))
    entries = [
        entry
        for kind in ("cpu", "gpu")
        for entry in table.many(
            kind, lambda one: (one.text("name").casefold(), one.number("maximum_c"))
        )
    ]
    return dict(entries)


def _of_processor(sensors: Sequence[Sensor], entered: float | None) -> dict[str, float]:
    values = {s.name: s.value for s in sensors}
    limit = next((s.value for s in sensors if _SAYS.fullmatch(s.name)), None)
    says = _believable(limit, _CPU_SAYS_C)
    if says is None:
        says = _of_intel(values)
    listed = listed_maximum(name_of(sensors[0]))
    if says is None and listed is None:
        listed = _believable(entered, CPU_TYPED_C)
    cores = [s for s in sensors if _OF_CORES.fullmatch(s.name)]
    found: dict[str, float] = {}
    if listed is not None:
        found = _of_cores(cores, values, listed)
    if says is None:
        return found
    return {c.identifier: min(says, found.get(c.identifier, says)) for c in cores}


def _of_cores(
    cores: Sequence[Sensor], values: Mapping[str, float | None], maximum: float
) -> dict[str, float]:
    if _TCTL not in values:
        return {core.identifier: maximum for core in cores}
    tctl, tdie = values[_TCTL], values.get(_TDIE)
    if (
        tctl is None
        or tdie is None
        or (offset := round(tctl - tdie)) not in _TCTL_OFFSETS
    ):
        return {}
    highest = min(maximum + offset, _HIGHEST_TCTL_C)
    return {
        core.identifier: highest if core.name == _TCTL else highest - offset
        for core in cores
    }


def _of_intel(values: Mapping[str, float | None]) -> float | None:
    """A core's temperature and its distance to the maximum add up to it. If the
    register of the maximum cannot be read, LibreHardwareMonitor takes 100 for both, so
    the distance is right all the same."""
    sums: set[int] = set()
    for name, distance in values.items():
        core = values.get(name.removesuffix(_TO_INTELS_MAXIMUM))
        if not name.endswith(_TO_INTELS_MAXIMUM) or core is None or distance is None:
            continue
        if core <= 0 or distance < 0:
            return None
        sums.add(round(core + distance))
    # Else they are not from the same moment.
    return _believable(sums.pop(), _CPU_SAYS_C) if len(sums) == 1 else None


def _believable(celsius: float | None, bounds: tuple[float, float]) -> float | None:
    lowest, highest = bounds
    return celsius if celsius is not None and lowest <= celsius <= highest else None
