"""Fewer curves and sensors in FanControl, with the same speeds."""

import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

import pytest
from test_curves_export import plan as usual_plan
from test_curves_export import user_config
from test_curves_loop import FanControl
from test_curves_samples import CPU, FRONT, GPU, RAM, RAM2, REAR, TODAY

from acousticurve.curves.export import export_config
from acousticurve.curves.fewer import with_fewer_cards
from acousticurve.curves.plan import (
    AveragedSensor,
    Curve,
    CurvePlan,
    GraphCurve,
    HighestCurve,
    HottestSensor,
    Point,
    Sensor,
)

SSD, SSD2 = "/nvme/0/temperature/0", "/nvme/1/temperature/0"
NAMES = {CPU: "CPU", GPU: "GPU", RAM: "DIMM A", RAM2: "DIMM B", SSD: "S1", SSD2: "S2"}
LOW: Sequence[Point] = ((20, 20), (60, 20), (70, 60), (73, 100))
HIGH: Sequence[Point] = ((20, 30), (80, 30), (90, 50), (93, 100))

type Parts = Mapping[str, tuple[str, Sequence[Point]]]
"""Of one fan: for each part, its sensor and its points."""


def a_plan(
    front: Parts, rear: Parts | None = None, sensors: Sequence[Sensor] = ()
) -> CurvePlan:
    made = usual_plan()
    curves: list[Curve] = []
    for name, parts in (("Front intakes", front), ("Exhaust", rear or front)):
        graphs = [
            GraphCurve(f"{name} from {part}", sensor, tuple(points), 2, 10, 5)
            for part, (sensor, points) in parts.items()
        ]
        names = tuple(graph.name for graph in graphs)
        curves += [*graphs, HighestCurve(f"{name} (highest)", names)]
    fans = tuple(
        replace(fan, curve=f"{fan.name} (highest)")
        for fan in made.fans
        if fan.identifier in (FRONT, REAR)
    )
    return replace(
        made, fans=fans, curves=tuple(curves), sensors=tuple(sensors), names=NAMES
    )


def cards(plan: CurvePlan) -> int:
    return len(plan.curves) + len(plan.sensors)


def parts_of(plan: CurvePlan, fan: str) -> dict[frozenset[str], Sequence[Point]]:
    """The points of each curve of the fan, by the sensors behind it."""
    curves = {curve.name: curve for curve in plan.curves}
    made = {s.identifier: s for s in plan.sensors if isinstance(s, HottestSensor)}
    (own,) = [f.curve for f in plan.fans if f.identifier == fan]
    top = curves[own]
    graphs = [curves[n] for n in top.curves] if isinstance(top, HighestCurve) else [top]
    found: dict[frozenset[str], Sequence[Point]] = {}
    for graph in graphs:
        assert isinstance(graph, GraphCurve)
        mixed = made.get(graph.sensor)
        sources = (graph.sensor,) if mixed is None else mixed.sources
        found[frozenset(sources)] = graph.points
    return found


def test_parts_with_the_same_points_share_a_curve() -> None:
    parts = {"CPU": (CPU, HIGH), "S1": (SSD, LOW), "S2": (SSD2, LOW), "A": (RAM, LOW)}
    made = with_fewer_cards(a_plan(parts))
    for fan in (FRONT, REAR):
        assert parts_of(made, fan) == {
            frozenset([CPU]): HIGH,
            frozenset([SSD, SSD2, RAM]): LOW,
        }
    (shared,) = made.sensors
    assert isinstance(shared, HottestSensor) and shared.sources == (SSD, SSD2, RAM)
    assert shared.name == "S1, S2 and DIMM A (hottest)"


def test_fans_with_the_same_curves_share_them() -> None:
    parts = {"CPU": (CPU, HIGH), "S1": (SSD, LOW)}
    made = with_fewer_cards(a_plan(parts))
    assert [curve.name for curve in made.curves] == [
        "Front intakes and Exhaust from CPU",
        "Front intakes and Exhaust from S1",
        "Front intakes and Exhaust (highest)",
    ]
    assert {fan.curve for fan in made.fans} == {"Front intakes and Exhaust (highest)"}


def test_what_differs_in_anything_else_stays_apart() -> None:
    same = {"S1": SSD, "S2": SSD2, "A": RAM, "B": RAM2}
    plan = a_plan({name: (sensor, LOW) for name, sensor in same.items()})
    changes: list[Callable[[GraphCurve], GraphCurve]] = [
        lambda c: replace(c, slower_after_c=7),
        lambda c: replace(c, response_up_s=5),
        lambda c: replace(c, response_down_s=30),
    ]
    for change in changes:
        curves = [
            change(c) if isinstance(c, GraphCurve) and c.sensor == SSD2 else c
            for c in plan.curves
        ]
        made = parts_of(with_fewer_cards(replace(plan, curves=tuple(curves))), FRONT)
        assert made.keys() == {frozenset([SSD2]), frozenset([SSD, RAM, RAM2])}


def test_a_sensor_has_to_save_more_than_itself() -> None:
    other = {"CPU": (CPU, HIGH), "S1": (SSD, LOW), "S2": (SSD2, LOW)}
    plan = a_plan(other, {"CPU": (CPU, HIGH), "GPU": (GPU, [HIGH[0], *HIGH[2:]])})
    made = with_fewer_cards(plan)
    assert made.sensors == () and frozenset([SSD]) in parts_of(made, FRONT)


