"""Changes to the hardware that a measurement gives reason for."""

from collections.abc import Sequence

from .analysis import FanResult
from .fancontrol.model import UnusedHeader

_MIN_PULSING_STEPS = 2


def header_advice(fan: FanResult, unused: Sequence[UnusedHeader]) -> list[str]:
    """For fans that pulse against each other on one header.

    Several series are no reason: one fan can make them by itself.
    """
    if sum(bool(step.pulses) for step in fan.steps) < _MIN_PULSING_STEPS:
        return []
    heard = (
        f"{fan.name} sounds like two fans at almost the same speed, "
        "which makes them pulse against each other."
    )
    if not unused:
        return [heard]
    names = " and ".join(header.name for header in unused)
    look = "looks" if len(unused) == 1 else "look"
    move = (
        f"{names} {look} unused. If you move one of the fans to a free header, "
        "you can run them at different speeds. Check first that nothing is plugged in "
        "there, and that your motherboard's manual allows the fan on it."
    )
    return [f"{heard} {move}"]
