from collections.abc import Mapping

import pytest

from acousticurve.fancontrol.options import (
    can_be_zero,
    drives_read_every_s,
    is_drive,
    is_graphics,
    is_nvidia,
    stands_still_below,
)

BOARD = "/lpc/nct6799d/0/control/1"
NVAPI = "NVApiWrapper/0-AD104-A/control/0"
NVIDIA = "/gpu-nvidia/0/control/1"
AMD = "/gpu-amd/0/control/0"


def with_sources(**sources: object) -> dict[str, object]:
    return {"Sensors": sources, "FanControl": {}}


@pytest.mark.parametrize(
    ("saved", "seconds"),
    [
        ("00:01:00", 60),
        ("00:00:10.5000000", 10.5),
        ("02:30:00", 9000),
        ("1.00:00:00", 86400),
        ("00:00:00", 1),
        ("soon", 60),
        (5, 60),
        (None, 60),
    ],
)
def test_how_often_drives_are_read(saved: object, seconds: float) -> None:
    config = with_sources(LibreHardwareMonitorSettings={"StorageUpdateInterval": saved})
    assert drives_read_every_s(config) == seconds


def test_a_config_that_does_not_say_how_often() -> None:
    nothing: dict[str, object] = {}
    for config in (nothing, {"Sensors": 1}, with_sources()):
        assert drives_read_every_s(config) == 60


def test_drives_by_their_identifier() -> None:
    for kind in ("nvme", "ata", "ssd", "hdd", "usb"):
        assert is_drive(f"/{kind}/0/temperature/0")
    for other in ("/lpc/x/0/temperature/0", "/amdcpu/0/temperature/2", "Time/nvme"):
        assert not is_drive(other)


def test_zero_percent_on_an_nvidia_card_needs_its_setting() -> None:
    assert not can_be_zero({}, NVIDIA)
    monitor = with_sources(LibreHardwareMonitorSettings={"ZeroRPMOverride": True})
    assert can_be_zero(monitor, NVIDIA) and not can_be_zero(monitor, NVAPI)
    own = with_sources(NvAPIWrapperSettings={"ZeroRPMOverride": True})
    assert can_be_zero(own, NVAPI) and not can_be_zero(own, NVIDIA)
    assert can_be_zero({}, BOARD) and can_be_zero({}, AMD)


def calibrated(*points: object, stop: object = 0) -> dict[str, object]:
    return {"Calibration": [*points], "SelectedStop": stop}


@pytest.mark.parametrize(
    ("control", "percent"),
    [
        (calibrated([1, 0, False], [10, 290, False], [20, 480, False], stop=7), 7),
        (calibrated([10, 0, False], [20, 0, False], [30, 500, False], stop=24), 24),
        # Raised by hand: the tests run without it, and then the fan turns.
        (calibrated([10, 0, False], [20, 400, False], stop=35), 10),
        (calibrated([10, 0, False], [20, 0, False], [30, 500, False], stop=0), 20),
        (calibrated([30, 500, False], [20, 0, False]), 20),
        (calibrated([10, 250, False], [20, 400, False]), 0),
        # Never calibrated, or the fan shows no speed.
        (calibrated(stop=25), 0),
        (calibrated([10, 0, False], [100, 0, False], stop=25), 0),
        (calibrated([10, 0], "?", [20, None, True], [30, 500], None, stop="x"), 10),
        ({"Calibration": 7, "SelectedStop": 25}, 0),
        ({}, 0),
    ],
)
def test_below_which_speed_a_fan_stands_still(
    control: Mapping[str, object], percent: float
) -> None:
    assert stands_still_below(control) == percent


def test_a_graphics_cards_fan() -> None:
    for card in (NVAPI, NVIDIA, AMD, "ADLX/0/control/0"):
        assert is_graphics(card)
    assert not is_graphics(BOARD)
    assert is_nvidia(NVAPI) and is_nvidia(NVIDIA)
    assert not is_nvidia(AMD) and not is_nvidia(BOARD)
