"""Going on with a cooling test that was stopped."""

from collections.abc import Collection, Mapping

from .cooling_model import CoolingResult, CoolingTestPlan, LeftOutStep, Load
from .cooling_step import SHARES, least_shares

FULL = 100.0

type OpenSteps = dict[tuple[Load, ...], dict[str, list[float]]]


def open_steps(plan: CoolingTestPlan, earlier: CoolingResult | None) -> OpenSteps:
    """The speeds of each fan that still have to be measured under each set of loads.

    Slowest first: if that one changes nothing, the others need no measuring. Empty when
    the test is finished.
    """
    done: set[tuple[tuple[Load, ...], str | None, float]] = set()
    if earlier is not None:
        done |= {
            (step.loads, step.fan, step.asked)
            for step in earlier.steps
            if step.power_change != "disturbed"
        }
        done |= {
            (left.loads, left.fan, left.percent)
            for left in earlier.left_out
            if not _needs_halfway(plan, left, done, earlier.left_out)
        }
    missing: OpenSteps = {}
    for loads in plan.loads:
        fans = {
            fan: [p for p in slower_percents(plan) if (loads, fan, p) not in done]
            for fan in plan.fans
        }
        if any(fans.values()):
            missing[loads] = {
                fan: percents for fan, percents in fans.items() if percents
            }
    return missing


def _ran_at(left: LeftOutStep) -> float:
    return left.percents.get(left.fan, left.percent)


def _needs_halfway(
    plan: CoolingTestPlan,
    left: LeftOutStep,
    measured: Collection[tuple[tuple[Load, ...], str | None, float]],
    left_out: Collection[LeftOutStep],
) -> bool:
    """Whether the test ended before it tried this fan between the plan's fastest speed,
    which got something too warm, and that of the others."""
    others = [speed for fan, speed in left.percents.items() if fan != left.fan]
    return (
        left.why == "too-warm"
        and _ran_at(left) < min(others, default=FULL)
        and left.percent == max(slower_percents(plan), default=FULL)
        and (left.loads, left.fan, left.percent) not in measured
        and not any(
            other.loads == left.loads
            and other.fan == left.fan
            and _ran_at(other) > _ran_at(left)
            for other in left_out
        )
    )


def slower_percents(plan: CoolingTestPlan) -> list[float]:
    """At 100% each fan's step would be the one with all fans at 100% again."""
    return sorted({percent for percent in plan.percents if percent < FULL})


def what_changed(
    earlier: CoolingResult,
    plan: CoolingTestPlan,
    fans: Mapping[str, str],
    names: Mapping[str, str],
    limited: Collection[str],
) -> str | None:
    """Why a test cannot go on from this result, for the user.

    All but the first are of today: the names of the chosen fans and of the sensors, and
    which sensors have a limit. The others were only measured, so those may change.
    """
    if set(earlier.plan.fans) != set(plan.fans):
        return "Different fans are selected now."
    for sensor in limited:
        if sensor not in earlier.names:
            return f"{names[sensor]} was not measured before."
    counted = {*earlier.limits, *limited}
    # A file of version 1 does not tell the names of the fans.
    before = {
        **earlier.fans,
        **{s: n for s, n in earlier.names.items() if s in counted},
    }
    today = {**fans, **names}
    for identifier, name in before.items():
        if identifier not in today:
            return f"FanControl no longer shows {name}."
        if today[identifier] != name:
            return f'FanControl now shows "{today[identifier]}" in place of "{name}".'
    if set(earlier.plan.loads) != set(plan.loads):
        return "This PC cannot run the same loads as before."
    if least_shares(earlier.steps).get("cpu", 1.0) not in SHARES["cpu"]:
        return "An earlier version lowered the CPU load in another way."
    return None
