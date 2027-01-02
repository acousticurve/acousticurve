import copy
import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from exported import curves_of, missing, sensors_of
from test_curves_samples import (
    CPU,
    FRONT,
    GPU,
    NAMES,
    RAM,
    RAM2,
    REAR,
    TODAY,
    cooling,
    one_at_a_time,
    profile,
    sound,
    spiky,
    warmer,
)

from acousticurve.curves.builder import build_plan
from acousticurve.curves.config import as_object, objects, section_of
from acousticurve.curves.export import export_config
from acousticurve.curves.plan import CurveError, CurvePlan, GraphCurve
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.fancontrol.testconfig import make_test_config

SHOWN = [Sensor(one, "Temperature", "", "", 40.0) for one in (CPU, GPU, RAM, RAM2)]


def user_config() -> dict[str, object]:
    return {
        "__VERSION__": "291",
        "FanControl": {
            "Controls": [
                {
                    "NickName": "Front",
                    "Identifier": FRONT,
                    "IsHidden": False,
                    "Enable": False,
                    "SelectedFanCurve": None,
                    "SelectedOffset": 0,
                    "MinimumPercent": 0,
                    "SelectedCommandStepUp": 50,
                    "SelectedCommandStepDown": 50,
                    "ManualControlValue": 40,
                    "ManualControl": True,
                    "Calibration": [[0, 0, False], [100, 1500, True]],
                },
                {
                    "NickName": "Back",
                    "Identifier": REAR,
                    "Enable": True,
                    "SelectedFanCurve": {"Name": "Old"},
                    "SelectedCommandStepUp": 8,
                    "SelectedCommandStepDown": 8,
                    "ManualControl": False,
                },
                {
                    "NickName": "Pump",
                    "Identifier": "/chip/control/9",
                    "Enable": True,
                    "SelectedFanCurve": {"Name": "Old"},
                    "ManualControl": False,
                },
            ],
            "CustomSensors": [
                {
                    "SelectedTempSource": {"Identifier": GPU},
                    "NickName": "CPU (averaged)",
                    "Identifier": "Time/CPU (averaged)",
                    "IsHidden": False,
                    "SelectedTime": 5,
                }
            ],
            "FanCurves": [
                {"Name": "Old", "IsHidden": False, "CommandMode": 0, "Percent": 50},
                {"Name": "Exhaust from CPU", "CommandMode": 0, "Percent": 30},
            ],
            "FanSensors": [{"Identifier": "/chip/fan/0", "NickName": "Front"}],
        },
        "Sensors": {"DisabledPlugins": []},
        "MainWindow": {"Fahrenheit": True},
    }


def plan(config: Mapping[str, object] | None = None) -> CurvePlan:
    steps = one_at_a_time(
        lambda p: {
            CPU: 70 + warmer(p[REAR], 4),
            GPU: 70 + warmer(p[FRONT], 12),
            RAM: 46 + warmer(p[REAR], 9),
            RAM2: 47 + warmer(p[REAR], 9),
        },
        (FRONT, REAR),
    )
    limits = {CPU: 85.0, GPU: 80.0, RAM: 56.0, RAM2: 56.0}
    fans = profile(sound(FRONT, bad=[(35, 45)]), sound(REAR))
    result = cooling(steps, limits, {CPU: spiky(45)})
    return build_plan(fans, result, config or user_config())


def new_config(
    plan: CurvePlan, config: Mapping[str, object], names_now: Mapping[str, str]
) -> dict[str, object]:
    return export_config(plan, config, names_now).config


def by_name(config: dict[str, object], key: str, name: str) -> dict[str, object]:
    items = objects(section_of(config), key)
    (found,) = [i for i in items if name in (i.get("Name"), i.get("NickName"))]
    return found


def test_the_users_config_is_not_modified() -> None:
    config = user_config()
    before = copy.deepcopy(config)
    exported = new_config(plan(), config, TODAY)
    assert config == before
    section = exported["FanControl"]
    assert isinstance(section, dict)
    section["FanSensors"][0]["NickName"] = "changed"
    assert config == before


