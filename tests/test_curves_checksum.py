"""Whether a config still asks for the same speeds, however FanControl writes it."""

import copy
import json
from collections.abc import Callable

import pytest
from fake_fancontrol import CPU, DIMM, EXHAUST, FRONT, control, graph

from acousticurve.curves.checksum import checksum

type Entry = dict[str, object]


class Config:
    """The new config, with the parts that the tests change."""

    def __init__(self) -> None:
        self.cpu = graph("CPU", "Time/Slow CPU", "40,20", "90.5,55.255111")
        self.memory = graph("Memory", "Mix/Both", "50,30", "60,100")
        self.unused = graph("Old", DIMM, "50,30", "60,100")
        self.both: Entry = {
            "Name": "Exhaust",
            "IsHidden": False,
            "CommandMode": 0,
            "SelectedFanCurves": [{"Name": "CPU"}, {"Name": "Memory"}],
            "SelectedMixFunction": 0,
        }
        self.slow: Entry = {
            "SelectedTempSource": {"Identifier": CPU},
            "NickName": "Slow CPU",
            "Identifier": "Time/Slow CPU",
            "IsHidden": False,
            "SelectedTime": 20,
        }
        self.warmest: Entry = {
            "NickName": "Both",
            "Identifier": "Mix/Both",
            "IsHidden": False,
            "AllowMissingSensor": True,
            "SelectedMixFunction": 1,
            "SelectedSensors": [{"Identifier": DIMM}, {"Identifier": "Time/Slow CPU"}],
        }
        new: Entry = {"SelectedOffset": 0, "MinimumPercent": 0, "MaximumPercent": 100}
        self.exhaust = control(
            EXHAUST, "Exhaust", SelectedFanCurve={"Name": "Exhaust"}, **new
        )
        self.front = control(FRONT, "Front", SelectedFanCurve={"Name": "CPU"}, **new)
        self.off = control("/lpc/0/control/7", "Nothing here", Enable=False)
        self.curves = [self.cpu, self.memory, self.unused, self.both]
        self.controls = [self.exhaust, self.front, self.off]
        self.sensors = [self.slow, self.warmest]
        self.version = "285"

    def entries(self) -> list[Entry]:
        return [*self.curves, *self.controls, *self.sensors]

    def checksum(self) -> str:
        section = {
            "Controls": self.controls,
            "FanCurves": self.curves,
            "CustomSensors": self.sensors,
        }
        return checksum(
            copy.deepcopy({"__VERSION__": self.version, "FanControl": section})
        )


def other_order(config: Config) -> None:
    for entries in (config.curves, config.controls, config.sensors):
        entries.reverse()
    for entry in config.entries():
        turned = [*entry.items()][::-1]
        entry.clear()
        entry.update(turned)
    config.both["SelectedFanCurves"] = [{"Name": "Memory"}, {"Name": "CPU"}]


def other_numbers(config: Config) -> None:
    for entry in config.entries():
        for key, value in entry.items():
            if isinstance(value, int) and not isinstance(value, bool):
                entry[key] = float(value)
    config.cpu["Points"] = ["40.0,20.0", "90.5,55.255111111111106"]


def other_keys(config: Config) -> None:
    """Version 285 has no such maximum, and a later one may have new settings."""
    for fan in config.controls:
        del fan["MaximumPercent"]
        fan |= {"SomethingNew": None, "Another": False, "Third": 0, "Fourth": []}


def another_version(config: Config) -> None:
    config.version = "300"


def renamed(config: Config) -> None:
    config.cpu["Name"] = "My CPU"
    config.both["SelectedFanCurves"] = [{"Name": "My CPU"}, {"Name": "Memory"}]
    config.front |= {"SelectedFanCurve": {"Name": "My CPU"}, "NickName": "Intake"}
    config.slow |= {"NickName": "Calm", "Identifier": "Time/Calm"}
    config.cpu["SelectedTempSource"] = {"Identifier": "Time/Calm"}
    config.warmest["SelectedSensors"] = [
        {"Identifier": DIMM},
        {"Identifier": "Time/Calm"},
    ]


