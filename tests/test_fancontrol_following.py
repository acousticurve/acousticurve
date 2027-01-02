import json
from collections.abc import Sequence
from pathlib import Path

import pytest
from fake_fancontrol import (
    CPU,
    EMPTY,
    EXHAUST,
    FRONT,
    PUMP,
    Clock,
    FakeFanControl,
    FakeStartup,
    control,
    graph,
    sensors,
    user_config,
)

from acousticurve.fancontrol import restore, stall
from acousticurve.fancontrol.config import objects, section
from acousticurve.fancontrol.following import Followed
from acousticurve.fancontrol.link import FanControlLink
from acousticurve.fancontrol.model import FanControlError
from acousticurve.fancontrol.rpc import Sensor

type Entry = dict[str, object]


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    monkeypatch.setattr(stall, "monotonic", clock)
    return clock


def sync(fan: str, offset: float = 0, *, proportional: bool = False) -> Entry:
    """As FanControl saves it."""
    return {
        "Name": f"Sync {fan}",
        "IsHidden": False,
        "CommandMode": 0,
        "SelectedControl": {"Identifier": fan},
        "SelectedOffset": offset,
        "Proportional": proportional,
    }


def mix(name: str, function: int, *curves: str) -> Entry:
    return {
        "Name": name,
        "IsHidden": False,
        "CommandMode": 0,
        "SelectedFanCurves": [{"Name": curve} for curve in curves],
        "SelectedMixFunction": function,
    }


def trigger(name: str, source: str) -> Entry:
    return {
        "Name": name,
        "IsHidden": False,
        "CommandMode": 0,
        "SelectedTempSource": {"Identifier": source},
        "LoadFanSpeed": 80,
        "LoadTemperature": 70,
        "IdleFanSpeed": 30,
        "IdleTemperature": 50,
        "ResponseTimeConfig": {"ResponseTimeUp": 1, "ResponseTimeDown": 1},
    }


def made_from(kind: str, name: str, *sources: str) -> Entry:
    """A custom sensor."""
    entry: Entry = {"NickName": name, "Identifier": f"{kind}/{name}", "IsHidden": False}
    if kind == "Mix":
        chosen = [{"Identifier": source} for source in sources]
        more: Entry = {"SelectedMixFunction": 1, "AllowMissingSensor": False}
        return {**entry, **more, "SelectedSensors": chosen}
    more = {"SelectedTime": 20} if kind == "Time" else {"Offset": 5}
    return {**entry, **more, "SelectedTempSource": {"Identifier": sources[0]}}


def on(curve: str, fan: str, name: str, **changes: object) -> Entry:
    """Neither an offset nor a minimum hides what the curve gives."""
    changes = {
        "SelectedOffset": 0,
        "MinimumPercent": 0,
        "MaximumPercent": 100,
    } | changes
    return control(fan, name, SelectedFanCurve={"Name": curve}, **changes)


def config_with(
    controls: Sequence[Entry], curves: Sequence[Entry], customs: Sequence[Entry] = ()
) -> Entry:
    config = user_config()
    inner = section(config, "FanControl")
    inner["Controls"] = [*controls]
    inner["FanCurves"] = [*objects(inner["FanCurves"]), *curves]
    inner["CustomSensors"] = [*objects(inner["CustomSensors"]), *customs]
    config["FanControl"] = inner
    return config


class Watchdog:
    def stop(self) -> None:
        pass


class PC:
    def __init__(self, folder: Path, config: Entry) -> None:
        self.fake = FakeFanControl.with_config(folder / "theirs", config)
        self.work = folder / "work"
        self.link = FanControlLink(
            self.fake, self.work, FakeStartup(), lambda state_file: Watchdog()
        )

    def speed(self, fan: str) -> float:
        percent = self.link.read().percent[fan]
        assert percent is not None
        return percent


FRONT_RPM = FRONT.replace("control", "fan")
EXHAUST_RPM = EXHAUST.replace("control", "fan")