def test_everything_else_stays_as_it_was() -> None:
    config = with_sensor_in_use(user_config())
    exported = new_config(plan(), config, TODAY)
    assert [*exported] == [*config]
    assert {k: v for k, v in exported.items() if k != "FanControl"} == {
        k: v for k, v in config.items() if k != "FanControl"
    }
    old, new = section_of(config), section_of(exported)
    assert [*new] == [*old] and new["FanSensors"] == old["FanSensors"]
    (used, _), (sensor,) = objects(old, "FanCurves"), objects(old, "CustomSensors")
    assert objects(new, "FanCurves")[0] == used
    assert objects(new, "CustomSensors")[0] == sensor
    assert by_name(exported, "Controls", "Pump") == by_name(config, "Controls", "Pump")
    changed = by_name(exported, "Controls", "Front")
    before = by_name(config, "Controls", "Front")
    assert changed["ManualControlValue"] == before["ManualControlValue"]


def adjusted_config(**changes: object) -> dict[str, object]:
    """The user's, with these settings on the front intakes."""
    config = user_config()
    section = as_object(config["FanControl"])
    front, *others = objects(section, "Controls")
    controls = [{**front, **changes}, *others]
    return {**config, "FanControl": {**section, "Controls": controls}}


ADJUSTED = {
    "SelectedOffset": -10,
    "MinimumPercent": 30,
    "MaximumPercent": 60,
    "SelectedStop": 25,
}


def test_the_curves_run_as_the_test_measured_the_fans() -> None:
    config = adjusted_config(**ADJUSTED)
    front = by_name(new_config(plan(), config, TODAY), "Controls", "Front")
    tested = make_test_config(config, [FRONT], [], Path("/data")).config
    measured = by_name(tested, "Controls", "Front")
    for key in (*ADJUSTED, "Calibration"):
        assert front[key] == measured[key]


def test_the_notes_say_what_was_reset() -> None:
    skipping = [[0, 0, False], [20, 300, True], [100, 1500, False]]
    config = adjusted_config(**ADJUSTED, Calibration=skipping)
    (note,) = export_config(plan(), config, TODAY).notes
    assert note.startswith("Front intakes: ")
    for words in (
        "offset of -10%",
        "minimum of 30%",
        "maximum of 60%",
        "stop below 25%",
        "speeds to skip",
    ):
        assert words in note


def test_nothing_to_reset_gives_no_note() -> None:
    config = adjusted_config(Calibration=[[0, 0, False]], SelectedOffset=None)
    assert export_config(plan(), config, TODAY).notes == ()


def test_speeds_to_skip_that_the_curve_skips_itself_need_no_note() -> None:
    skipping = [[0, 0, False], [55, 900, True], [100, 1500, False]]
    config = adjusted_config(Calibration=skipping, SelectedOffset=None)
    made = plan(config)
    assert made.fans[0].skips == ((35, 45), (55, 55))
    assert export_config(made, config, TODAY).notes == ()


def test_the_start_percent_stays_for_a_fan_that_is_stopped() -> None:
    config = adjusted_config(SelectedStart=35)
    front = by_name(new_config(plan(), config, TODAY), "Controls", "Front")
    assert front["SelectedStart"] == 35


def test_an_identifier_that_now_belongs_to_another_fan_is_refused() -> None:
    renamed = {**TODAY, FRONT: "Side fan"}
    with pytest.raises(CurveError, match=r'"Front intakes".*"Side fan".*tests again'):
        new_config(plan(), user_config(), renamed)
    with pytest.raises(CurveError, match="no longer find it"):
        new_config(plan(), user_config(), NAMES)


def test_the_fans_use_their_new_curves() -> None:
    exported = new_config(plan(), user_config(), TODAY)
    front = by_name(exported, "Controls", "Front")
    assert front["SelectedFanCurve"] == {"Name": "Front intakes (highest)"}
    assert front["Enable"] is True and front["ManualControl"] is False
    assert front["SelectedCommandStepUp"] == 8
    assert front["SelectedCommandStepDown"] == 3