def test_one_sensor_serves_groups_that_overlap() -> None:
    """With a sensor for each fan's own group, it would be one card more."""
    both = {"S1": (SSD, LOW), "S2": (SSD2, LOW)}
    more = {**both, "A": (RAM, LOW), "CPU": (CPU, HIGH)}
    rear = {
        name: (sensor, [*points[:-1], (94, 100)])
        for name, (sensor, points) in more.items()
    }
    made = with_fewer_cards(a_plan({**both, "CPU": (CPU, HIGH)}, rear))
    assert len(made.sensors) == 1


def test_points_on_a_line_are_left_out() -> None:
    straight: Sequence[Point] = ((20, 50), (55, 50), (65, 50), (70, 75), (75, 100))
    shorter = [*straight[:1], *straight[2:]]
    made = with_fewer_cards(a_plan({"A": (RAM, straight), "B": (RAM2, shorter)}))
    curves = [c for c in made.curves if isinstance(c, GraphCurve)]
    assert {c.points for c in curves} == {((20, 50), (65, 50), (75, 100))}


def test_a_group_that_the_plan_already_has_can_grow_or_go() -> None:
    memory = HottestSensor("DIMM (hottest)", (RAM, RAM2))
    averaged = AveragedSensor("CPU (averaged)", CPU, 30)
    parts = {
        "CPU": (averaged.identifier, LOW),
        "DIMM (hottest)": (memory.identifier, LOW),
        "S1": (SSD, LOW),
    }
    plan = a_plan(parts, sensors=[averaged, memory])
    made = with_fewer_cards(plan)
    (kept, grown) = made.sensors
    assert kept == averaged and isinstance(grown, HottestSensor)
    assert {*grown.sources} == {averaged.identifier, RAM, RAM2, SSD}
    assert grown.name == "CPU, DIMM and S1 (hottest)"
    alone = a_plan({"DIMM (hottest)": (memory.identifier, LOW)}, sensors=[memory])
    assert memory in with_fewer_cards(alone).sensors, "its name stays too"


def test_nothing_to_save_changes_nothing() -> None:
    plan = a_plan(
        {"CPU": (CPU, HIGH), "S1": (SSD, LOW)}, {"CPU": (CPU, LOW), "S1": (SSD, HIGH)}
    )
    assert with_fewer_cards(plan) == plan


def test_the_export_has_fewer_cards_and_hides_what_no_fan_has() -> None:
    made = export_config(usual_plan(), user_config(), TODAY)
    fewer = with_fewer_cards(usual_plan())
    assert cards(fewer) <= cards(usual_plan())
    assert len(made.sensors) == len(fewer.sensors)


def random_plan(rng: random.Random) -> CurvePlan:
    ramps = [LOW, HIGH, ((20, 25), (70, 25), (71, 40), (71.001, 60), (75, 100))]
    sensors = [CPU, GPU, RAM, RAM2, SSD, SSD2]

    def parts() -> Parts:
        return {NAMES[one]: (one, rng.choice(ramps)) for one in sensors}

    return a_plan(parts(), parts())


@pytest.mark.parametrize("seed", range(12))
def test_full_speed_never_comes_later(seed: int) -> None:
    """Also while temperatures move, which is when the waiting of a curve counts."""
    rng = random.Random(seed)
    plan = random_plan(rng)
    fewer = with_fewer_cards(plan)
    assert cards(fewer) < cards(plan)
    before, after = (as_fancontrol(one) for one in (plan, fewer))
    now = dict.fromkeys(NAMES, 40.0)
    heading = dict(now)
    earlier: Mapping[str, float] = {}
    times = 0
    for second in range(4000):
        if second % 60 == 0:
            heading = {one: rng.uniform(25, 99) for one in now}
        for one, target in heading.items():
            now[one] += (target - now[one]) / 15 + rng.uniform(-0.7, 0.7)
        old, new = before.tick(now), after.tick(now)
        for fan, percent in old.items():
            if percent == 100 and earlier.get(fan, 100) < 100:
                times += 1
                assert new[fan] == 100
        earlier = old
    assert times > 5


def as_fancontrol(plan: CurvePlan) -> FanControl:
    """Without the steps in which FanControl changes the speed of a fan."""
    curves: list[dict[str, object]] = []
    for curve in plan.curves:
        if isinstance(curve, HighestCurve):
            parts = [{"Name": name} for name in curve.curves]
            curves.append(
                {
                    "Name": curve.name,
                    "SelectedFanCurves": parts,
                    "SelectedMixFunction": 0,
                }
            )
            continue
        timing = {
            "ResponseTimeUp": curve.response_up_s,
            "ResponseTimeDown": curve.response_down_s,
            "HysteresisValueUp": 2,
            "HysteresisValueDown": curve.slower_after_c,
        }
        curves.append(
            {
                "Name": curve.name,
                "SelectedTempSource": {"Identifier": curve.sensor},
                "Points": [f"{x},{y}" for x, y in curve.points],
                "HysteresisConfig": timing,
            }
        )
    mixes = [
        {
            "Identifier": one.identifier,
            "SelectedMixFunction": 1,
            "SelectedSensors": [{"Identifier": source} for source in one.sources],
        }
        for one in plan.sensors
        if isinstance(one, HottestSensor)
    ]
    controls = [
        {
            "Identifier": fan.identifier,
            "SelectedFanCurve": {"Name": fan.curve},
            "SelectedCommandStepUp": 100,
            "SelectedCommandStepDown": 100,
        }
        for fan in plan.fans
    ]
    return FanControl(
        {
            "FanControl": {
                "FanCurves": curves,
                "CustomSensors": mixes,
                "Controls": controls,
            }
        }
    )
