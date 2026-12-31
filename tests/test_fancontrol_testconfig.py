import copy
import json
import math
from collections.abc import Sequence
from dataclasses import replace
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

from acousticurve.fancontrol.board import is_board
from acousticurve.fancontrol.config import objects, section
from acousticurve.fancontrol.guards import (
    highest_limit,
    limit_for,
    list_temperatures,
    with_limits,
)
from acousticurve.fancontrol.model import FanControlError, Temperature
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.fancontrol.testconfig import make_test_config
from acousticurve.fancontrol.warmth import part_of

EMPTY_CONFIG: dict[str, object] = {"FanControl": {"FanCurves": []}}
DRIVE = "/nvme/0/temperature/0"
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


def guarded(
    config: dict[str, object], known: Sequence[Sensor]
) -> dict[str, Temperature]:
    return {t.identifier: t for t in list_temperatures(config, known) if t.guarded}


def test_guards_are_the_processor_the_graphics_card_and_what_curves_use() -> None:
    found = guarded(user_config(), sensors()).values()
    assert [(t.identifier, t.limit_c) for t in found] == [
        (CPU, 90.0),
        (GPU, 85.0),
        (DIMM, 70.0),
    ]
    assert [t.name for t in found] == [
        "Some CPU Core (Tctl/Tdie)",
        "Some Card GPU Core",
        "Left memory",
    ]


def test_every_real_temperature_is_listed_and_a_drive_guarded() -> None:
    drive = Sensor("/nvme/0/temperature/0", "Temperature", "Composite", "Disk", 45.0)
    asleep = Sensor("/hdd/0/temperature/0", "Temperature", "Temperature", "Disk", None)
    unreal = [
        Sensor("/nvme/0/temperature/9", "Temperature", "Warning Temperature", "", 82.0),
        Sensor("/lpc/chip/0/temperature/5", "Temperature", "Nothing", "", 127.0),
        Sensor("/lpc/chip/0/temperature/6", "Temperature", "Nothing", "", -55.0),
    ]
    listed = list_temperatures(user_config(), [*sensors(), drive, asleep, *unreal])
    # Slow CPU is the user's own sensor on top of the processor's.
    assert [t.identifier for t in listed if not t.guarded] == [asleep.identifier]
    assert [t.identifier for t in listed if t.guarded] == [
        CPU,
        GPU,
        DIMM,
        drive.identifier,
    ]


def card(identifier: str, name: str, value: float | None = 50.0) -> Sensor:
    return Sensor(identifier, "Temperature", name, "Some Card", value)


@pytest.mark.parametrize(
    "whole",
    [
        card("/gpu-amd/0/temperature/0", "GPU Core"),
        card("/gpu-nvidia/0/temperature/0", "GPU Core", None),
        card("NVApiWrapper/0/temperature/0", "GPU"),
        card("Some Plugin/virtual/1", "GPU Temperature"),
    ],
)
def test_a_graphics_card_is_guarded_without_a_curve(whole: Sensor) -> None:
    hot_spot = card(f"{whole.identifier}1", "GPU Hot Spot", 70.0)
    (found,) = guarded(EMPTY_CONFIG, [hot_spot, whole]).values()
    assert (found.identifier, found.limit_c) == (whole.identifier, 85.0)
    (found,) = guarded(EMPTY_CONFIG, [hot_spot]).values()
    assert (found.identifier, found.limit_c) == (hot_spot.identifier, 100.0)


def test_each_graphics_card_is_guarded() -> None:
    cards = [
        card(f"/gpu-{kind}/temperature/0", "GPU Core") for kind in ("amd/0", "nvidia/0")
    ]
    assert list(guarded(EMPTY_CONFIG, cards)) == [c.identifier for c in cards]


def test_the_users_limits_only_make_guards_stricter() -> None:
    listed = [
        *GUARDS,
        Temperature("drive", "Drive", 80.0, guarded=False),
        Temperature("board", "Board", 80.0, guarded=False),
    ]
    limits = {CPU: 75.0, DIMM: 95.0, "drive": 60.0, "board": 80.0}
    guards = with_limits(listed, limits)
    assert [(g.identifier, g.limit_c) for g in guards] == [
        (CPU, 78.0),
        (DIMM, 70.0),
        ("drive", 63.0),
    ]
    assert with_limits(listed, {}) == GUARDS
    # The cooling test heats the memory, so there its usual limit is a guard as well.
    module = Temperature(DIMM, "Memory", 70.0, guarded=False)
    (guard,) = with_limits([module], {DIMM: 70.0})
    assert guard.guarded
    assert with_limits(GUARDS, {CPU: math.nan}) == GUARDS


def test_a_limit_for_an_unknown_temperature_is_refused() -> None:
    with pytest.raises(FanControlError, match="no longer shows"):
        with_limits(GUARDS, {"gone": 60.0})


