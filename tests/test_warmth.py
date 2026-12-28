import pytest

from acousticurve.fancontrol.model import Temperature
from acousticurve.fancontrol.warmth import part_of, starts_below_c, too_warm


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
