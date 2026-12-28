"""What FanControl's own settings say. Read only, and of any version: what is missing or
odd counts as unknown."""

import math
import re
from collections.abc import Mapping
from typing import TypeIs

from .config import section

NVIDIA_SLOWEST = 30.0
"""Percent. An NVIDIA card does not let its fans run slower than this by hand."""

WHOLE_POWER = {
    "cpu": ("CPU Package", "Package"),
    "gpu": ("GPU Package", "GPU Power", "GPU PPT", "GPU Core"),
}
"""What the power of a whole device is called, the best one first."""
WHOLE_USAGE = {"CPU Total": "cpu", "GPU Core": "gpu", "D3D 3D": "gpu"}

_GRAPHICS = re.compile(r"gpu|nvapi|adlx", re.IGNORECASE)
_NVIDIA = re.compile(r"nvapi|/gpu-nvidia/", re.IGNORECASE)
_NVAPI = re.compile(r"nvapi", re.IGNORECASE)
DRIVE = re.compile(r"/(nvme|ata|ssd|hdd|scsi|sas|ahci|raid|usb|sd|mmc|disk)/")
_TIME_SPAN = re.compile(r"(?:(\d+)\.)?(\d+):(\d+):(\d+(?:\.\d+)?)")
_USUAL_DRIVES_S = 60.0


def sources(config: Mapping[str, object]) -> dict[str, object]:
    """Where FanControl gets its sensors from."""
    return section(config, "Sensors")


def monitor(config: Mapping[str, object]) -> dict[str, object]:
    """The settings of LibreHardwareMonitor, its main source."""
    return section(sources(config), "LibreHardwareMonitorSettings")


def is_graphics(identifier: str) -> bool:
    return _GRAPHICS.search(identifier) is not None


def is_nvidia(identifier: str) -> bool:
    return _NVIDIA.search(identifier) is not None


def is_drive(identifier: str) -> bool:
    return DRIVE.match(identifier) is not None


def drives_read_every_s(config: Mapping[str, object]) -> float:
    saved = monitor(config).get("StorageUpdateInterval")
    found = _TIME_SPAN.fullmatch(saved) if isinstance(saved, str) else None
    if found is None:
        return _USUAL_DRIVES_S
    days, hours, minutes, seconds = (float(part or 0) for part in found.groups())
    return max(((days * 24 + hours) * 60 + minutes) * 60 + seconds, 1.0)


def can_be_zero(config: Mapping[str, object], fan: str) -> bool:
    """Whether 0 % does anything. On an NVIDIA card, FanControl has a setting for it:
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


def _is_number(value: object) -> TypeIs[int | float]:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
    )