def test_nested_custom_sensors_are_followed_to_the_hardware() -> None:
    config = user_config()
    inner = section(config, "FanControl")
    inner["CustomSensors"] = [
        {
            "Identifier": "Mix/Both",
            "SelectedSensors": [{"Identifier": "Time/Card"}, {"Identifier": DIMM}],
        },
        {"Identifier": "Time/Card", "SelectedTempSource": {"Identifier": DRIVE}},
        {"Identifier": "Mix/Loop", "SelectedSensors": [{"Identifier": "Mix/Loop"}]},
    ]
    inner["FanCurves"] = [
        graph("A", "Mix/Both", "0,0"),
        graph("B", "Mix/Loop", "0,0"),
    ]
    config["FanControl"] = inner
    drive = Sensor(DRIVE, "Temperature", "Composite", "Disk", 45.0)
    assert set(guarded(config, [*sensors(), drive])) == {CPU, GPU, DIMM, DRIVE}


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
    assert list(guarded(EMPTY_CONFIG, [*cores, package])) == [package.identifier]
    assert list(guarded(EMPTY_CONFIG, cores)) == [cores[1].identifier]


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
    assert list_temperatures(config, fixed) == []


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
    (watched,) = list_temperatures(EMPTY_CONFIG, known)
    assert watched.limit_c == limit


@pytest.mark.parametrize(
    ("identifier", "limit"),
    [
        ("/intelcpu/0/temperature/1", 90.0),
        ("/gpu-amd/0/temperature/0", 85.0),
        ("NVApiWrapper/0/temperature/0", 85.0),
        ("/memory/dimm/1/temperature/0", 70.0),
        ("/nvme/0/temperature/0", 80.0),
        ("/hdd/0/temperature/0", 55.0),
        ("Some Plugin/virtual/1", 80.0),
    ],
)
def test_limits(identifier: str, limit: float) -> None:
    assert limit_for(identifier) == limit


@pytest.mark.parametrize(
    ("identifier", "device", "part", "limit"),
    [
        ("/nvme/0", "", "SSD", 80),
        ("/ssd/0", "KINGSTON SA400S37240G", "SSD", 80),
        ("/ata/0", "Samsung SSD 870 EVO 1TB", "SSD", 80),
        ("/hdd/1", "CT1000MX500SSD1", "SSD", 80),
        ("/ata/0", "ST2000DM008-2FR102", "Drive", 55),
        ("/ata/0", "ST2000DX002 SSHD", "Drive", 55),
        ("/usb/0", "SSD/HDD Dock", "Drive", 55),
        ("/hdd/0", "KINGSTON SA400S37240G", "Drive", 55),
        ("/raid/0", "", "Drive", 55),
    ],
)
def test_a_drive_counts_as_a_hard_disk_unless_it_surely_is_an_ssd(
    identifier: str, device: str, part: str, limit: float
) -> None:
    shown = f"{identifier}/temperature/0"
    sensors = [Sensor(shown, "Temperature", "Temperature", device, 35.0)]
    (found,) = list_temperatures({}, sensors)
    assert (part_of(found).name, found.limit_c) == (part, limit)
    assert found.maximum_c == (None if part == "SSD" else 60)
    # A name that people gave it decides nothing.
    renamed = replace(found, name="My SSD, or HDD")
    assert part_of(renamed).name == part


def test_a_hard_disk_that_says_it_can_stand_less_has_a_lower_limit() -> None:
    sensors = [
        Sensor("/ata/0/temperature/0", "Temperature", "Temperature", "Disk", 35.0),
        Sensor("/ata/0/temperature/10", "Temperature", "Warning Temperature", "", 55.0),
    ]
    found = list_temperatures({}, sensors)[0]
    assert (found.limit_c, found.maximum_c) == (50, 55)
    assert highest_limit(found) == 50


def on_board(number: int, name: str, value: float | None = 40.0) -> Sensor:
    return Sensor(f"/lpc/x/temperature/{number}", "Temperature", name, "A Board", value)


def maximums_of(*sensors: Sensor) -> dict[str, float | None]:
    listed = list_temperatures(EMPTY_CONFIG, sensors)
    assert not any(t.guarded for t in listed if is_board(t.identifier))
    return {t.own_name: t.maximum_c for t in listed if t.own_name}


def test_only_parts_of_the_board_with_a_data_sheet_have_a_maximum() -> None:
    board = [
        on_board(0, "System #1"),
        on_board(1, "PCH"),
        on_board(2, "CPU"),
        on_board(4, "VRM MOS"),
        on_board(5, "Temperature #3"),
    ]
    assert maximums_of(*board) == {
        "System #1": None,
        "PCH": None,
        "CPU": None,
        "VRM MOS": 105,
        "Temperature #3": None,
    }
    intel = Sensor("/intelcpu/0/temperature/0", "Temperature", "CPU Package", "", 40)
    assert maximums_of(*board, intel)["PCH"] == 105


@pytest.mark.parametrize("value", [None, 106.0, 115.0])
def test_a_board_sensor_that_cannot_be_right_has_no_limit(value: float | None) -> None:
    assert maximums_of(on_board(4, "VRM MOS", value)).get("VRM MOS") is None


def test_a_limit_on_the_board_is_always_a_guard() -> None:
    (vrm,) = list_temperatures(EMPTY_CONFIG, [on_board(4, "VRM MOS")])
    assert highest_limit(vrm) == 97
    (guard,) = with_limits([vrm], {vrm.identifier: 90.0})
    assert guard.guarded and guard.limit_c == 93
    assert with_limits([vrm], {}) == []
    (free,) = list_temperatures(EMPTY_CONFIG, [on_board(0, "System #1")])
    (guard,) = with_limits([free], {free.identifier: 85.0})
    assert guard.limit_c == 88
