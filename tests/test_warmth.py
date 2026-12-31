import math

import pytest

from acousticurve.fancontrol.model import Temperature
from acousticurve.fancontrol.warmth import (
    part_of,
    separate_gpus,
    starts_below_c,
    too_warm,
    why_unprotected,
)


@pytest.mark.parametrize(
    ("identifier", "name"),
    [
        ("/amdcpu/0/temperature/2", "CPU"),
        ("/intelcpu/0/temperature/9", "CPU"),
        ("/gpu-nvidia/0/temperature/0", "GPU"),
        ("NvApi/0/temperature", "GPU"),
        ("/memory/dimm/1/temperature/0", "RAM"),
        ("/lpc/it8689e/0/temperature/3", "PCIe x16 slot"),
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


@pytest.mark.parametrize(
    ("identifier", "device", "separate"),
    [
        ("/gpu-nvidia/0/temperature/0", "NVIDIA GeForce RTX 5070", True),
        ("NvApi/0/temperature", "NVIDIA GeForce GTX 1060", True),
        ("/gpu-intel/0/temperature/0", "Intel(R) Arc(TM) B580 Graphics", True),
        ("/gpu-intel-integrated/x/temperature/0", "Intel(R) UHD Graphics 770", False),
        ("/gpu-amd/0/temperature/0", "AMD Radeon(TM) Graphics", False),
        ("/gpu-amd/0/temperature/0", "AMD Radeon RX Vega 11 Graphics", False),
        ("/gpu-amd/0/temperature/0", "AMD Radeon(TM) R7 Graphics", False),
        ("/gpu-amd/0/temperature/0", "AMD Radeon 780M Graphics", False),
        ("/gpu-amd/0/temperature/0", "AMD Radeon(TM) 8060S Graphics", False),
        ("ADLX/0/temperature", "AMD Radeon(TM) 890M", False),
        ("/gpu-amd/0/temperature/0", "AMD Radeon RX Vega 64", True),
        ("/gpu-amd/0/temperature/0", "AMD Radeon RX 6800M", True),
        ("/gpu-amd/0/temperature/0", "AMD Radeon RX 7800 XT", True),
        ("/gpu-amd/0/temperature/0", "AMD Radeon VII", True),
        ("/gpu-amd/0/temperature/0", "AMD Radeon Pro W7800", True),
        ("/amdcpu/0/temperature/2", "AMD Ryzen 7 7700X", False),
    ],
)
def test_an_integrated_gpu_is_told_apart(
    identifier: str, device: str, separate: bool
) -> None:
    named = Temperature(identifier, f"{device} GPU Core", 85)
    renamed = Temperature(identifier, "My GPU", 85, device=device)
    assert separate_gpus([named, renamed]) == ([named, renamed] if separate else [])


CPU = Temperature("/amdcpu/0/temperature/2", "CPU", 90)
CARD = Temperature("/gpu-nvidia/0/temperature/0", "Card", 85)
NONE = "FanControl does not show a CPU temperature."
WRONG = "FanControl shows an invalid CPU temperature."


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
