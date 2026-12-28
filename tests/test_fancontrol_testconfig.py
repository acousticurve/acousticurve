import copy
import json
from pathlib import Path

import pytest
from fake_fancontrol import (
    CPU,
    DIMM,
    EXHAUST,
    FRONT,
    GPU,
    graph,
    sensors,
    user_config,
)

from acousticurve.fancontrol.config import objects, section
from acousticurve.fancontrol.guards import limit_for, watched_temperatures
from acousticurve.fancontrol.model import Temperature
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.fancontrol.testconfig import make_test_config

GUARDS = [Temperature(CPU, "Processor", 90.0), Temperature(DIMM, "Memory", 70.0)]


def parts(config: dict[str, object], key: str) -> list[dict[str, object]]:
    return objects(section(config, "FanControl").get(key))


def named(config: dict[str, object], key: str, name: object) -> dict[str, object]:
    (found,) = [
        p for p in parts(config, key) if name in (p.get("Name"), p.get("Identifier"))
    ]
    return found


def curve_of(config: dict[str, object], fan: str) -> dict[str, object]:
    chosen = section(named(config, "Controls", fan), "SelectedFanCurve")
    return named(config, "FanCurves", chosen["Name"])


def test_only_the_chosen_fans_change(tmp_path: Path) -> None:
    before = user_config()
    original = copy.deepcopy(before)
    made = make_test_config(before, [EXHAUST], GUARDS, tmp_path)
    assert before == original
    assert made.config["MainWindow"] == original["MainWindow"]
    assert made.config["__VERSION__"] == "289"
    for key in ("FanCurves", "CustomSensors", "TemperatureSensors", "FanSensors"):
        old = parts(original, key)
        assert parts(made.config, key)[: len(old)] == old
    for old, new in zip(
        parts(original, "Controls"), parts(made.config, "Controls"), strict=True
    ):
        assert (old == new) == (old["Identifier"] != EXHAUST)


def test_a_taken_fan_follows_its_file_at_once(tmp_path: Path) -> None:
    made = make_test_config(user_config(), [EXHAUST], GUARDS, tmp_path)
    fan = named(made.config, "Controls", EXHAUST)
    assert fan["Enable"] is True and fan["ManualControl"] is False
    assert fan["SelectedOffset"] == 0
    assert fan["SelectedCommandStepUp"] == fan["SelectedCommandStepDown"] == 100
    assert fan["Calibration"] == [[1, 0, False], [50, 700, False], [100, 1400, False]]
    # The user's own limits must not lift a slow step or keep the fan from stopping.
    assert (fan["MinimumPercent"], fan["MaximumPercent"]) == (0, 100)
    assert (fan["SelectedStart"], fan["SelectedStop"]) == (0, 0)

    mix = curve_of(made.config, EXHAUST)
    assert mix["SelectedMixFunction"] == 0
    command, *guards = [
        named(made.config, "FanCurves", c["Name"])
        for c in objects(mix["SelectedFanCurves"])
    ]
    assert command["Points"] == ["0,0", "100,100"]
    file = named(
        made.config,
        "CustomSensors",
        section(command, "SelectedTempSource")["Identifier"],
    )
    assert file["Identifier"] == f"File/{file['NickName']}"
    assert file["FileFullName"] == str(made.files[EXHAUST])
    assert made.files[EXHAUST].parent == tmp_path
    assert [g["Points"] for g in guards] == [["80,0", "90,100"], ["60,0", "70,100"]]


def test_each_fan_has_its_own_file_and_they_share_guards(tmp_path: Path) -> None:
    made = make_test_config(user_config(), [EXHAUST, FRONT], GUARDS, tmp_path)
    assert len(set(made.files.values())) == 2
    added = len(parts(made.config, "FanCurves")) - len(
        parts(user_config(), "FanCurves")
    )
    assert added == 2 * 2 + len(GUARDS)


def test_names_never_clash(tmp_path: Path) -> None:
    once = make_test_config(user_config(), [EXHAUST], GUARDS, tmp_path)
    twice = make_test_config(once.config, [EXHAUST, FRONT], GUARDS, tmp_path)
    for key, field in (("FanCurves", "Name"), ("CustomSensors", "Identifier")):
        names = [p[field] for p in parts(twice.config, key)]
        assert len(names) == len(set(names))


def test_the_config_can_be_written_as_json(tmp_path: Path) -> None:
    made = make_test_config(user_config(), [EXHAUST], GUARDS, tmp_path)
    assert json.loads(json.dumps(made.config)) == made.config


