import math

import pytest

from acousticurve.fancontrol.model import Temperature
from acousticurve.fancontrol.warmth import (
    part_of,
    starts_below_c,
    too_warm,
    why_unprotected,
)


@pytest.mark.parametrize(
    ("identifier", "name"),
    [
        ("/amdcpu/0/temperature/2", "CPU"),
        ("/intelcpu/0/temperature/9", "CPU"),
        ("/gpu-nvidia/0/temperature/0", "Graphics card"),
        ("NvApi/0/temperature", "Graphics card"),
        ("/memory/dimm/1/temperature/0", "Memory"),
        ("/lpc/it8689e/0/temperature/3", "PCIe x16"),
    ],
)
def test_plain_names(identifier: str, name: str) -> None:
    assert part_of(Temperature(identifier, "PCIe x16", 80)).name == name


def test_too_warm_is_ten_degrees_below_the_limit() -> None:
    cpu = Temperature("/amdcpu/0/temperature/2", "CPU Package", 85)
    assert starts_below_c(cpu) == 75
    assert not too_warm(cpu, 74.9)
    assert too_warm(cpu, 75)
    assert not too_warm(cpu, None)


CPU = Temperature("/amdcpu/0/temperature/2", "CPU", 90)
CARD = Temperature("/gpu-nvidia/0/temperature/0", "Card", 85)
NONE = "FanControl shows no CPU temperature."
WRONG = "FanControl shows a CPU temperature that cannot be right."


@pytest.mark.parametrize(
    ("shown", "why"),
    [
        (40.0, None),
        (None, NONE),
        (0.0, WRONG),
        (-55.0, WRONG),
        (127.0, WRONG),
        (math.nan, WRONG),
    ],
)
def test_the_processor_has_to_show_what_can_be_right(
    shown: float | None, why: str | None
) -> None:
    values = {CPU.identifier: shown, CARD.identifier: 40.0}
    assert why_unprotected([CPU, CARD], values) == why


def test_nothing_stands_in_for_the_processor() -> None:
    copied = Temperature("File/CPU", "CPU", 80)
    values = {CARD.identifier: 40.0, copied.identifier: 40.0}
    assert why_unprotected([CARD, copied], values) == NONE
    assert why_unprotected([], {}) == NONE


def test_every_processor_counts_but_not_each_of_its_sensors() -> None:
    """The first one is for the whole processor, others are there for a curve."""
    empty = Temperature("/amdcpu/0/temperature/4", "CCD2 (Tdie)", 90)
    second = Temperature("/amdcpu/1/temperature/2", "CPU", 90)
    values = {CPU.identifier: 40.0, empty.identifier: 0.0}
    assert why_unprotected([CPU, empty], values) is None
    assert why_unprotected([CPU, empty, second], values) == NONE
    assert why_unprotected([CPU], {empty.identifier: 40.0}) == NONE
