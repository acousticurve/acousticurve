"""Fans outside the test cooled too when the new speeds were tried together."""

from collections.abc import Mapping
from dataclasses import replace

import pytest
from test_curves_samples import (
    CPU,
    FAN_NAMES,
    FLOOR,
    FRONT,
    GPU,
    RAM,
    REAR,
    cooling,
    one_at_a_time,
    profile,
    sound,
    warmer,
)

from acousticurve.curves.builder import build_plan
from acousticurve.curves.check import CurveCheck
from acousticurve.curves.plan import CurvePlan
from acousticurve.measure.cooling_model import CoolingResult, CoolingStep
from acousticurve.measure.cooling_step import MeasuredStep

type Entry = dict[str, object]
TOP, PUMP = "/chip/control/7", "/chip/control/8"
LIMITS = {CPU: 85.0, GPU: 80.0, RAM: 60.0}
CHECKED = {FRONT: 60.0, REAR: 70.0}
AT = {CPU: 70.0, GPU: 60.0, RAM: 50.0}


def heat(percents: Mapping[str, float]) -> dict[str, float]:
    return {
        CPU: 55 + warmer(percents[REAR], 20),
        GPU: 50 + warmer(percents[FRONT], 18),
        RAM: 40 + warmer(percents[REAR], 8),
    }


def confirmed(others: Mapping[str, float] | None) -> CoolingResult:
    """others: what the fans outside the test ran at. None: from before 0.1.0."""
    step = CoolingStep(("cpu", "gpu", "ram"), CHECKED, AT, settled=True)
    if others is not None:
        step = MeasuredStep(step.loads, CHECKED, AT, settled=True, others=others)
    steps = one_at_a_time(heat, (FRONT, REAR))
    return replace(cooling(steps, LIMITS), checks=[step], checked=CHECKED)


def config(*curves: Entry, **control: object) -> Entry:
    top = {"Identifier": TOP, "NickName": "Top", "Enable": True, **control}
    return {"FanControl": {"Controls": [top], "FanCurves": [*curves]}}


def by_hand(percent: float) -> Entry:
    return config(ManualControl=True, ManualControlValue=percent)


def graph(name: str, source: str, *points: str, down: float = 2) -> Entry:
    return {
        "Name": name,
        "SelectedTempSource": {"Identifier": source},
        "Points": [*points],
        "HysteresisConfig": {"HysteresisValueDown": down},
    }


def highest(*names: str) -> Entry:
    parts = [{"Name": name} for name in names]
    return {"Name": "Top", "SelectedMixFunction": 0, "SelectedFanCurves": parts}


def on_curves(*curves: Entry) -> Entry:
    return config(*curves, SelectedFanCurve={"Name": "Top"})


def plan(result: CoolingResult, own: Entry) -> CurvePlan:
    return build_plan(profile(sound(FRONT), sound(REAR)), result, own)


SLOWER = {
    "by hand": by_hand(30),
    "stopped": by_hand(0),
    "another curve": on_curves(graph("Top", CPU, "40,20", "90,40")),
    "slower for the part that was hot": on_curves(
        graph("CPU", CPU, "40,20", "90,40"),
        graph("GPU", GPU, "60,30", "70,100"),
        highest("CPU", "GPU"),
    ),
    "never that fast": on_curves(graph("Top", "/ssd/temperature/0", "40,20", "90,40")),
}
AS_BEFORE: dict[str, Entry] = {
    "by hand": by_hand(70),
    "a little slower": by_hand(67),
    "faster": by_hand(100),
    "the same curve": on_curves(graph("Top", CPU, "50,40", "70,70", "80,100")),
    "held by its hysteresis": on_curves(
        graph("Top", CPU, "50,20", "76,70", "80,100", down=6)
    ),
    "a part without a temperature": on_curves(
        graph("Top", "/ssd/temperature/0", "40,20", "60,100")
    ),
    "a curve that nobody can tell": on_curves(
        {"Name": "Top", "SelectedControl": {"Identifier": FRONT}}
    ),
    "not controlled": config(Enable=False),
    "gone": {},
}


@pytest.mark.parametrize("own", SLOWER.values(), ids=SLOWER)
def test_a_fan_that_is_slower_now_ends_the_check(own: Entry) -> None:
    made = plan(confirmed({TOP: 70.0, PUMP: 100.0}), own)
    assert not made.checked
    (note,) = [note for note in made.notes if "Top" in note]
    assert "slower" in note and "Check" in note
    for fan in made.fans:
        assert fan.needed_percent >= CHECKED[fan.identifier], "nothing gets slower"


@pytest.mark.parametrize("own", AS_BEFORE.values(), ids=AS_BEFORE)
def test_the_check_counts_while_the_other_fans_run_as_they_did(own: Entry) -> None:
    made = plan(confirmed({TOP: 70.0, PUMP: 100.0}), own)
    assert made.checked and not any("Top" in note for note in made.notes)


def test_a_result_without_the_other_fans_stays_checked() -> None:
    assert plan(confirmed(None), by_hand(0)).checked


def test_only_the_last_round_counts() -> None:
    result = confirmed({TOP: 30.0})
    earlier = confirmed({TOP: 90.0}).checks
    assert plan(replace(result, checks=[*earlier, *result.checks]), by_hand(30)).checked


def test_a_tested_fan_that_keeps_its_own_curve_counts_too() -> None:
    """It is not in the newer sound test, so nobody knows its quiet speeds."""
    steps = one_at_a_time(heat, (FRONT, REAR))
    speeds = {FRONT: 60.0, REAR: 25.0}
    last = CoolingStep(("cpu", "gpu", "ram"), speeds, AT, settled=True)
    result = replace(cooling(steps, LIMITS), checks=[last], checked=speeds)
    only_front = profile(sound(FRONT))
    for percent, counts in ((40, True), (0, False)):
        own = by_hand(percent)
        own = {
            "FanControl": {
                "Controls": [
                    {
                        "Identifier": REAR,
                        "Enable": True,
                        "ManualControl": True,
                        "ManualControlValue": percent,
                    }
                ]
            }
        }
        made = build_plan(only_front, result, own)
        assert made.checked is counts
        assert any("slower" in n and FAN_NAMES[REAR] in n for n in made.notes) != counts


def test_no_fan_is_tried_at_a_standstill() -> None:
    """One stalled at its slower speed in the cooling test, and the sound test was
    repeated without it."""
    loads = ("cpu", "gpu", "ram")
    full = dict.fromkeys((FRONT, REAR, FLOOR), 100.0)
    steps = [
        CoolingStep(loads, percents, heat({**percents, REAR: 100}), settled=True)
        for percents in (full, {**full, FRONT: 40.0}, {**full, REAR: 0.0})
    ]
    steps.append(CoolingStep(loads, {**full, FLOOR: 40.0}, heat(full), settled=True))
    check = CurveCheck(profile(sound(FRONT), sound(FLOOR)), cooling(steps, LIMITS))
    assert min(check.speeds.values()) >= 25