def test_guards_are_the_sensors_under_the_curves_and_the_processor() -> None:
    watched = watched_temperatures(user_config(), sensors())
    assert [(t.identifier, t.limit_c) for t in watched] == [(CPU, 90.0), (DIMM, 70.0)]
    assert [t.name for t in watched] == ["Some CPU Core (Tctl/Tdie)", "Left memory"]


def test_nested_custom_sensors_are_followed_to_the_hardware() -> None:
    config = user_config()
    inner = section(config, "FanControl")
    inner["CustomSensors"] = [
        {
            "Identifier": "Mix/Both",
            "SelectedSensors": [{"Identifier": "Time/Card"}, {"Identifier": DIMM}],
        },
        {"Identifier": "Time/Card", "SelectedTempSource": {"Identifier": GPU}},
        {"Identifier": "Mix/Loop", "SelectedSensors": [{"Identifier": "Mix/Loop"}]},
    ]
    inner["FanCurves"] = [
        graph("A", "Mix/Both", "0,0"),
        graph("B", "Mix/Loop", "0,0"),
    ]
    config["FanControl"] = inner
    found = {t.identifier for t in watched_temperatures(config, sensors())}
    assert found == {CPU, GPU, DIMM}


EMPTY_CONFIG: dict[str, object] = {"FanControl": {"FanCurves": []}}


def cpu(number: int, name: str, value: float | None = 40.0) -> Sensor:
    return Sensor(f"/intelcpu/0/temperature/{number}", "Temperature", name, "", value)


def test_the_processor_is_watched_without_a_curve() -> None:
    """By name, because FanControl's numbers change between versions."""
    cores = [
        cpu(0, "CPU Core #1", 41.0),
        cpu(1, "CPU Core #2", 44.0),
        cpu(2, "CPU Core #1 Distance to TjMax", 59.0),
        cpu(3, "CPU Temperature Limit", 95.0),
        cpu(4, "CPU Core #3", None),
    ]
    package = cpu(5, "CPU Package")
    (whole,) = watched_temperatures(EMPTY_CONFIG, [*cores, package])
    assert whole.identifier == package.identifier
    (hottest,) = watched_temperatures(EMPTY_CONFIG, cores)
    assert hottest.identifier == cores[1].identifier


def test_fixed_values_are_not_temperatures() -> None:
    names = (
        "CPU Temperature Limit",
        "Warning Temperature",
        "Critical Temperature",
        "Thermal Sensor High Limit",
        "Thermal Sensor Critical Low Limit",
        "Temperature Sensor Resolution",
    )
    fixed = [
        Sensor(f"/x/0/temperature/{i}", "Temperature", name, "X", 50.0)
        for i, name in enumerate(names)
    ]
    curves = [graph(s.name, s.identifier, "0,0") for s in fixed]
    config: dict[str, object] = {"FanControl": {"FanCurves": curves}}
    assert watched_temperatures(config, fixed) == []


@pytest.mark.parametrize(
    ("name", "value", "limit"),
    [
        ("CPU Temperature Limit", 95.0, 90.0),
        ("CPU Temperature Limit", 85.0, 80.0),
        ("CPU Temperature Limit", 105.0, 90.0),
        ("CPU Temperature Limit", None, 90.0),
        ("CPU Temperature Limit", 0.0, 90.0),
        ("Warning Temperature", 82.0, 77.0),
        ("Thermal Sensor High Limit", 55.0, 90.0),
    ],
)
def test_a_device_may_have_a_lower_limit(
    name: str, value: float | None, limit: float
) -> None:
    other = Sensor("/nvme/0/temperature/1", "Temperature", "Warning Temperature", "", 1)
    known = [cpu(0, "CPU Package"), cpu(7, name, value), other]
    (watched,) = watched_temperatures(EMPTY_CONFIG, known)
    assert watched.limit_c == limit


@pytest.mark.parametrize(
    ("identifier", "limit"),
    [
        ("/intelcpu/0/temperature/1", 90.0),
        ("/gpu-amd/0/temperature/0", 85.0),
        ("NVApiWrapper/0/temperature/0", 85.0),
        ("/memory/dimm/1/temperature/0", 70.0),
        ("/nvme/0/temperature/0", 80.0),
        ("Some Plugin/virtual/1", 80.0),
    ],
)
def test_limits(identifier: str, limit: float) -> None:
    assert limit_for(identifier) == limit