FOLLOWERS: dict[str, tuple[Sequence[Entry], Sequence[Entry], Sequence[Entry]]] = {
    "sync": ([on(f"Sync {FRONT}", EXHAUST, "Exhaust")], [sync(FRONT)], []),
    "in a mix": (
        [on("Both", EXHAUST, "Exhaust")],
        [sync(FRONT), mix("Both", 0, "Quiet", f"Sync {FRONT}")],
        [],
    ),
    "in a mix of a mix": (
        [on("Outer", EXHAUST, "Exhaust")],
        [sync(FRONT), mix("Inner", 2, f"Sync {FRONT}"), mix("Outer", 3, "Inner")],
        [],
    ),
    "less the other fan": (
        [on("Less", EXHAUST, "Exhaust")],
        [sync(FRONT, -90), mix("Less", 4, "Quiet", f"Sync {FRONT}")],
        [],
    ),
    "through another fan": (
        [on(f"Sync {EMPTY}", EXHAUST, "Exhaust"), on(f"Sync {FRONT}", EMPTY, "Top")],
        [sync(FRONT), sync(EMPTY)],
        [],
    ),
    "a graph on its percent": (
        [on("Odd", EXHAUST, "Exhaust")],
        [graph("Odd", FRONT, "0,0", "100,100")],
        [],
    ),
    "a sensor made from its percent": (
        [on("Odd", EXHAUST, "Exhaust")],
        [graph("Odd", "Mix/Odd", "0,0", "100,100")],
        [made_from("Mix", "Odd", CPU, "Offset/Of"), made_from("Offset", "Of", FRONT)],
    ),
}


@pytest.mark.parametrize("how", FOLLOWERS)
@pytest.mark.parametrize("name", ["Exhaust", "AIO pump"])
@pytest.mark.parametrize("hold_others", [True, False])
def test_an_unticked_fan_that_follows_never_runs_slower_than_before(
    tmp_path: Path, how: str, name: str, hold_others: bool
) -> None:
    controls, curves, customs = FOLLOWERS[how]
    first = {**controls[0], "NickName": name}
    front = on("Quiet", FRONT, "Front")
    pc = PC(tmp_path, config_with([first, *controls[1:], front], curves, customs))
    pc.fake.set_value("Time/Slow CPU", 60.0)
    before = pc.speed(EXHAUST)
    fans = {fan.identifier: fan for fan in pc.link.fans()}
    assert FRONT in fans[EXHAUST].follows and before > 0
    pc.link.begin([FRONT], 100, hold_others=hold_others)
    for percent in (100, 0, 30, 0):
        pc.link.set_percent(FRONT, percent)
        pc.fake.set_value("Time/Slow CPU", 30.0)
        assert pc.speed(FRONT) == percent
        assert pc.speed(EXHAUST) >= before - 0.1, percent
    assert pc.speed(EXHAUST) < before + 1, "it is no faster either"
    pc.link.end()
    assert pc.fake.current_config() == pc.fake.config