def test_a_graph_curve_as_fancontrol_stores_it() -> None:
    exported = new_config(plan(), user_config(), TODAY)
    curve = by_name(exported, "FanCurves", "Front intakes from GPU")
    points = curve.pop("Points")
    assert curve == {
        "Name": "Front intakes from GPU",
        "IsHidden": True,
        "CommandMode": 0,
        "SelectedTempSource": {"Identifier": "Time/GPU (averaged)"},
        "MaximumTemperature": 100,
        "MinimumTemperature": 20,
        "MaximumCommand": 100,
        "HysteresisConfig": {
            "ResponseTimeUp": 0,
            "ResponseTimeDown": 10,
            "HysteresisValueUp": 2,
            "HysteresisValueDown": 7,
            "IgnoreHysteresisAtLimits": True,
        },
    }
    assert isinstance(points, list)
    assert points[0] == "20,20" and points[-1] == "83,100"
    assert all(isinstance(p, str) and p.count(",") == 1 for p in points)


def test_limits_over_a_hundred_degrees_widen_the_graph() -> None:
    made = plan()
    curves = tuple(
        replace(c, points=((20, 20), (105, 100))) if isinstance(c, GraphCurve) else c
        for c in made.curves
    )
    exported = new_config(replace(made, curves=curves), user_config(), TODAY)
    curve = by_name(exported, "FanCurves", "Front intakes from GPU")
    assert curve["MaximumTemperature"] == 105


def with_pump_on(curve: str, config: dict[str, object]) -> dict[str, object]:
    section = section_of(config)
    controls = objects(section, "Controls")
    controls[2]["SelectedFanCurve"] = {"Name": curve}
    return {**config, "FanControl": {**section, "Controls": controls}}


def with_sensor_in_use(config: dict[str, object]) -> dict[str, object]:
    """By the curve that the pump has."""
    section = section_of(config)
    curves = objects(section, "FanCurves")
    curves[0] |= {"SelectedTempSource": {"Identifier": "Time/CPU (averaged)"}}
    return {**config, "FanControl": {**section, "FanCurves": curves}}


def test_names_never_clash_with_the_users() -> None:
    config = with_sensor_in_use(user_config())
    section = section_of(config)
    mixed: dict[str, object] = {
        "Name": "Both",
        "SelectedMixFunction": 0,
        "SelectedFanCurves": [{"Name": "Old"}, {"Name": "Exhaust from CPU"}],
    }
    section["FanCurves"] = [*objects(section, "FanCurves"), mixed]
    config = with_pump_on("Both", {**config, "FanControl": section})
    exported = new_config(plan(), config, TODAY)
    section = section_of(exported)
    names = [str(c["Name"]).lower() for c in objects(section, "FanCurves")]
    identifiers = [c["Identifier"] for c in objects(section, "CustomSensors")]
    assert len(set(names)) == len(names)
    assert len(set(identifiers)) == len(identifiers)
    averaged = by_name(exported, "CustomSensors", "CPU (averaged) 2")
    assert averaged == {
        "SelectedTempSource": {"Identifier": CPU},
        "NickName": "CPU (averaged) 2",
        "Identifier": "Time/CPU (averaged) 2",
        "IsHidden": True,
        "SelectedTime": averaged["SelectedTime"],
    }
    renamed = by_name(exported, "FanCurves", "Exhaust from CPU 2")
    assert by_name(exported, "FanCurves", "Exhaust from CPU")["Percent"] == 30
    assert renamed["SelectedTempSource"] == {"Identifier": "Time/CPU (averaged) 2"}
    joined = by_name(exported, "FanCurves", "Exhaust (highest)")
    assert joined["SelectedMixFunction"] == 0
    assert joined["SelectedFanCurves"] == [
        {"Name": "Exhaust from CPU 2"},
        {"Name": "Exhaust from DIMM (hottest)"},
        {"Name": "Exhaust if GPU stays too hot"},
    ]


def test_the_hottest_of_like_sensors() -> None:
    exported = new_config(plan(), user_config(), TODAY)
    assert by_name(exported, "CustomSensors", "DIMM (hottest)") == {
        "NickName": "DIMM (hottest)",
        "Identifier": "Mix/DIMM (hottest)",
        "IsHidden": True,
        "AllowMissingSensor": True,
        "SelectedMixFunction": 1,
        "SelectedSensors": [{"Identifier": RAM}, {"Identifier": RAM2}],
    }


