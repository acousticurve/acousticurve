"""Which curves of a config nothing uses any more."""

from collections.abc import Callable, Mapping

import pytest
from fake_fancontrol import CPU, EXHAUST, FRONT, control, graph
from test_fancontrol_following import made_from, mix, sync, trigger

from acousticurve.curves.unused import unused_sensors, used_curves

type Entry = dict[str, object]


class Config:
    def __init__(self) -> None:
        self.front = control(FRONT, "Front", SelectedFanCurve={"Name": "Own"})
        self.exhaust = control(EXHAUST, "Exhaust", SelectedFanCurve={"Name": "Both"})
        self.curves: list[Entry] = [
            graph("Own", CPU, "40,20", "90,100"),
            mix("Both", 0, "First", "Second"),
            graph("First", "Time/Slow", "40,20", "90,100"),
            trigger("Second", CPU),
            graph("Old", "Time/Older", "40,20", "90,100"),
            mix("Old mix", 1, "Old", "First"),
        ]
        self.section: Entry = {
            "FanCurves": self.curves,
            "Controls": [self.front, self.exhaust],
            "CustomSensors": [
                made_from("Time", "Slow", CPU),
                made_from("Time", "Older", CPU),
                made_from("Mix", "Oldest", "Time/Older", CPU),
            ],
            "FanSensors": [{"Identifier": "/fan/0", "NickName": "Old"}],
            "TemperatureSensors": [{"Identifier": CPU, "NickName": "Old mix"}],
        }
        self.window: Entry = {"TrayIcons": [], "SelectedTheme": "", "Fahrenheit": False}

    def all(self) -> Mapping[str, object]:
        return {
            "__VERSION__": "291",
            "FanControl": self.section,
            "Sensors": {"DisabledPlugins": []},
            "MainWindow": self.window,
        }


USED = {"own", "both", "first", "second"}


def test_what_a_fan_reaches_is_used() -> None:
    assert used_curves(Config().all()) == USED


def test_a_fan_that_is_off_or_hidden_or_set_by_hand_counts_too() -> None:
    config = Config()
    config.front |= {"Enable": False, "IsHidden": True}
    config.exhaust["ManualControl"] = True
    assert used_curves(config.all()) == USED


def test_a_fan_without_a_curve_uses_none() -> None:
    nothings: list[Entry | None] = [None, {}, {"Name": None}]
    for nothing in nothings:
        config = Config()
        config.exhaust["SelectedFanCurve"] = nothing
        assert used_curves(config.all()) == {"own"}


def test_what_the_new_config_needs_counts_too() -> None:
    assert used_curves(Config().all(), ["Old mix"]) == USED | {"old mix", "old"}


def test_an_unknown_field_that_has_a_name_in_it_keeps_all_curves() -> None:
    fields: list[object] = ["Curve/Old", [{"Target": "Curve/Old"}]]
    for field in fields:
        config = Config()
        config.section["Groups"] = field
        assert used_curves(config.all()) is None


def test_through_a_curve_that_follows_a_fan() -> None:
    config = Config()
    config.curves.append(sync(FRONT))
    config.exhaust["SelectedFanCurve"] = {"Name": f"Sync {FRONT}"}
    assert used_curves(config.all()) == {"own", f"sync {FRONT}"}


def test_a_mix_that_contains_itself_has_an_end() -> None:
    config = Config()
    config.curves.append(mix("Loop", 0, "Loop", "Old"))
    config.front["SelectedFanCurve"] = {"Name": "Loop"}
    assert used_curves(config.all()) == (USED - {"own"}) | {"loop", "old"}


def test_two_curves_with_one_name_both_count() -> None:
    config = Config()
    config.curves.append(mix("FIRST", 0, "Old"))
    assert used_curves(config.all()) == USED | {"old"}


MENTIONS: dict[str, Callable[[Config], object]] = {
    "a tray icon": lambda c: c.window.update(TrayIcons=[{"Name": "Old"}]),
    "a tray icon with more before it": lambda c: c.window.update(
        TrayIcons=["Curve/Old"]
    ),
    "another field of a fan": lambda c: c.front.update(Fallback={"Name": "old"}),
    "another field of a curve": lambda c: c.curves[0].update(Leader=["Old"]),
    "another list": lambda c: c.section.update(Profiles=[{"Curves": ["Old"]}]),
}


@pytest.mark.parametrize("who", MENTIONS)
def test_whatever_names_a_curve_keeps_it(who: str) -> None:
    config = Config()
    MENTIONS[who](config)
    assert used_curves(config.all()) == USED | {"old"}


UNCLEAR: dict[str, Callable[[Config], object]] = {
    "a curve of an unknown kind": lambda c: c.curves.append(
        {"Name": "New kind", "CommandMode": 0, "Level": 3}
    ),
    "a curve without a name": lambda c: c.curves.append({"Percent": 20}),
    "a curve with something unknown": lambda c: c.curves[4].update(Parent="7f3a"),
    "a part of a mix": lambda c: c.curves[1].update(SelectedFanCurves=[{"Id": 4}]),
    "the parts of a mix": lambda c: c.curves[1].update(SelectedFanCurves="4;5"),
    "the curve of a fan": lambda c: c.front.update(SelectedFanCurve={"Id": 4}),
    "the number of a curve": lambda c: c.front.update(SelectedFanCurve=4),
    "another curve of a fan": lambda c: c.front.update(SecondFanCurve={"Id": 4}),
    "curves elsewhere": lambda c: c.window.update(PinnedCurves=[2, 5]),
    "a fan that is no object": lambda c: c.section.update(Controls=["Front"]),
}


@pytest.mark.parametrize("what", UNCLEAR)
def test_nothing_is_guessed(what: str) -> None:
    config = Config()
    UNCLEAR[what](config)
    assert used_curves(config.all()) is None
    assert unused_sensors(config.all(), ["Time/Older"]) == frozenset()


@pytest.mark.parametrize("setting", [True, None, "", [], {}])
def test_a_setting_about_curves_that_names_none_is_no_reference(
    setting: object,
) -> None:
    config = Config()
    config.window["HideCurves"] = setting
    assert used_curves(config.all()) == USED


def without_old(config: Config) -> None:
    config.curves[:] = [c for c in config.curves if "Old" not in str(c["Name"])]


def test_only_sensors_of_the_app_go_and_only_unused_ones() -> None:
    config = Config()
    of_app = ["Time/Older", "Time/Slow", "Mix/Oldest", "Time/Gone"]
    assert unused_sensors(config.all(), of_app) == {"Mix/Oldest"}
    without_old(config)
    assert unused_sensors(config.all(), of_app) == {"Mix/Oldest", "Time/Older"}
    assert unused_sensors(config.all(), ["Time/Older"]) == frozenset(), "a mix has it"
    assert unused_sensors(config.all(), of_app, ["Mix/Oldest"]) == frozenset()
    config.window["TrayIcons"] = [{"Sensor": "Temp:Time/Older"}]
    assert unused_sensors(config.all(), of_app) == {"Mix/Oldest"}
