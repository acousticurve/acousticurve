"""Whether the fans without a new curve still run as fast as in the last check."""

from collections.abc import Collection, Mapping

from ..measure.cooling_model import CoolingResult
from ..measure.cooling_step import MeasuredStep
from .config import identifier, objects, section_of, text
from .current import most_at
from .explain import listed

_CLEARLY = 5.0
"""Percent."""


def slower_since(
    cooling: CoolingResult, config: Mapping[str, object], planned: Collection[str]
) -> list[str]:
    """The names of those that now run slower at the temperatures of that check.

    They cooled then too, so the new speeds may not be enough any more. Where the config
    does not tell a fan's speed, nothing is said about it.
    """
    slower: dict[str, None] = {}
    # The last round has one step for each load.
    for step in cooling.checks[-len(cooling.plan.loads) :]:
        ran = dict(step.percents)
        if isinstance(step, MeasuredStep):
            ran |= step.others
        for fan, percent in ran.items():
            if fan in planned:
                continue
            most = most_at(config, fan, step.temperatures)
            if most is not None and most < percent - _CLEARLY:
                slower[fan] = None
    controls = {identifier(c): c for c in objects(section_of(config), "Controls")}
    return [
        text(controls[fan], "NickName")
        or cooling.fans.get(fan)
        or text(controls[fan], "Name")
        or fan
        for fan in slower
    ]


def check_again(names: Collection[str]) -> str:
    are, them = ("is", "it") if len(names) == 1 else ("are", "them")
    return (
        f"{listed(names)} {are} set to run slower under load than when the new speeds "
        "were tried together, so your PC may get hotter than it did then. Check the "
        f"speeds again, or set {them} back in FanControl."
    )
