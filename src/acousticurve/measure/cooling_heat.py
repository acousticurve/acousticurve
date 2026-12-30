"""Whether something else than the test warms the PC, told by its power."""

from collections.abc import Mapping, Sequence
from dataclasses import replace

import numpy as np

from .cooling_model import (
    MATTERS_C,
    CoolingResult,
    CoolingStep,
    HeatSource,
    Load,
    PowerChange,
    TemperatureLog,
    load_name,
)
from .cooling_step import loads_that_ran
from .cooling_together import compared_with, is_shared

_DIFFERS = 0.1
"""Of the power. Smaller differences warm a part by a degree or two at most."""
_BUSY_W = 100.0
"""Hardly any processor or graphics card uses this much while it is idle."""
_BUSIER = 1.5
_BUSIER_W = 25.0
"""Compared with the quiet moments of everyday use."""
_QUIET_SHARE = 10
"""Percent of everyday use."""

SOURCE_NAMES: Mapping[HeatSource, str] = {
    "cpu": "CPU",
    "gpu": "GPU",
}


def heat_sources(loads: Sequence[Load]) -> set[HeatSource]:
    """Copying memory also keeps the processor busy."""
    return {"gpu" if load == "gpu" else "cpu" for load in loads}


def power_changes(before: CoolingStep, after: CoolingStep) -> dict[HeatSource, float]:
    """Where it differs clearly, as a share.

    An idle source can double its few watts at any time, so it is compared with the
    loaded ones.
    """
    loaded = heat_sources(loads_that_ran(after))
    most = max((before.power_w.get(source, 0) for source in loaded), default=0)
    changes: dict[HeatSource, float] = {}
    for source, watts in before.power_w.items():
        level = watts if source in loaded else most
        if level > 0 and source in after.power_w:
            change = (after.power_w[source] - watts) / level
            if abs(change) > _DIFFERS:
                changes[source] = change
    return changes


def judge(full: CoolingStep, first: CoolingStep, again: CoolingStep) -> PowerChange:
    """Of the second try of a step whose first try had another power than full."""
    if not power_changes(full, again):
        return "none"
    same_twice = again.steady and not power_changes(first, again)
    return "own" if same_twice and _explained(full, again) else "disturbed"


def _explained(full: CoolingStep, step: CoolingStep) -> bool:
    """A fan can only change the power by making something warmer."""
    alike = step.fan is None and step.asked == full.asked
    return alike or any(
        degrees - full.temperatures[sensor] >= MATTERS_C
        for sensor, degrees in step.temperatures.items()
    )


def compare_with_last(
    steps: Sequence[CoolingStep], first: CoolingStep, last: CoolingStep
) -> list[CoolingStep]:
    """The steps from first on, after the same speeds at the end showed that it was
    disturbed."""

    def judged(step: CoolingStep) -> CoolingStep:
        if step is first:
            return replace(step, power_change="disturbed")
        if step is last or not power_changes(last, step):
            return replace(step, power_change="none")
        if step.power_change == "own" and _explained(last, step):
            return step
        return replace(step, power_change="disturbed")

    group = (first.part, first.loads)
    start = next((at for at, step in enumerate(steps) if step is first), 0)
    return [
        judged(s) if at >= start and (s.part, s.loads) == group else s
        for at, s in enumerate(steps)
    ]


def compare_with_full(
    steps: Sequence[CoolingStep], first: CoolingStep, again: CoolingStep
) -> list[CoolingStep]:
    """The steps, after all fans at 100% again showed that this was disturbed the first
    time. Those with one slower fan were compared with a shared speed instead."""

    def judged(step: CoolingStep) -> CoolingStep:
        if step is first:
            return replace(step, power_change="disturbed")
        if step is again:
            return replace(step, power_change="none")
        alike = is_shared(step) and (step.part, step.loads) == (first.part, first.loads)
        if not alike or step.power_change != "own":
            return step
        if not power_changes(again, step):
            return replace(step, power_change="none")
        return (
            step if _explained(again, step) else replace(step, power_change="disturbed")
        )

    return [*map(judged, steps)]


def power_notes(result: CoolingResult) -> list[str]:
    """For the user, on the steps whose power was not that of the one before them with
    all fans alike."""
    counted = [step for step in result.steps if step.power_change != "disturbed"]
    good = {(step.loads, step.fan, step.asked) for step in counted}
    notes: list[str] = []
    for step in result.steps:
        if step.fan is None or step.power_change == "none":
            continue
        name = load_name(step.loads)
        fan = result.fans.get(step.fan, step.fan)
        full = compared_with(counted, step)
        percent = step.percents.get(step.fan, 0.0)
        than = "at full fan speed"
        if full is not None and is_shared(full):
            than = f"with all fans at {full.asked:.0f}%"
        else:
            percent = max(step.asked, percent)
        where = f"{name[0].upper()}{name[1:]}, {fan} at {percent:.0f}%"
        changes = power_changes(full, step) if full is not None else {}
        power = " and ".join(
            f"the {SOURCE_NAMES[source]} drew {abs(change):.0%} "
            f"{'more' if change > 0 else 'less'} power"
            for source, change in changes.items()
        )
        power = power or "the PC drew more or less power"
        if step.power_change == "own":
            notes.append(
                f"{where}: {power} than {than}, also in a second try. That seems to "
                "come from the fan, so its temperatures do not compare directly."
            )
        elif (step.loads, step.fan, step.asked) not in good:
            notes.append(
                f"{where}: {power} than {than}, probably because of another program. "
                "This step does not count. Go on with the test to measure it again."
            )
    return notes


def busy_sources(
    power_w: Mapping[HeatSource, float], everyday: TemperatureLog
) -> list[HeatSource]:
    """Those that work already although no load of ours runs."""
    busy: list[HeatSource] = []
    for source, watts in power_w.items():
        known = everyday.power_w.get(source, np.empty(0))
        known = known[~np.isnan(known)]
        quiet = float(np.percentile(known, _QUIET_SHARE)) if len(known) else watts
        if watts >= _BUSY_W or watts > max(_BUSIER * quiet, quiet + _BUSIER_W):
            busy.append(source)
    return busy