def test_a_cards_fan_that_follows_is_watched_like_any_other(
    tmp_path: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A card stops its fans by itself, but not while they have a speed to keep."""
    card = "/gpu-nvidia/0/control/1"
    controls = [on(f"Sync {FRONT}", card, "Card"), on("Quiet", FRONT, "Front")]
    pc = PC(tmp_path, config_with(controls, [sync(FRONT)]))
    pc.fake.add(Sensor(card, "Control", "GPU Fan 1", "Some Card", 60.0))
    pc.fake.set_value("Time/Slow CPU", 60.0)
    pc.link.begin([FRONT], 0, hold_others=True)
    monkeypatch.setattr(pc.fake, "_commands", lambda: {card: 20.0, FRONT: 0.0})
    with pytest.raises(FanControlError, match="Card slowed down"):
        for _ in range(10):
            clock.now += 1
            pc.link.read()


def test_the_floor_of_a_follower_allows_for_its_offset(tmp_path: Path) -> None:
    pump = on(f"Sync {FRONT}", PUMP, "AIO pump", SelectedOffset=-10)
    config = config_with([pump, on("Quiet", FRONT, "Front")], [sync(FRONT)])
    pc = PC(tmp_path, config)
    pc.fake.set_value("Time/Slow CPU", 70.0)
    before = pc.speed(PUMP)
    assert before == pytest.approx(55)
    pc.link.begin([FRONT], 0, hold_others=True)
    assert pc.speed(PUMP) == pytest.approx(before, abs=0.1)


def test_a_ticked_fan_that_follows_an_unticked_one(tmp_path: Path) -> None:
    """It takes the test's speed, and the other one notices nothing."""
    front = on(f"Sync {EXHAUST}", FRONT, "Front")
    pump = on(f"Sync {FRONT}", PUMP, "AIO pump")
    controls = [on("Quiet", EXHAUST, "Exhaust"), front, pump]
    pc = PC(tmp_path, config_with(controls, [sync(EXHAUST), sync(FRONT)]))
    pc.fake.set_value("Time/Slow CPU", 60.0)
    before = pc.speed(EXHAUST)
    pc.link.begin([FRONT], 0, hold_others=True)
    for percent in (0, 100, 0):
        pc.link.set_percent(FRONT, percent)
        assert pc.speed(FRONT) == percent
        assert before - 0.1 <= pc.speed(EXHAUST) < before + 1
        assert pc.speed(PUMP) >= before - 0.1


def test_a_pump_that_follows_nobody_ticked_is_not_touched(tmp_path: Path) -> None:
    pump = on(f"Sync {EXHAUST}", PUMP, "AIO pump")
    controls = [pump, on("Quiet", EXHAUST, "Exhaust"), on("Quiet", FRONT, "Front")]
    pc = PC(tmp_path, config_with(controls, [sync(EXHAUST)]))
    pc.link.begin([FRONT], 0, hold_others=True)
    written = json.loads(pc.fake.current_config().read_text(encoding="utf-8"))
    assert objects(section(written, "FanControl")["Controls"])[0] == pump


def test_without_water_a_fan_on_a_pump_header_is_held_like_any_other(
    tmp_path: Path,
) -> None:
    top = on(f"Sync {EXHAUST}", PUMP, "Top")
    controls = [top, on("Quiet", EXHAUST, "Exhaust"), on("Quiet", FRONT, "Front")]
    for folder, air_cooled in (("water", False), ("air", True)):
        pc = PC(tmp_path / folder, config_with(controls, [sync(EXHAUST)]))
        pc.link.begin([FRONT], 0, hold_others=True, air_cooled=air_cooled)
        written = json.loads(pc.fake.current_config().read_text(encoding="utf-8"))
        kept = objects(section(written, "FanControl")["Controls"])[0]
        assert (kept != top) == air_cooled


def refusal(pc: PC, *fans: str) -> str:
    with pytest.raises(FanControlError) as refused:
        pc.link.begin(fans, 100, hold_others=True)
    assert pc.fake.loads == [], "no fan was touched"
    return str(refused.value)


OWN_CURVE = "in FanControl, then try again."


@pytest.mark.parametrize("shown", [None, 0.0])
def test_no_test_if_the_speed_of_a_follower_is_unknown(
    tmp_path: Path, shown: float | None
) -> None:
    """0% is no speed of a pump that turns."""
    pump = on(f"Sync {FRONT}", PUMP, "AIO pump")
    pc = PC(tmp_path, config_with([pump, on("Quiet", FRONT, "Front")], [sync(FRONT)]))
    pc.fake.gets = lambda fan, percent: shown if fan == PUMP else percent
    text = refusal(pc, FRONT)
    assert text.startswith("AIO pump follows Front, and FanControl does not show")
    assert text.endswith(f"Give AIO pump its own curve {OWN_CURVE}")
    assert "Select" not in text, "nobody should select a pump"
    with pytest.raises(FanControlError, match="Select AIO pump too, or give it"):
        pc.link.begin([FRONT], 100, air_cooled=True)


def test_no_test_if_a_follower_cannot_be_held(tmp_path: Path) -> None:
    turns = {**mix("Turns", 0, f"Sync {FRONT}"), "CommandMode": 1}
    controls = [on("Turns", EXHAUST, "Exhaust"), on("Quiet", FRONT, "Front")]
    text = refusal(PC(tmp_path, config_with(controls, [sync(FRONT), turns])), FRONT)
    assert text.startswith("Exhaust follows Front, and its curve is set in RPM")
    assert text.endswith(f"Select Exhaust too, or give it its own curve {OWN_CURVE}")


NEW_KIND: Entry = {"Name": "New", "CommandMode": 0, "Follows": {"Id": FRONT}}


@pytest.mark.parametrize(
    ("curves", "customs"),
    [
        pytest.param([NEW_KIND], [], id="a new kind of curve"),
        pytest.param(
            [{**graph("New", CPU, "0,0"), "Plus": [FRONT]}], [], id="a new part"
        ),
        pytest.param([mix("New", 0, "Quiet", "Gone")], [], id="a part is missing"),
        pytest.param([sync("/lpc/old/control/1") | {"Name": "New"}], [], id="old fan"),
        pytest.param([graph("New", "/hub/fan/1", "0,0")], [], id="whose rpm is it"),
        pytest.param(
            [graph("New", "Sum/New", "0,0")],
            [{"NickName": "New", "Identifier": "Sum/New", "Of": 3}],
            id="a new kind of sensor",
        ),
    ],
)
def test_no_test_if_nobody_knows_what_a_fan_follows(
    tmp_path: Path, curves: Sequence[Entry], customs: Sequence[Entry]
) -> None:
    controls = [on("New", EXHAUST, "Exhaust"), on("Quiet", FRONT, "Front")]
    pc = PC(tmp_path, config_with(controls, curves, customs))
    pc.fake.add(Sensor("/hub/fan/1", "Rpm", "Fan 1", "Some Hub", 900.0))
    text = refusal(pc, FRONT)
    assert text.startswith("Exhaust might stop during the test")
    assert "does not support" in text
    assert text.endswith(f"Select Exhaust too, or give it its own curve {OWN_CURVE}")
    pc.link.begin([FRONT, EXHAUST], 100, hold_others=True)
    assert pc.speed(EXHAUST) == 100, "with both ticked it does not matter"


def follows(config: Entry, fan: str, *taken: str) -> tuple[Sequence[str], str]:
    found = Followed(config, sensors()).of(fan, taken)
    return found.fans, found.unclear


def test_a_curve_on_a_fans_rpm_follows_that_fan() -> None:
    controls = [
        on("Odd", PUMP, "Pump"),
        on("Quiet", FRONT, "Front", PairedFanSensor={"Identifier": EXHAUST_RPM}),
        on("Quiet", EXHAUST, "Exhaust", PairedFanSensor=None),
    ]
    config = config_with(controls, [graph("Odd", EXHAUST_RPM, "0,0")])
    # Paired with one, and on the connector of the other: it may be either.
    assert {*follows(config, PUMP)[0]} == {FRONT, EXHAUST}
    config = config_with(controls, [trigger("Odd", FRONT_RPM)])
    assert follows(config, PUMP) == ((FRONT,), "")


def test_what_follows_no_fan() -> None:
    line: Entry = {
        **graph("Line", "Time/Slow CPU"),
        "MinimumFanSpeed": 20,
        "MaximumFanSpeed": 90,
    }
    auto: Entry = {
        "Name": "Auto",
        "CommandMode": 0,
        "SelectedTempSource": {"Identifier": "File/Water"},
        "Step": 2,
        "Deadband": 3,
        "MinFanSpeed": 20,
    }
    flat: Entry = {"Name": "45", "CommandMode": 0, "Percent": 45, "Colour": "red"}
    water: Entry = {"Identifier": "File/Water", "FileFullName": "C:/water.sensor"}
    every = mix("Every", 0, "Quiet", "Line", "Auto", "45", "Trigger")
    curves = [line, auto, flat, trigger("Trigger", CPU), every]
    config = config_with([on("Every", EXHAUST, "Exhaust")], curves, [water])
    assert follows(config, EXHAUST) == ((), "")


@pytest.mark.parametrize("changes", [{"ManualControl": True}, {"Enable": False}])
def test_a_fan_that_no_curve_drives_passes_nothing_on(changes: Entry) -> None:
    controls = [
        on(f"Sync {EXHAUST}", PUMP, "Pump"),
        on(f"Sync {FRONT}", EXHAUST, "Exhaust", **changes),
        on("Quiet", FRONT, "Front"),
    ]
    config = config_with(controls, [sync(EXHAUST), sync(FRONT)])
    assert follows(config, PUMP) == ((EXHAUST,), "")


def test_fans_that_follow_each_other_end_the_search() -> None:
    controls = [on(f"Sync {EXHAUST}", PUMP, "Pump"), on(f"Sync {PUMP}", EXHAUST, "Ex")]
    config = config_with(controls, [sync(EXHAUST), sync(PUMP)])
    assert {*follows(config, PUMP)[0]} == {EXHAUST}


def test_what_a_ticked_fan_followed_before_does_not_matter() -> None:
    controls = [on(f"Sync {FRONT}", PUMP, "Pump"), on("New", FRONT, "Front")]
    config = config_with(controls, [sync(FRONT), NEW_KIND])
    assert follows(config, PUMP, FRONT) == ((FRONT,), "")
    assert follows(config, PUMP)[1]