def test_only_the_curve_that_a_fan_has_is_shown() -> None:
    exported = new_config(plan(), with_sensor_in_use(user_config()), TODAY)
    shown = [c["Name"] for c in curves_of(exported).values() if not c.get("IsHidden")]
    assert shown == ["Old", "Front intakes (highest)", "Exhaust (highest)"]
    old, *new = sensors_of(exported).values()
    assert old["IsHidden"] is False and all(one["IsHidden"] is True for one in new)


def test_a_fan_with_a_single_new_curve_shows_it() -> None:
    made = plan()
    (front, *_) = (c for c in made.curves if c.name.startswith("Front"))
    fans = (replace(made.fans[0], curve=front.name), made.fans[1])
    exported = new_config(replace(made, fans=fans), user_config(), TODAY)
    assert curves_of(exported)[front.name]["IsHidden"] is False


def test_curves_that_no_fan_uses_any_more_are_left_out() -> None:
    config = adjusted_config(Enable=True, SelectedFanCurve={"Name": "Exhaust from CPU"})
    section = section_of(config)
    unused = {"Name": "Never", "SelectedFanCurves": [{"Name": "Old"}]}
    curves = [*objects(section, "FanCurves"), unused]
    config = {**config, "FanControl": {**section, "FanCurves": curves}}
    made = export_config(plan(), config, TODAY)
    assert made.left_out == ("Exhaust from CPU", "Never")
    assert curves_of(made.config)["Exhaust from CPU"] != curves[1], "a new one"
    assert "Exhaust from CPU 2" not in curves_of(made.config)
    assert not missing(made.config, SHOWN)
    curves.append({"Name": "Strange", "Level": 3})
    made = export_config(plan(), config, TODAY)
    assert made.left_out == () and "Exhaust from CPU 2" in curves_of(made.config)


def test_a_config_of_the_app_gets_the_same_curves_again() -> None:
    once = export_config(plan(), user_config(), TODAY)
    assert {*once.sensors} == sensors_of(once.config).keys()
    again = export_config(plan(), once.config, TODAY, once.sensors)
    assert again.config == once.config and {*again.sensors} == {*once.sensors}
    assert len(again.left_out) == len(plan().curves)


def test_sensors_that_nothing_uses_any_more_are_left_out() -> None:
    """Also those of a config that version 0.1.2 or older made, which did not note them,
    and the user's own, as their own config still has them."""
    once = export_config(plan(), user_config(), TODAY)
    new = sensors_of(once.config)["Time/CPU (averaged)"]
    assert new["SelectedTempSource"] == {"Identifier": CPU}, "theirs was for the GPU"
    assert once.left_out_sensors == ("CPU (averaged)",)
    again = export_config(plan(), once.config, TODAY)
    assert sensors_of(again.config).keys() == sensors_of(once.config).keys()
    front = by_name(again.config, "Controls", "Front")
    assert front["SelectedFanCurve"] == {"Name": "Front intakes (highest)"}
    assert not missing(again.config, SHOWN)
    noted = export_config(plan(), once.config, TODAY, once.sensors)
    assert noted.left_out_sensors == (), "only those of the user are told"


def test_a_sensor_that_a_running_fan_needs_stays() -> None:
    made = export_config(plan(), with_sensor_in_use(user_config()), TODAY)
    assert "Time/CPU (averaged)" in sensors_of(made.config)
    assert made.left_out_sensors == () and "Old" in curves_of(made.config)