def hidden(config: Config) -> None:
    for entry in config.entries():
        entry["IsHidden"] = True


def not_in_use(config: Config) -> None:
    """Nor is a speed by hand, while a fan follows its curve."""
    config.unused["Points"] = ["50,60"]
    config.curves.append(graph("New", CPU, "50,30"))
    config.front["ManualControlValue"] = 70
    config.off["SelectedFanCurve"] = {"Name": "Memory"}
    config.controls.append(control("/new/control/0", "New", Enable=False))
    config.controls.append(control("/new/control/1", "New", SelectedFanCurve=None))


def calibrated_again(config: Config) -> None:
    config.front["Calibration"] = [[1, 0, False], [50, 720, True], [100, 1410, False]]


@pytest.mark.parametrize(
    "change",
    [
        other_order,
        other_numbers,
        other_keys,
        another_version,
        renamed,
        hidden,
        not_in_use,
        calibrated_again,
    ],
)
def test_the_same_speeds_have_the_same_checksum(
    change: Callable[[Config], None],
) -> None:
    config = Config()
    before = config.checksum()
    change(config)
    assert config.checksum() == before


def put(entry: Entry, **changes: object) -> None:
    entry |= changes


OTHERS: list[Callable[[Config], object]] = [
    lambda c: put(c.cpu, Points=["40,20", "90.5,20"]),
    lambda c: put(c.memory, Points=["50,30", "60,90"]),
    lambda c: put(c.memory, SelectedTempSource={"Identifier": DIMM}),
    lambda c: put(c.memory, HysteresisConfig={"ResponseTimeUp": 20}),
    lambda c: put(c.slow, SelectedTime=60),
    lambda c: put(c.warmest, SelectedSensors=[{"Identifier": DIMM}]),
    lambda c: put(c.both, SelectedMixFunction=1),
    lambda c: put(c.both, SelectedFanCurves=[{"Name": "CPU"}]),
    lambda c: put(c.front, SelectedFanCurve={"Name": "Memory"}),
    lambda c: put(c.front, SelectedFanCurve=None),
    lambda c: put(c.front, ManualControl=True),
    lambda c: put(c.front, Enable=False),
    lambda c: put(c.front, SelectedOffset=-10),
    lambda c: put(c.front, MaximumPercent=60),
    lambda c: put(c.front, SelectedCommandStepUp=1),
    lambda c: put(c.front, Calibration=[[1, 0, False], [50, 700, False]]),
    lambda c: put(c.off, Enable=True),
    lambda c: c.controls.remove(c.exhaust),
    lambda c: c.curves.remove(c.cpu),
]


@pytest.mark.parametrize("change", OTHERS)
def test_other_speeds_have_another_one(change: Callable[[Config], object]) -> None:
    config = Config()
    before = config.checksum()
    change(config)
    assert config.checksum() != before


def test_which_fan_has_which_curve_counts() -> None:
    config = Config()
    before = config.checksum()
    config.exhaust["Identifier"], config.front["Identifier"] = FRONT, EXHAUST
    assert config.checksum() != before


def test_strange_configs_have_one_as_well() -> None:
    config = Config()
    config.both["SelectedFanCurves"] = [{"Name": "Exhaust"}, {"Name": "CPU"}]
    config.slow["SelectedTempSource"] = {"Identifier": "Time/Slow CPU"}
    config.cpu["Points"] = [1, "a,b", None, [float("nan")]]
    config.front["Calibration"] = "none"
    assert config.checksum() == config.checksum() != Config().checksum()
    for text in ("{}", '{"FanControl": 1}', '{"FanControl": {"Controls": [1, {}]}}'):
        config_read: dict[str, object] = json.loads(text)
        assert checksum(config_read)
