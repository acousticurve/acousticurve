"""Fewer curves and sensors in FanControl, with the same speeds."""

import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path

import pytest
from exported import sensors_of
from fake_fancontrol import FakeFanControl
from planned import never_slower
from test_curves_export import plan as usual_plan
from test_curves_export import user_config
from test_curves_loop import FanControl
from test_curves_samples import CPU, FRONT, GPU, RAM, RAM2, REAR, TODAY

from acousticurve.curves import export
from acousticurve.curves.config import objects, section_of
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
)
from acousticurve.curves.plan import Sensor as NewSensor
from acousticurve.fancontrol.rpc import Sensor

SSD, SSD2, SSD3 = (f"/nvme/0/temperature/{number}" for number in range(3))
OTHER_SSD = "/nvme/1/temperature/0"
NAMES = {CPU: "CPU", GPU: "GPU", RAM: "DIMM A", RAM2: "DIMM B", SSD: "S1", SSD2: "S2"}
LOW: Sequence[Point] = ((20, 20), (60, 20), (70, 60), (73, 100))
HIGH: Sequence[Point] = ((20, 30), (80, 30), (90, 50), (93, 100))

type Parts = Mapping[str, tuple[str, Sequence[Point]]]
"""Of one fan: for each part, its sensor and its points."""