@pytest.mark.parametrize("enabled", [True, None, False])
def test_only_a_fan_that_is_turned_off_loses_its_curve(enabled: bool | None) -> None:
    """FanControl leaves such a header to the motherboard, as before. Without the field,
    or with anything else than a clear no, the fan may be running."""
    config = with_pump_on("Exhaust from CPU", user_config())
    section = section_of(config)
    controls = objects(section, "Controls")
    controls[2]["Enable"] = enabled
    if enabled is None:
        del controls[2]["Enable"]
    config = {**config, "FanControl": {**section, "Controls": controls}}
    made = export_config(plan(), config, TODAY)
    pump = by_name(made.config, "Controls", "Pump")
    off = enabled is False
    assert ("Exhaust from CPU" in made.left_out) is off
    assert pump["SelectedFanCurve"] == (None if off else {"Name": "Exhaust from CPU"})
    assert {**pump, "SelectedFanCurve": 0} == {**controls[2], "SelectedFanCurve": 0}
    assert not missing(made.config, SHOWN)


def test_a_fan_that_is_turned_off_keeps_a_curve_that_another_one_needs() -> None:
    config = with_pump_on("Old", user_config())
    section = section_of(config)
    off: dict[str, object] = {
        "Identifier": "/chip/control/7",
        "Enable": False,
        "NickName": "Off",
        "SelectedFanCurve": {"Name": "Old"},
    }
    controls = [*objects(section, "Controls"), off]
    config = {**config, "FanControl": {**section, "Controls": controls}}
    made = export_config(plan(), config, TODAY)
    assert by_name(made.config, "Controls", "Off") == off


def test_a_sensor_of_the_app_that_the_new_curves_use_stays() -> None:
    once = export_config(plan(), user_config(), TODAY)
    again = export_config(plan(once.config), once.config, TODAY, once.sensors)
    averaged = {s for s in once.sensors if s.startswith("Time/")}
    assert averaged & sensors_of(again.config).keys()
    assert averaged & {*again.sensors}, "it is still the app's"
    assert not missing(again.config, SHOWN)
    assert sensors_of(again.config).keys() == sensors_of(once.config).keys()


def test_the_result_is_plain_json() -> None:
    exported = new_config(plan(), user_config(), TODAY)
    assert json.loads(json.dumps(exported)) == exported


def test_a_renumbered_sensor_is_refused() -> None:
    with pytest.raises(CurveError, match=r"CPU.*Core #5.*cooling test"):
        new_config(plan(), user_config(), {**TODAY, CPU: "Core #5"})
    missing = {s: n for s, n in TODAY.items() if s != RAM}
    with pytest.raises(CurveError, match="DIMM #1"):
        new_config(plan(), user_config(), missing)


def test_a_sensor_that_drives_no_curve_may_change() -> None:
    names = {**TODAY, "/other": "New"}
    assert new_config(plan(), user_config(), names)


def test_a_config_without_the_fans_or_sensors_is_refused() -> None:
    config = user_config()
    section = as_object(config["FanControl"])
    with pytest.raises(CurveError, match="Exhaust"):
        controls = objects(section, "Controls")[:1]
        new_config(
            plan(), {**config, "FanControl": {**section, "Controls": controls}}, TODAY
        )
    with pytest.raises(CurveError, match="config"):
        new_config(plan(), {}, TODAY)


def test_a_reused_sensor_must_still_be_there() -> None:
    made = plan()
    curves = tuple(
        replace(c, sensor="Time/Gone") if isinstance(c, GraphCurve) else c
        for c in made.curves
    )
    with pytest.raises(CurveError, match="Gone"):
        new_config(replace(made, curves=curves), user_config(), TODAY)


CARD_FAN = "/gpu-nvidia/0/control/1"
CARD_TODAY = {**TODAY, CARD_FAN: "Front intakes"}


def for_a_card(lowest: float, *, override: bool) -> tuple[CurvePlan, dict[str, object]]:
    """The plan with the front intakes on an NVIDIA card, starting at this speed."""
    made = plan()
    curves = tuple(
        replace(c, points=((20, lowest), *c.points[-2:]))
        if isinstance(c, GraphCurve) and c.name.startswith("Front")
        else c
        for c in made.curves
    )
    fans = tuple(
        replace(f, identifier=CARD_FAN) if f.identifier == FRONT else f
        for f in made.fans
    )
    monitor = {"ZeroRPMOverride": override}
    config = {
        **adjusted_config(Identifier=CARD_FAN, SelectedStart=30, SelectedStop=30),
        "Sensors": {"LibreHardwareMonitorSettings": monitor},
    }
    return replace(made, curves=curves, fans=fans), config


