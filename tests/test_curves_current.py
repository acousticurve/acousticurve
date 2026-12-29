import pytest
from test_curves_samples import CPU, FRONT, GPU

from acousticurve.curves.current import current_curve

type Entry = dict[str, object]


def graph(name: str, source: str, *points: str) -> Entry:
    return {
        "Name": name,
        "SelectedTempSource": {"Identifier": source},
        "Points": [*points],
    }


LINEAR: Entry = {
    "Name": "Linear",
    "CommandMode": 0,
    "SelectedTempSource": {"Identifier": CPU},
    "MinimumTemperature": 40,
    "MaximumTemperature": 80,
    "MinimumCommand": 30,
    "MaximumCommand": 90,
}
AVERAGED: Entry = {
    "Identifier": "Time/Slow",
    "SelectedTime": 20,
    "SelectedTempSource": {"Identifier": GPU},
}
WARMER: Entry = {
    "Identifier": "Offset/Warmer",
    "Offset": 10,
    "SelectedTempSource": {"Identifier": GPU},
}
CURVES: list[Entry] = [
    graph("CPU", CPU, "40,30", "60,50.5", "80,100"),
    graph("GPU", "Time/Slow", "50,20", "70,80"),
    graph("Shifted", "Offset/Warmer", "50,20", "70,80"),
    graph("Broken", CPU, "forty"),
    graph("Of a fan", "/chip/fan/1", "0,20", "100,80"),
    LINEAR,
    {**LINEAR, "Name": "RPM", "CommandMode": 1},
    {"Name": "Flat", "Percent": 45},
    {"Name": "Trigger", "SelectedTempSource": {"Identifier": CPU}, "LoadFanSpeed": 80},
    {"Name": "Sync", "SelectedControl": {"Identifier": "/chip/control/1"}},
    {
        "Name": "Highest",
        "SelectedMixFunction": 0,
        "SelectedFanCurves": [{"Name": "CPU"}, {"Name": "GPU"}, {"Name": "Flat"}],
    },
    {
        "Name": "Average",
        "SelectedMixFunction": 2,
        "SelectedFanCurves": [{"Name": "CPU"}, {"Name": "GPU"}],
    },
    {
        "Name": "With a Sync",
        "SelectedMixFunction": 0,
        "SelectedFanCurves": [{"Name": "CPU"}, {"Name": "Sync"}],
    },
    {"Name": "Loop", "SelectedMixFunction": 0, "SelectedFanCurves": [{"Name": "Loop"}]},
]


def config(curve: str, **settings: object) -> Entry:
    control = {
        "Identifier": FRONT,
        "Enable": True,
        "SelectedFanCurve": {"Name": curve},
        **settings,
    }
    return {
        "FanControl": {
            "Controls": [control],
            "FanCurves": CURVES,
            "CustomSensors": [AVERAGED, WARMER],
        }
    }


@pytest.mark.parametrize(
    ("curve", "expected"),
    [
        ("CPU", {20: 30, 40: 30, 50: 40.25, 60: 50.5, 80: 100, 100: 100}),
        ("GPU", {20: 20, 60: 50, 90: 80}),
        ("Linear", {20: 30, 60: 60, 80: 90, 100: 90}),
        ("Flat", {20: 45, 100: 45}),
        ("Highest", {20: 45, 60: 50.5, 65: 65, 80: 100}),
    ],
)
def test_the_speed_at_each_temperature(
    curve: str, expected: dict[float, float]
) -> None:
    found = current_curve(config(curve), FRONT)
    assert found is not None
    percents = dict(found)
    assert {x: percents[x] for x in expected} == pytest.approx(expected)
    assert [x for x, _ in found] == sorted(percents)


def test_the_fans_own_settings_count() -> None:
    settings = {"SelectedOffset": 5, "MinimumPercent": 40, "MaximumPercent": 90}
    percents = dict(current_curve(config("CPU", **settings), FRONT) or ())
    assert (percents[20], percents[60], percents[100]) == (40, 55.5, 90)


def test_a_fixed_speed_is_a_flat_line() -> None:
    by_hand = config("CPU", ManualControl=True, ManualControlValue=55)
    assert current_curve(by_hand, FRONT) == ((20, 55), (100, 55))


@pytest.mark.parametrize(
    "curve",
    [
        "Trigger",
        "Sync",
        "Average",
        "With a Sync",
        "Loop",
        "RPM",
        "Broken",
        "Shifted",
        "Of a fan",
        "Missing",
    ],
)
def test_what_cannot_be_told_is_not_drawn(curve: str) -> None:
    assert current_curve(config(curve), FRONT) is None


def test_a_fan_that_fancontrol_does_not_control_has_no_curve() -> None:
    assert current_curve(config("CPU", Enable=False), FRONT) is None
    assert current_curve(config("CPU"), "/another") is None
    assert current_curve({}, FRONT) is None