def a_plan(
    front: Parts,
    rear: Parts | None = None,
    sensors: Sequence[NewSensor] = (),
    kinds: Mapping[str, str] | None = None,
) -> CurvePlan:
    """kinds: what each sensor measures, such as "CPU"."""
    made = usual_plan()
    curves: list[Curve] = []
    for name, parts in (("Front intakes", front), ("Exhaust", rear or front)):
        graphs = [
            GraphCurve(
                f"{name} from {part}",
                sensor,
                tuple(points),
                2,
                10,
                5,
                part=(kinds or {}).get(sensor, ""),
                measures=(sensor,),
            )
            for part, (sensor, points) in parts.items()
        ]
        names = tuple(graph.name for graph in graphs)
        curves += [*graphs, HighestCurve(f"{name} (highest)", names)]
    usual = made.temperatures[0]
    cool = tuple(
        replace(usual, name=one, sensors=(one,), predicted_c=20.0)
        for one in kinds or ()
    )
    fans = tuple(
        replace(fan, curve=f"{fan.name} (highest)")
        for fan in made.fans
        if fan.identifier in (FRONT, REAR)
    )
    return replace(
        made,
        fans=fans,
        curves=tuple(curves),
        sensors=tuple(sensors),
        names=NAMES,
        temperatures=cool,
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


USUAL_CONTROL: Mapping[str, object] = {
    "Enable": True,
    "ManualControl": False,
    "SelectedOffset": 0,
    "MinimumPercent": 0,
    "MaximumPercent": 100,
}
DRIVE = {SSD: "SSD", SSD2: "SSD", SSD3: "SSD"}
EARLY: Sequence[Point] = ((20, 20), (50, 20), (60, 50), (73, 100))
"""Faster than LOW below 70 °C, and slower above. Both reach 100% at 73 °C."""


def under_load(plan: CurvePlan, degrees: Mapping[str, float]) -> CurvePlan:
    """With what each part is expected to have."""
    usual = plan.temperatures[0]
    return replace(
        plan,
        temperatures=tuple(
            replace(usual, name=one, sensors=(one,), predicted_c=celsius)
            for one, celsius in degrees.items()
        ),
    )


@dataclass(frozen=True)
class Other:
    """What differs in the curve of the second drive."""

    points: Sequence[Point] = EARLY
    response_up_s: float = 2
    response_down_s: float = 10
    slower_after_c: float = 5

    def of(self, curve: GraphCurve) -> GraphCurve:
        return replace(
            curve,
            points=tuple(self.points),
            response_up_s=self.response_up_s,
            response_down_s=self.response_down_s,
            slower_after_c=self.slower_after_c,
        )


def test_sensors_of_a_part_follow_the_fastest_of_their_curves() -> None:
    both = {"CPU": (CPU, HIGH), "S3": (SSD3, LOW)}
    front = {**both, "S1": (SSD, LOW), "S2": (SSD2, EARLY)}
    rear = {**both, "S1": (SSD, EARLY), "S2": (SSD2, LOW)}
    plan = a_plan(front, rear, kinds=DRIVE)
    made = with_fewer_cards(plan)
    points = parts_of(made, FRONT)[frozenset(DRIVE)]
    assert points[0] == (20, 20) and points[-1] == (73, 100)
    (shared,) = made.sensors
    assert shared.name == "SSD (hottest)"
    assert "Front intakes and Exhaust from SSD (hottest)" in {
        curve.name for curve in made.curves
    }
    never_slower(plan, made)


def test_only_sensors_of_one_device_join() -> None:
    """One drive can be warm while another is cool. Joined, the warm one could get the
    faster curve of the cool one at any time, not only under full load."""
    drives = {"S1": (SSD, LOW), "S2": (SSD2, EARLY), "S3": (SSD3, LOW)}
    later = ((20, 20), (65, 20), (70, 50), (73, 100))
    three = {"CPU": (CPU, HIGH), **drives, "S4": (OTHER_SSD, later)}
    plan = a_plan(three, kinds={**DRIVE, OTHER_SSD: "SSD"})
    made = with_fewer_cards(plan)
    assert parts_of(made, FRONT).keys() == {
        frozenset([CPU]),
        frozenset(DRIVE),
        frozenset([OTHER_SSD]),
    }
    never_slower(plan, made)


def test_sensors_of_a_part_stay_apart_where_it_saves_nothing() -> None:
    """Joined, they make a fan faster than each of them asks for."""
    parts = {"CPU": (CPU, HIGH), "S1": (SSD, LOW), "S2": (SSD2, EARLY)}
    other = {"CPU": (CPU, LOW)}
    plan = a_plan(parts, other, kinds=DRIVE)
    made = with_fewer_cards(plan)
    assert cards(made) == cards(plan) - 1, "only the (highest) of a single curve goes"
    assert parts_of(made, FRONT)[frozenset([SSD])] == LOW


@pytest.mark.parametrize(
    ("other", "kind"),
    [
        (Other(slower_after_c=7), "SSD"),
        (Other(response_up_s=5), "SSD"),
        (Other(response_down_s=30), "SSD"),
        (Other(points=(*EARLY[:-1], (74, 100))), "SSD"),
        (Other(points=(*EARLY[:-1], (72.4, 100), (73, 100))), "SSD"),
        (Other(), "RAM"),
        (Other(), ""),
    ],
)
def test_unlike_parts_do_not_join(other: Other, kind: str) -> None:
    """Another limit, another timing, full speed much sooner, or another part."""
    parts = {"S1": (SSD, LOW), "S2": (SSD2, EARLY)}
    plan = a_plan(parts, kinds={SSD: "SSD", SSD2: kind})
    curves = [
        other.of(c) if isinstance(c, GraphCurve) and c.sensor == SSD2 else c
        for c in plan.curves
    ]
    made = with_fewer_cards(replace(plan, curves=tuple(curves)))
    assert parts_of(made, FRONT).keys() == {frozenset([SSD]), frozenset([SSD2])}


def test_sensors_that_are_gone_change_as_little_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One takes no other with it, and without any of a group the fans run at what their
    other curves ask for."""
    drives = {"S1": (SSD, LOW), "S2": (SSD2, EARLY), "S3": (SSD3, LOW)}
    plan = a_plan({"CPU": (CPU, HIGH), **drives}, kinds=DRIVE)
    plan = replace(plan, names={**NAMES, SSD3: "S3"})
    shown = [Sensor(one, "Temperature", "", "", 30.0) for one in (CPU, *DRIVE)]
    names = {**TODAY, **plan.names}
    own = user_config()
    section = section_of(own)
    section["Controls"] = [{**USUAL_CONTROL, **c} for c in objects(section, "Controls")]
    own = {**own, "FanControl": section}
    fewer = export_config(plan, own, names).config

    def as_planned(plan: CurvePlan) -> CurvePlan:
        return plan

    monkeypatch.setattr(export, "with_fewer_cards", as_planned)
    usual = export_config(plan, own, names).config
    assert len(sensors_of(fewer)) > len(sensors_of(usual))
    before, after = (
        FakeFanControl.with_config(tmp_path / name, config, shown)
        for name, config in (("usual", usual), ("fewer", fewer))
    )
    for there in product((True, False), repeat=4):
        for warm in (55, 65, 72, 73):
            for sensor, known in zip((CPU, *DRIVE), there, strict=True):
                for fake in (before, after):
                    fake.set_value(sensor, warm if known else None)
            old, new = (fake.values([FRONT, REAR]) for fake in (before, after))
            for fan, percent in old.items():
                found = new[fan]
                assert (found is None) == (percent is None)
                assert (found or 0) >= (percent or 0) - 0.001
                if not any(there[1:]):
                    assert found == percent


def test_sensors_of_a_part_join_only_if_no_fan_gets_faster_under_full_load() -> None:
    """The check of the new speeds ran with what each part asks for by itself."""
    drives = {"S1": (SSD, LOW), "S2": (SSD2, EARLY), "S3": (SSD3, LOW)}
    plan = a_plan({"CPU": (CPU, HIGH), **drives}, kinds=DRIVE)
    for load, join in (
        ({SSD: 45.0, SSD2: 60.0}, True),  # the one with the faster curve is hotter
        ({SSD: 60.0, SSD2: 40.0}, False),  # it would get the 50% of the other
        ({SSD: 49.0, SSD2: 40.0}, False),  # the same in a warmer room
        ({SSD: 60.0, SSD2: 40.0, CPU: 90.0}, True),  # which the CPU asks for anyway
    ):
        made = with_fewer_cards(under_load(plan, {SSD3: 20.0, **load}))
        assert (frozenset(DRIVE) in parts_of(made, FRONT)) == join, load


def test_a_sensor_joins_none_if_nobody_knows_how_hot_it_gets() -> None:
    drives = {"S1": (SSD, LOW), "S2": (SSD2, EARLY), "S3": (SSD3, LOW)}
    plan = a_plan({"CPU": (CPU, HIGH), **drives}, kinds=DRIVE)
    made = with_fewer_cards(under_load(plan, {SSD: 20.0, SSD3: 20.0}))
    assert frozenset([SSD2]) in parts_of(made, FRONT)


def test_long_names_of_fans_are_cut() -> None:
    plan = a_plan({"CPU": (CPU, HIGH), "S1": (SSD, LOW)})
    long = tuple(replace(f, name=f"{f.name} with a very long name") for f in plan.fans)
    names = [curve.name for curve in with_fewer_cards(replace(plan, fans=long)).curves]
    assert names[0] == "Front intakes with a very long name and 1 other from CPU"


@pytest.mark.parametrize("seed", range(40))
def test_no_fan_gets_slower_at_any_temperature(seed: int) -> None:
    plan = random_plan(random.Random(seed))
    made = with_fewer_cards(plan)
    never_slower(plan, made)
    never_slower(made, with_fewer_cards(made))


def random_plan(rng: random.Random) -> CurvePlan:
    ramps = [
        LOW,
        EARLY,
        HIGH,
        ((20, 25), (70, 25), (71, 40), (71.001, 60), (75, 100)),
        ((20, 25), (62, 25), (72, 45), (72.001, 60), (75, 100)),
    ]
    sensors = [CPU, GPU, RAM, RAM2, SSD, SSD2]

    def parts() -> Parts:
        return {NAMES[one]: (one, rng.choice(ramps)) for one in sensors}

    kinds = {**DRIVE, RAM: "RAM", RAM2: "RAM", CPU: "CPU", GPU: "GPU"}
    return a_plan(parts(), parts(), kinds=kinds)


@pytest.mark.parametrize("seed", range(12))
def test_full_speed_never_comes_later(seed: int) -> None:
    """Also while temperatures move, which is when the waiting of a curve counts."""
    rng = random.Random(seed)
    plan = random_plan(rng)
    fewer = with_fewer_cards(plan)
    assert cards(fewer) <= cards(plan)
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