@pytest.mark.parametrize("override", [True, False])
@pytest.mark.parametrize("lowest", [1, 20, 29.5])
def test_a_graphics_card_gets_no_speed_it_cannot_run(
    lowest: float, override: bool
) -> None:
    with pytest.raises(CurveError, match=r"Front intakes.*30%"):
        new_config(*for_a_card(lowest, override=override), CARD_TODAY)


def test_zero_percent_on_a_card_needs_fancontrols_setting() -> None:
    with pytest.raises(CurveError, match="0% hardware curve override"):
        new_config(*for_a_card(0, override=False), CARD_TODAY)
    exported = new_config(*for_a_card(0, override=True), CARD_TODAY)
    front = by_name(exported, "Controls", "Front")
    # Between 0 and 30% FanControl then goes straight to 0.
    assert (front["SelectedStart"], front["SelectedStop"]) == (30, 30)
    export = export_config(*for_a_card(0, override=True), CARD_TODAY)
    assert not any("stop below" in note for note in export.notes)


def test_a_card_from_30_percent_on_needs_no_setting() -> None:
    exported = new_config(*for_a_card(30, override=False), CARD_TODAY)
    front = by_name(exported, "Controls", "Front")
    assert (front["SelectedStart"], front["SelectedStop"]) == (30, 0)


def test_older_configs_keep_their_section() -> None:
    config = user_config()
    config["Main"] = config.pop("FanControl")
    exported = new_config(plan(), config, TODAY)
    assert "FanControl" not in exported
    assert by_name(exported, "Controls", "Front")["Enable"] is True


PUMP = "/chip/control/9"


def follower(
    curves: Sequence[Mapping[str, object]], curve: str, **leader: object
) -> dict[str, object]:
    """The user's config with the pump on this curve."""
    config = adjusted_config(
        Enable=True, ManualControl=False, SelectedFanCurve={"Name": "Old"}, **leader
    )
    section = as_object(config["FanControl"])
    front, rear, pump = objects(section, "Controls")
    pump["SelectedFanCurve"] = {"Name": curve}
    own = [*objects(section, "FanCurves"), *curves]
    changed = {**section, "Controls": [front, rear, pump], "FanCurves": own}
    return {**config, "FanControl": changed}


def sync(fan: str, offset: float = 0) -> dict[str, object]:
    return {
        "Name": "Sync",
        "CommandMode": 0,
        "SelectedControl": {"Identifier": fan},
        "SelectedOffset": offset,
        "Proportional": False,
    }


def test_a_pump_that_follows_a_fan_with_a_new_curve_keeps_its_speeds() -> None:
    config = follower([sync(FRONT)], "Sync", MinimumPercent=30)
    export = export_config(plan(), config, TODAY)
    pump = by_name(export.config, "Controls", "Pump")
    assert pump["SelectedFanCurve"] == {"Name": "Old"}
    assert pump["MinimumPercent"] == 30, "as the fan had it"
    (note,) = [note for note in export.notes if note.startswith("Pump")]
    assert "Front intakes" in note


def test_a_fan_that_is_off_keeps_its_curve_if_a_running_one_follows_it() -> None:
    """FanControl may take the speed of the follower from that curve."""
    off = "/chip/control/7"
    config = with_pump_on(f"Sync {off}", user_config())
    section = section_of(config)
    follows = sync(off)
    section["FanCurves"] = [
        *objects(section, "FanCurves"),
        {**follows, "Name": f"Sync {off}"},
    ]
    leader: dict[str, object] = {
        "Identifier": off,
        "NickName": "Off",
        "Enable": False,
        "SelectedFanCurve": {"Name": "Exhaust from CPU"},
    }
    section["Controls"] = [*objects(section, "Controls"), leader]
    made = export_config(plan(), {**config, "FanControl": section}, TODAY)
    assert by_name(made.config, "Controls", "Off") == leader
    assert curves_of(made.config)["Exhaust from CPU"]["Percent"] == 30
