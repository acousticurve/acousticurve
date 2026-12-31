"""What FanControl's own settings say. Read only, and of any version: what is missing or
odd counts as unknown."""

import math
import re
from collections.abc import Mapping
from typing import TypeIs

from .config import section

NVIDIA_SLOWEST = 30.0
"""Percent. An NVIDIA card does not let its fans run slower than this by hand."""

ANY_FAN_TURNS = 60.0
"""Percent. No fan that works rests when it is asked for this much."""

WHOLE_POWER = {
    "cpu": ("CPU Package", "Package"),
    "gpu": ("GPU Package", "GPU Power", "GPU PPT", "GPU Core"),
}
"""What the power of a whole device is called, the best one first."""
WHOLE_USAGE = {"CPU Total": "cpu", "GPU Core": "gpu", "D3D 3D": "gpu"}

_PROCESSOR = re.compile(r"(amd|intel)cpu", re.IGNORECASE)
_GRAPHICS = re.compile(r"gpu|nvapi|adlx", re.IGNORECASE)
_NVIDIA = re.compile(r"nvapi|/gpu-nvidia/", re.IGNORECASE)
_INTEGRATED = re.compile(
    r"^/gpu-intel-integrated/"
    r"|Radeon(\(TM\))? ((RX )?Vega \d+ |R\d )?Graphics\b"
    r"|Radeon(\(TM\))? ([67]\d0M|8[4-9]0M|80[456]0S)\b",
    re.IGNORECASE,
)
"""The GPU in a CPU, by its identifier or by AMD's names for it: "AMD Radeon(TM)
Graphics" and "Radeon 780M" are one, "Radeon RX 7800 XT" is a card."""
_NVAPI = re.compile(r"nvapi", re.IGNORECASE)
DRIVE = re.compile(r"/(nvme|ata|ssd|hdd|scsi|sas|ahci|raid|usb|sd|mmc|disk)/")
_SSD = re.compile(r"^/(nvme|ssd)/")
_CALLED_SSD = re.compile(r"SSD|NVMe")
_TIME_SPAN = re.compile(r"(?:(\d+)\.)?(\d+):(\d+):(\d+(?:\.\d+)?)")
_USUAL_DRIVES_S = 60.0


def sources(config: Mapping[str, object]) -> dict[str, object]:
    """Where FanControl gets its sensors from."""
    return section(config, "Sensors")


def monitor(config: Mapping[str, object]) -> dict[str, object]:
    """The settings of LibreHardwareMonitor, its main source."""
    return section(sources(config), "LibreHardwareMonitorSettings")


def device_of(identifier: str) -> str:
    """The hardware that has this temperature."""
    return identifier.rpartition("/temperature/")[0]


def is_processor(identifier: str) -> bool:
    return _PROCESSOR.search(identifier) is not None


def is_graphics(identifier: str) -> bool:
    return _GRAPHICS.search(identifier) is not None


def is_nvidia(identifier: str) -> bool:
    return _NVIDIA.search(identifier) is not None


def is_integrated(identifier: str, name: str) -> bool:
    """name: of the GPU, not only of its temperature."""
    return _INTEGRATED.search(f"{identifier} {name}") is not None


def is_drive(identifier: str) -> bool:
    return DRIVE.match(identifier) is not None


def is_ssd(identifier: str, name: str) -> bool:
    """name: of the drive itself, not one that people gave it.

    FanControl does not always tell. Its older versions list some SSDs as /hdd/, and the
    newer ones only say how a drive is connected. All that is not surely an SSD may be a
    hard disk, which stands less heat."""
    if _SSD.match(identifier):
        return True
    return _CALLED_SSD.search(name) is not None and "HDD" not in name


def drives_read_every_s(config: Mapping[str, object]) -> float:
    saved = monitor(config).get("StorageUpdateInterval")
    found = _TIME_SPAN.fullmatch(saved) if isinstance(saved, str) else None
    if found is None:
        return _USUAL_DRIVES_S
    days, hours, minutes, seconds = (float(part or 0) for part in found.groups())
    return max(((days * 24 + hours) * 60 + minutes) * 60 + seconds, 1.0)


def can_be_zero(config: Mapping[str, object], fan: str) -> bool:
    """Whether 0% does anything. On an NVIDIA card, FanControl has a setting for it:
    it then gives the fan back to the card, which stops it when it is cool."""
    if not is_nvidia(fan):
        return True
    own = (
        section(sources(config), "NvAPIWrapperSettings")
        if _NVAPI.search(fan)
        else monitor(config)
    )
    return own.get("ZeroRPMOverride") is True


def stands_still_below(control: Mapping[str, object]) -> float:
    """The percent below which this fan stands still, as FanControl's calibration
    measured it; 0 without one.

    The stop value can also be set by hand, higher than where the fan really stops.
    """
    saved = control.get("Calibration")
    points = [
        (point[0], point[1])
        for point in (saved if isinstance(saved, list) else [])
        if isinstance(point, list)
        and len(point) > 1
        and _is_number(point[0])
        and _is_number(point[1])
    ]
    turning = min((percent for percent, rpm in points if rpm > 0), default=None)
    if turning is None:
        return 0.0
    still = max((p for p, rpm in points if rpm <= 0 and p < turning), default=0.0)
    stop = control.get("SelectedStop")
    if _is_number(stop) and still <= stop <= turning:
        return float(stop)
    return float(still)


def turns_from(control: Mapping[str, object]) -> float | None:
    """The percent from which this fan has to turn when FanControl is on it. None where
    nobody can tell: it has no curve, so the board may let it rest."""
    if not is_driven(control):
        return None
    saved = control.get("Calibration")
    turned = [
        point
        for point in (saved if isinstance(saved, list) else [])
        if isinstance(point, list)
        and len(point) > 1
        and _is_number(point[1])
        and point[1] > 0
    ]
    return stands_still_below(control) if turned else ANY_FAN_TURNS


def is_driven(control: Mapping[str, object]) -> bool:
    """By FanControl, with a curve or by hand."""
    by_hand = control.get("ManualControl") is True
    return control.get("Enable") is True and (
        by_hand or bool(section(control, "SelectedFanCurve"))
    )


def _is_number(value: object) -> TypeIs[int | float]:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
    )
