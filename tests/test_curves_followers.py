"""A pump can follow a fan that gets a new curve. It must not slow down with it."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from fake_fancontrol import CPU, EMPTY, EXHAUST, FRONT, FakeFanControl, sensors
from test_curves_samples import FRONT as HEARD
from test_curves_samples import cooling, one_at_a_time, profile, sound, warmer
from test_fancontrol_following import FOLLOWERS, Entry, config_with, mix, on, sync

from acousticurve.curves.builder import build_plan
from acousticurve.curves.config import as_object, identifier, number, objects
from acousticurve.curves.current import current_curve
from acousticurve.curves.export import Export, export_config

WARM = "Time/Slow CPU"
FANS = {FRONT: "Front", EMPTY: "Top"}
TODAY = {**FANS, CPU: "CPU"}

type Case = tuple[Sequence[Entry], Sequence[Entry], Sequence[Entry]]
FOLLOWS = [on(f"Sync {FRONT}", EXHAUST, "Exhaust")]
KEPT: dict[str, tuple[Case, Entry]] = {
    "sync": ((FOLLOWS, [sync(FRONT)], []), on("Quiet", FRONT, "Front")),
    "slower than the other fan": (
        (FOLLOWS, [sync(FRONT, -10)], []),
        on("Quiet", FRONT, "Front"),
    ),
    "a fan with a minimum": (
        (FOLLOWS, [sync(FRONT)], []),
        on("Quiet", FRONT, "Front", MinimumPercent=55),
    ),
    "with an offset of its own": (
        (
            [on(f"Sync {FRONT}", EXHAUST, "Exhaust", SelectedOffset=10)],
            [sync(FRONT)],
            [],
        ),
        on("Quiet", FRONT, "Front", MinimumPercent=55),
    ),
    "with the same minimum and an offset": (
        (
            [
                on(
                    f"Sync {FRONT}",
                    EXHAUST,
                    "Exhaust",
                    SelectedOffset=5,
                    MinimumPercent=55,
                )
            ],
            [sync(FRONT)],
            [],
        ),
        on("Quiet", FRONT, "Front", MinimumPercent=55),
    ),
    "a fan at a fixed speed": (
        (FOLLOWS, [sync(FRONT)], []),
        on("Quiet", FRONT, "Front", ManualControl=True, ManualControlValue=70),
    ),
    "the highest of two": (
        (
            [on("Both", EXHAUST, "Exhaust")],
            [sync(FRONT), mix("Both", 0, "Memory", f"Sync {FRONT}")],
            [],
        ),
        on("Quiet", FRONT, "Front"),
    ),
    "a fan that follows another one with a new curve": (
        (
            [*FOLLOWS, on("Quiet", EMPTY, "Top")],
            [sync(FRONT), sync(EMPTY)],
            [],
        ),
        on(f"Sync {EMPTY}", FRONT, "Front"),
    ),
}


def export(case: Case, front: Entry) -> tuple[Entry, Export]:
    controls, curves, customs = case
    config = config_with([*controls, front], curves, customs)
    # The top fan has a new curve too, unless it is one of those that follow.
    fans = (
        [FRONT, EMPTY] if "Top" in str(controls) and "Sync" in str(front) else [FRONT]
    )
    steps = one_at_a_time(lambda p: {CPU: 60 + warmer(p[FRONT], 5)}, fans)
    result = replace(cooling(steps, {CPU: 90}, names={CPU: "CPU"}), fans=FANS)
    heard = [replace(sound(HEARD), identifier=fan, name=FANS[fan]) for fan in fans]
    return config, export_config(
        build_plan(profile(*heard), result, config), config, TODAY
    )


def speeds(folder: Path, config: Entry) -> list[float]:
    """Of the exhaust, at rising temperatures of the CPU."""
    fake = FakeFanControl.with_config(folder, config, sensors())
    controls = objects(as_object(config["FanControl"]), "Controls")
    (own,) = [c for c in controls if identifier(c) == EXHAUST]
    if own["ManualControl"] is True:
        by_hand = number(own, "ManualControlValue") + number(own, "SelectedOffset")
        return [by_hand] * 11
    found: list[float] = []
    for degrees in range(20, 101, 8):
        fake.set_value(CPU, degrees)
        fake.set_value(WARM, degrees)
        percent = fake.values([EXHAUST])[EXHAUST]
        assert percent is not None
        found.append(percent)
    return found


@pytest.mark.parametrize("how", KEPT)
def test_a_follower_runs_at_least_as_fast_as_before(tmp_path: Path, how: str) -> None:
    config, made = export(*KEPT[how])
    before = speeds(tmp_path / "before", config)
    after = speeds(tmp_path / "after", made.config)
    assert all(new >= old for new, old in zip(after, before, strict=True))
    assert min(after) < 100, "nor does it get loud"
    (note,) = [note for note in made.notes if note.startswith("Exhaust")]
    assert "followed Front, which now has a new curve" in note
    assert "as fast as before" in note


@pytest.mark.parametrize("how", FOLLOWERS)
def test_no_way_to_follow_makes_a_fan_slower(tmp_path: Path, how: str) -> None:
    config, made = export(FOLLOWERS[how], on("Quiet", FRONT, "Front"))
    before = speeds(tmp_path / "before", config)
    after = speeds(tmp_path / "after", made.config)
    assert all(new >= old for new, old in zip(after, before, strict=True))
    assert any(note.startswith("Exhaust") for note in made.notes)


UNCLEAR: dict[str, Case] = {
    "faster than the other fan": (FOLLOWS, [sync(FRONT, 10)], []),
    "a mix that contains itself": (
        [on("Loop", EXHAUST, "Exhaust")],
        [sync(FRONT), mix("Loop", 0, "Loop", f"Sync {FRONT}")],
        [],
    ),
    "a curve of an unknown kind": (
        [on("Odd", EXHAUST, "Exhaust", SelectedOffset=-10)],
        [{"Name": "Odd", "CommandMode": 0, "Leader": FRONT}],
        [],
    ),
}


@pytest.mark.parametrize("how", UNCLEAR)
def test_a_follower_that_nobody_can_copy_runs_at_full_speed(how: str) -> None:
    _, made = export(UNCLEAR[how], on("Quiet", FRONT, "Front"))
    controls = objects(as_object(made.config["FanControl"]), "Controls")
    (own,) = [c for c in controls if identifier(c) == EXHAUST]
    assert own["Enable"] is True and own["ManualControl"] is True
    assert own["ManualControlValue"] == 100 and own["SelectedOffset"] == 0
    assert any("Exhaust" in note and "100%" in note for note in made.notes)


def test_a_fan_on_its_own_curve_is_left_alone() -> None:
    case: Case = ([on("Memory", EXHAUST, "Exhaust")], [sync(FRONT)], [])
    config, made = export(case, on("Quiet", FRONT, "Front"))
    before = objects(as_object(config["FanControl"]), "Controls")[0]
    assert objects(as_object(made.config["FanControl"]), "Controls")[0] == before
    assert not any("Exhaust" in note for note in made.notes)


AUTO: Entry = {
    "Name": "Auto",
    "IsHidden": False,
    "CommandMode": 0,
    "SelectedTempSource": {"Identifier": CPU},
    "IdleTemperature": 45,
    "LoadTemperature": 70,
    "MinFanSpeed": 30,
    "MaxFanSpeed": 100,
    "Step": 2,
    "Deadband": 5,
    "SelectedResponseTime": 5,
}


def controls_of(made: Export) -> dict[str, Entry]:
    controls = objects(as_object(made.config["FanControl"]), "Controls")
    return {identifier(control): control for control in controls}


def test_an_auto_curve_goes_on_for_those_that_had_it() -> None:
    """It looks for the speed that holds a temperature. What it gives depends on the
    temperatures so far and on nothing of the fan, so a follower can have it itself."""
    case: Case = (FOLLOWS, [AUTO, sync(FRONT)], [])
    config, made = export(case, on("Auto", FRONT, "Front"))
    controls = controls_of(made)
    assert controls[EXHAUST]["SelectedFanCurve"] == {"Name": "Auto"}
    assert controls[FRONT]["SelectedFanCurve"] != {"Name": "Auto"}
    assert AUTO in objects(as_object(made.config["FanControl"]), "FanCurves")
    assert current_curve(config, FRONT) is None, "it has no line to draw"


def test_a_fan_on_an_auto_curve_without_a_new_one_is_left_alone() -> None:
    case: Case = ([on("Auto", EXHAUST, "Exhaust")], [AUTO], [])
    config, made = export(case, on("Quiet", FRONT, "Front"))
    before = objects(as_object(config["FanControl"]), "Controls")[0]
    assert controls_of(made)[EXHAUST] == before
    assert not any("Exhaust" in note for note in made.notes)


def test_a_mix_with_an_auto_curve_is_copied_too() -> None:
    parts = mix("Both", 0, "Auto", f"Sync {FRONT}")
    case: Case = ([on("Both", EXHAUST, "Exhaust")], [AUTO, sync(FRONT), parts], [])
    _, made = export(case, on("Quiet", FRONT, "Front"))
    name = as_object(controls_of(made)[EXHAUST]["SelectedFanCurve"])["Name"]
    curves = objects(as_object(made.config["FanControl"]), "FanCurves")
    (joined,) = [curve for curve in curves if curve["Name"] == name]
    assert joined["SelectedFanCurves"] == [{"Name": "Auto"}, {"Name": "Quiet"}]
