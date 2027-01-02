import json
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fake_fancontrol import (
    CPU,
    DIMM,
    EMPTY,
    EXHAUST,
    FRONT,
    GPU,
    PUMP,
    Clock,
    FakeFanControl,
    FakeStartup,
    control,
    graph,
    user_config,
)

from acousticurve.fancontrol import link as link_module
from acousticurve.fancontrol import restore, stall
from acousticurve.fancontrol.card_limit import Card
from acousticurve.fancontrol.config import objects, section, text
from acousticurve.fancontrol.link import FanControlLink, recover, remind
from acousticurve.fancontrol.model import (
    FanControlError,
    FanLink,
    LongTestLink,
    NoAnswerError,
    PossiblePump,
    Told,
    TooWarmError,
)
from acousticurve.fancontrol.rpc import Sensor


def within(seconds: float, condition: Callable[[], bool]) -> bool:
    until = time.monotonic() + seconds
    while not condition() and time.monotonic() < until:
        time.sleep(0.01)
    return condition()


class FakeWatchdog:
    """Stands in for the watchdog process, and notes what FanControl had loaded."""

    def __init__(self, fake: FakeFanControl) -> None:
        self._fake = fake
        self.fails = False
        self.running = False
        self.loads_before: list[Path] = []

    def start(self, state_file: Path) -> FakeWatchdog:
        if self.fails:
            raise FanControlError("The safety helper did not start.")
        assert state_file.exists()
        self.loads_before = self._fake.loads
        self.running = True
        return self

    def stop(self) -> None:
        self.running = False


class Setup:
    def __init__(self, folder: Path, config: dict[str, object] | None = None) -> None:
        self.fake = FakeFanControl.with_config(folder / "theirs", config)
        self.work = folder / "work"
        self.watchdog = FakeWatchdog(self.fake)
        self.startup = FakeStartup()
        self.link = self.new_link()
        self.before = self.fake.config.read_bytes()

    def new_link(self) -> FanControlLink:
        return FanControlLink(self.fake, self.work, self.startup, self.watchdog.start)

    def assert_given_back(self) -> None:
        assert self.fake.current_config() == self.fake.config
        assert self.fake.config.read_bytes() == self.before
        assert list(self.work.iterdir()) == []
        assert not self.watchdog.running
        assert self.startup.command is None


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    monkeypatch.setattr(stall, "monotonic", clock)
    return clock


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def with_controls(*controls: dict[str, object]) -> dict[str, object]:
    config = user_config()
    config["FanControl"] = {
        **section(config, "FanControl"),
        "Controls": list(controls),
    }
    return config


def test_tells_which_config_is_the_users_own(setup: Setup) -> None:
    assert setup.link.user_config() == setup.fake.config
    left_over = setup.work / "test.json"
    setup.work.mkdir(exist_ok=True)
    left_over.write_text("{}", encoding="utf-8")
    setup.fake.load_config(left_over)
    with pytest.raises(FanControlError, match="config from an earlier test"):
        setup.link.user_config()


def test_fans_in_use(setup: Setup) -> None:
    link: FanLink = setup.link
    fans = link.fans()
    assert [f.identifier for f in fans] == [EXHAUST, FRONT, PUMP]
    assert [f.name for f in fans] == ["Exhaust", "Front", "Cooler"]
    # The front fans run on a curve but send no speed signal.
    assert [f.has_speed_signal for f in fans] == [True, False, True]
    assert [f.maybe_pump for f in fans] == [False, False, True]


def test_a_pump_is_also_known_by_the_name_the_user_gave_it(tmp_path: Path) -> None:
    config = with_controls(control(EXHAUST, "AIO pump"))
    (fan,) = Setup(tmp_path, config).link.fans()
    assert fan.maybe_pump


def test_a_pump_may_hang_on_a_header_for_the_processors_cooler(tmp_path: Path) -> None:
    config = with_controls(control(EXHAUST, "Radiator"), control(FRONT, "My AIO"))
    setup = Setup(tmp_path, config)
    assert [f.for_cpu_cooler for f in setup.link.fans()] == [False, True]
    names = (
        "CPU Fan",
        "CPU Optional Fan",
        "AIO Fan",
        "Water Flow+",
        "Liquid",
        "Cooler",
    )
    for name in names:
        setup.fake.add(Sensor(EXHAUST, "Control", name, "Some Board", 30.0))
        fan = setup.new_link().fans()[0]
        assert (fan.name, fan.for_cpu_cooler) == ("Radiator", True), name


UNPAIRED: dict[str, object] = {"Mode": 0, "Identifier": None}


REMOVED: dict[str, object] = {"Mode": 2, "Identifier": None}
HEADER = ("/lpc/chip/0/control/7", "/lpc/chip/0/fan/7")
CARD = ("/gpu-nvidia/0/control/1", "/gpu-nvidia/0/fan/1")
NVAPI = ("NVApiWrapper/0-AB123-A/control/2", "NVApiWrapper/0-AB123-A/fan/2")
ADLX = ("ADLX/AMD Radeon RX/768/control", "ADLX/AMD Radeon RX/768/fan")
HUB = ("/usbhid/hub/control/1", "/usbhid/hub/fan/1")


@pytest.mark.parametrize(
    ("ids", "pair", "percent", "rpm", "signal"),
    [
        (CARD, UNPAIRED, 40.0, 1200.0, True),
        (NVAPI, UNPAIRED, 40.0, 1200.0, True),
        (ADLX, UNPAIRED, 40.0, 1200.0, True),
        pytest.param(CARD, UNPAIRED, 0.0, 0.0, True, id="a card that rests"),
        pytest.param(CARD, UNPAIRED, None, 0.0, True, id="nobody knows the percent"),
        pytest.param(CARD, UNPAIRED, 40.0, 0.0, False, id="it turns and shows 0"),
        pytest.param(CARD, UNPAIRED, 40.0, None, False, id="no value"),
        pytest.param(CARD, REMOVED, 40.0, 1200.0, False, id="removed by people"),
        pytest.param(
            CARD,
            {"Mode": 2, "Identifier": CARD[1]},
            40.0,
            1200.0,
            False,
            id="left over",
        ),
        pytest.param(CARD, None, 40.0, 1200.0, False, id="an older config"),
        pytest.param(CARD, {"Identifier": None}, 40.0, 1200.0, False, id="no mode"),
        pytest.param(
            HEADER, UNPAIRED, 40.0, 700.0, False, id="a header has no default"
        ),
        pytest.param(HEADER, UNPAIRED, 40.0, 0.0, False, id="a hub without rpm"),
        pytest.param(HUB, UNPAIRED, 40.0, 700.0, False, id="nobody knows of others"),
        (HEADER, {"Mode": 1, "Identifier": HEADER[1]}, 40.0, 0.0, True),
        (HEADER, {"Identifier": HEADER[1]}, 40.0, 700.0, True),
        (HEADER, {"Mode": 2, "Identifier": HEADER[1]}, 40.0, 700.0, False),
    ],
)
def test_which_speed_sensor_belongs_to_a_fan(
    tmp_path: Path,
    ids: tuple[str, str],
    pair: dict[str, object] | None,
    percent: float | None,
    rpm: float | None,
    signal: bool,
) -> None:
    """As FanControl shows it: paired by people, by FanControl itself, or not at all."""
    fan, speed = ids
    # Driven by hand, as the fake shows what a curve asks for.
    by_hand = control(fan, "It", PairedFanSensor=pair, ManualControl=True)
    setup = Setup(tmp_path, with_controls(by_hand))
    setup.fake.add(Sensor(fan, "Control", "Fan", "Some Device", percent))
    setup.fake.add(Sensor(speed, "Rpm", "Fan", "Some Device", rpm))
    link = setup.new_link()
    assert [f.has_speed_signal for f in link.fans()] == [signal]
    assert link.read().rpm == {fan: rpm if signal else None}


@pytest.mark.parametrize(
    "entry",
    [
        control(EMPTY, "Old curve", Enable=False),
        control(EMPTY, "Hidden", Enable=False, IsHidden=True),
        control(EMPTY, "Not paired", Enable=False, PairedFanSensor=UNPAIRED),
        control(EMPTY, "Null pair", Enable=False, PairedFanSensor=None),
        control(EMPTY, "Nothing drives it", SelectedFanCurve=None),
    ],
)
def test_unused_header(tmp_path: Path, entry: dict[str, object]) -> None:
    setup = Setup(tmp_path, with_controls(control(EXHAUST, "Exhaust"), entry))
    # This config does not mention the other two.
    setup.fake.remove(FRONT)
    setup.fake.remove(PUMP)
    (header,) = setup.link.unused_headers()
    assert (header.identifier, header.name) == (EMPTY, "Fan #4")
    assert EMPTY not in [f.identifier for f in setup.link.fans()]


def test_a_turning_or_driven_header_is_in_use(setup: Setup) -> None:
    assert [h.identifier for h in setup.link.unused_headers()] == [EMPTY]
    setup.fake.set_value("/lpc/chip/0/fan/3", 600.0)
    assert setup.link.unused_headers() == []
    assert EMPTY in [f.identifier for f in setup.link.fans()]


def test_reads_power_where_it_is_known(setup: Setup) -> None:
    add = setup.fake.add
    assert setup.link.read().power_w == {}
    add(Sensor("/amdcpu/0/power/1", "Power", "CPU PPT Limit", "Some CPU", 162.0))
    add(Sensor("/amdcpu/0/power/0", "Power", "Package", "Some CPU", 95.5))
    add(Sensor("/amdcpu/0/power/4", "Power", "Core #1 (SMU)", "Some CPU", 8.0))
    link = setup.new_link()
    assert link.read().power_w == {"cpu": 95.5}
    add(Sensor("/gpu-nvidia/0/power/0", "Power", "GPU Package", "Some Card", 200.0))
    link = setup.new_link()
    assert link.read().power_w == {"cpu": 95.5, "gpu": 200.0}


def test_reads_usage_where_it_is_known(setup: Setup) -> None:
    add = setup.fake.add
    assert setup.link.read().usage == {}
    add(Sensor("/amdcpu/0/load/0", "UsagePercent", "CPU Total", "Some CPU", 12.0))
    add(Sensor("/amdcpu/0/load/2", "UsagePercent", "CPU Core #1", "Some CPU", 90.0))
    add(Sensor("/gpu-nvidia/0/load/0", "UsagePercent", "GPU Core", "Some Card", 97.0))
    add(Sensor("/gpu-nvidia/0/load/1", "UsagePercent", "GPU Memory", "Some Card", 8.0))
    link = setup.new_link()
    assert link.read().usage == {"cpu": 12.0, "gpu": 97.0}


def test_reads_the_fans_that_nobody_can_set(setup: Setup) -> None:
    add = setup.fake.add
    unused = {"Some Board Fan #4": 0.0}
    assert setup.link.read().other_rpm == unused
    add(Sensor("/gpu-nvidia/0/fan/1", "Rpm", "GPU Fan 1", "Some Card", 1200.0))
    add(Sensor("/gpu-nvidia/0/fan/2", "Rpm", "GPU Fan 2", "Some Card", None))
    add(Sensor("/psu/0/fan/0", "Rpm", "Fan", "Some Supply", 0.0))
    link = setup.new_link()
    assert link.read().other_rpm == unused | {
        "Some Card GPU Fan 1": 1200.0,
        "Some Card GPU Fan 2": None,
        "Some Supply Fan": 0.0,
    }


def test_an_idle_graphics_cards_fan_is_no_header(tmp_path: Path) -> None:
    card = "/gpu-nvidia/0/control/0"
    config = with_controls(control(card, "Card", Enable=False))
    setup = Setup(tmp_path, config)
    setup.fake.add(Sensor(card, "Control", "GPU Fan", "Some Card", 0.0))
    # Unlike a header, it cannot be empty.
    assert [f.identifier for f in setup.link.fans()] == [card]
    assert card not in [h.identifier for h in setup.link.unused_headers()]


def test_temperatures_and_unit(tmp_path: Path) -> None:
    config = user_config()
    setup = Setup(tmp_path / "c", config)
    assert [t.identifier for t in setup.link.temperatures()] == [CPU, GPU, DIMM]
    assert not setup.link.uses_fahrenheit()
    config["MainWindow"] = {"Fahrenheit": True}
    assert Setup(tmp_path / "f", config).link.uses_fahrenheit()


def test_read(setup: Setup) -> None:
    readings = setup.link.read()
    assert readings.rpm == {EXHAUST: 700.0, FRONT: None, PUMP: 2000.0}
    assert readings.percent == {EXHAUST: 35.0, FRONT: 35.0, PUMP: 50.0}
    assert readings.temperatures == {CPU: 45.0, GPU: 40.0, DIMM: 42.0}


def test_a_whole_test(setup: Setup) -> None:
    link = setup.link
    link.begin([EXHAUST, FRONT], 25)
    assert link.read().percent == {EXHAUST: 25.0, FRONT: 25.0, PUMP: 50.0}
    link.set_percent(EXHAUST, 100)
    link.set_percent(FRONT, 0)
    link.set_percent(EXHAUST, 45.04)
    assert link.read().percent == {EXHAUST: 45.0, FRONT: 0.0, PUMP: 50.0}
    # One load took over both fans, and moving them needed no other.
    assert len(setup.fake.loads) == 1
    assert setup.watchdog.running and setup.watchdog.loads_before == []
    link.end()
    setup.assert_given_back()
    link.end()
    assert len(setup.fake.loads) == 2


SLOW_CPU = "Time/Slow CPU"


def test_the_others_keep_the_fastest_speed_that_their_curve_had(
    setup: Setup, clock: Clock
) -> None:
    link = setup.link
    link.begin([FRONT], 100, hold_others=True)
    look_for(setup, clock, 10)
    assert link.read().percent == {EXHAUST: 35.0, FRONT: 100.0, PUMP: 50.0}
    setup.fake.set_value(SLOW_CPU, 70.0)
    assert link.read().percent[EXHAUST] == 70.0
    setup.fake.set_value(SLOW_CPU, 45.0)
    # Its offset is not added again with each look.
    assert [link.read().percent[EXHAUST] for _ in range(5)] == [70.0] * 5
    setup.fake.set_value(SLOW_CPU, 80.0)
    assert link.read().percent[EXHAUST] == 87.5, "its own curve goes on"
    setup.fake.set_value(SLOW_CPU, 100.0)
    assert link.read().percent[EXHAUST] == 90.0, "the user's own maximum"
    link.end()
    setup.assert_given_back()


def test_the_others_are_left_alone_unless_asked(setup: Setup) -> None:
    setup.link.begin([FRONT], 100)
    setup.fake.set_value(SLOW_CPU, 70.0)
    assert setup.link.read().percent[EXHAUST] == 70.0
    setup.fake.set_value(SLOW_CPU, 45.0)
    assert setup.link.read().percent[EXHAUST] == 35.0


def exhaust_after(setup: Setup, clock: Clock, seconds: int, more: float) -> list[float]:
    """With a board that shows more than it is asked for. A look each second."""
    setup.fake.gets = lambda fan, percent: min(percent + more, 100.0)
    setup.link.begin([FRONT], 100, hold_others=True)
    speeds: list[float] = []
    for _ in range(seconds):
        clock.now += 1
        speeds.append(setup.link.read().percent[EXHAUST] or 0.0)
    return speeds


@pytest.mark.parametrize("more", [1.0, 1.5, 2.9, 3.5, 8.0])
def test_a_board_that_shows_more_than_asked_does_not_speed_the_others_up(
    setup: Setup, clock: Clock, more: float
) -> None:
    speeds = exhaust_after(setup, clock, 300, more)
    assert min(speeds) == max(speeds)
    assert -0.1 <= speeds[0] - (35 + 2 * more) < 1


def test_a_board_that_shows_much_more_than_asked_raises_the_floor_once(
    setup: Setup, clock: Clock
) -> None:
    speeds = exhaust_after(setup, clock, 300, 14)
    assert max(speeds) == speeds[-1] == speeds[30] <= 35 + 3 * 14


def test_a_board_that_shows_a_share_more_does_not_speed_the_others_up(
    setup: Setup, clock: Clock
) -> None:
    setup.fake.gets = lambda fan, percent: min(percent * 1.1, 100.0)
    setup.link.begin([FRONT], 100, hold_others=True)
    for celsius in (45, 70, 45):
        setup.fake.set_value(SLOW_CPU, celsius)
        look_for(setup, clock, 100)
    assert setup.link.read().percent[EXHAUST] == pytest.approx(75 * 1.1, abs=8)


@pytest.mark.parametrize("more", [0.0, 1.5, 3.5])
def test_the_others_still_keep_their_fastest_speed_on_such_a_board(
    setup: Setup, clock: Clock, more: float
) -> None:
    exhaust_after(setup, clock, 20, more)
    for celsius in (52, 54, 56, 58, 60):
        setup.fake.set_value(SLOW_CPU, celsius)
        for _ in range(8):
            clock.now += 1
            fastest = setup.link.read().percent[EXHAUST]
    assert fastest == 52.5 + more
    setup.fake.set_value(SLOW_CPU, 45.0)
    for _ in range(100):
        clock.now += 1
        assert setup.link.read().percent[EXHAUST] == pytest.approx(fastest, abs=1)


PUMP_SPEED = "/lpc/chip/0/fan/2"


def look_for(setup: Setup, clock: Clock, seconds: int) -> None:
    for _ in range(seconds):
        clock.now += 1
        setup.link.read()


def test_an_unticked_pump_that_stops_with_a_ticked_fan_ends_the_test(
    setup: Setup, clock: Clock
) -> None:
    """Both can hang on one connector, or the board drives two alike. No config says
    so, and FanControl goes on showing the pump's own percent."""
    setup.link.begin([EXHAUST], 0)
    look_for(setup, clock, 20)
    setup.fake.set_value(PUMP_SPEED, 0.0)
    look_for(setup, clock, 9)
    with pytest.raises(FanControlError) as ended:
        look_for(setup, clock, 1)
    assert str(ended.value).startswith("The test stopped because Cooler stopped")
    assert "select" in str(ended.value) and "Select " not in str(ended.value)
    setup.link.end()
    setup.assert_given_back()


def test_without_water_a_fan_on_a_pump_header_may_rest_like_any_other(
    setup: Setup, clock: Clock
) -> None:
    """Many boards have such headers, and a normal fan hangs there."""
    setup.link.begin([EXHAUST], 0, air_cooled=True)
    setup.fake.set_value(PUMP_SPEED, 0.0)
    look_for(setup, clock, 20)
    assert setup.link.read().standing == ("Cooler",)


def test_without_water_a_speed_named_after_a_pump_may_rest_too(
    tmp_path: Path, clock: Clock
) -> None:
    setup = Setup(tmp_path, with_controls(control(EXHAUST, "Exhaust")))
    setup.fake.add(Sensor("/ec/fan/0", "Rpm", "Pump Fan", "Some Board", 900.0))
    setup.link.begin([EXHAUST], 0, air_cooled=True)
    setup.fake.set_value("/ec/fan/0", 0.0)
    look_for(setup, clock, 20)
    assert setup.link.read().standing == ("Some Board Pump Fan",)


def test_tells_of_a_pump_that_fancontrol_only_shows(tmp_path: Path) -> None:
    """Nobody can select it, but an answer about water cooling counts for it too."""
    setup = Setup(tmp_path)
    header = PossiblePump(PUMP, "Cooler", 2000.0)
    assert setup.link.possible_pumps() == [header], "its own speed is no second one"
    for number, (name, rpm) in enumerate(
        (("Pump", 2500.0), ("Pump 2", 0.0), ("Fan", 900.0))
    ):
        sensor = Sensor(f"/usb/cooler/fan/{number}", "Rpm", name, "Some Cooler", rpm)
        setup.fake.add(sensor)
    setup.fake.add(Sensor("/gpu-x/0/fan/3", "Rpm", "GPU Pump", "Card", 2000.0))
    assert setup.link.possible_pumps() == [
        header,
        PossiblePump("/usb/cooler/fan/0", "Some Cooler Pump", 2500.0),
        PossiblePump("/usb/cooler/fan/1", "Some Cooler Pump 2", 0.0),
    ]
    setup.fake.set_value("/usb/cooler/fan/1", 1900.0)
    assert setup.link.read().pump_rpm == {
        PUMP: 2000.0,
        "/usb/cooler/fan/0": 2500.0,
        "/usb/cooler/fan/1": 1900.0,
    }


def test_a_pump_header_without_a_pair_shows_the_speed_with_its_number(
    tmp_path: Path,
) -> None:
    """Else it would count as one without an RPM for ever."""
    lonely = control(PUMP, "Cooler", PairedFanSensor=UNPAIRED)
    setup = Setup(tmp_path, with_controls(control(EXHAUST, "Exhaust"), lonely))
    assert setup.link.possible_pumps() == [PossiblePump(PUMP, "Cooler", 2000.0)]
    readings = setup.link.read()
    assert readings.rpm[PUMP] is None and readings.pump_rpm == {PUMP: 2000.0}


def test_a_cpu_fan_that_fancontrol_only_shows_may_be_a_pump(
    tmp_path: Path, clock: Clock
) -> None:
    setup = Setup(tmp_path, with_controls(control(EXHAUST, "Exhaust")))
    setup.fake.add(Sensor("/ec/fan/0", "Rpm", "CPU Fan", "Some Board", 900.0))
    setup.link.begin([EXHAUST], 0)
    setup.fake.set_value("/ec/fan/0", 0.0)
    with pytest.raises(FanControlError, match="CPU Fan stopped"):
        look_for(setup, clock, 10)


def test_a_wrong_number_does_not_hide_the_fan_that_has_the_sensor(
    tmp_path: Path, clock: Clock
) -> None:
    """The ticked fan's speed is shown as the hub's; what has its number is watched."""
    config = with_controls(control(EXHAUST, "Exhaust", PairedFanSensor=UNPAIRED))
    setup = Setup(tmp_path, config)
    hub = "/usb/hub/fan/0"
    setup.fake.add(Sensor(hub, "Rpm", "Fan 1", "Some Hub", 700.0))
    setup.link.begin([EXHAUST], 100)
    setup.fake.set_value(hub, 1400.0)
    look_for(setup, clock, 15)
    setup.link.set_percent(EXHAUST, 0)
    setup.fake.set_value(hub, 0.0)
    look_for(setup, clock, 100)
    assert setup.link.read().standing == ()
    setup.fake.set_value("/lpc/chip/0/fan/0", 0.0)
    look_for(setup, clock, 10)
    assert setup.link.read().standing == ("Some Board Fan #1",)


def test_a_pump_that_fancontrol_only_shows_is_watched_too(
    tmp_path: Path, clock: Clock
) -> None:
    setup = Setup(tmp_path, with_controls(control(EXHAUST, "Exhaust")))
    setup.fake.add(Sensor("/usb/cooler/fan/0", "Rpm", "Pump", "Some Cooler", 2500.0))
    setup.fake.add(Sensor("/usb/cooler/fan/1", "Rpm", "Fan", "Some Cooler", 900.0))
    setup.link.begin([EXHAUST], 0)
    setup.fake.set_value("/usb/cooler/fan/1", 0.0)
    look_for(setup, clock, 30)
    setup.fake.set_value("/usb/cooler/fan/0", 0.0)
    with pytest.raises(FanControlError, match="Some Cooler Pump stopped"):
        look_for(setup, clock, 10)


@pytest.mark.parametrize("name", ["Cooler pump", "CPU Fan", "AIO"])
def test_a_possible_pump_that_nobody_paired_is_watched_by_its_number(
    tmp_path: Path, clock: Clock, name: str
) -> None:
    curves = control(PUMP, name, PairedFanSensor=UNPAIRED)
    setup = Setup(tmp_path, with_controls(control(EXHAUST, "Exhaust"), curves))
    setup.link.begin([EXHAUST], 0)
    look_for(setup, clock, 20)
    setup.fake.set_value(PUMP_SPEED, 0.0)
    with pytest.raises(FanControlError, match=f"{name} stopped"):
        look_for(setup, clock, 10)


def test_a_pump_that_its_own_curve_stops_ends_the_test_too(
    setup: Setup, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.link.begin([EXHAUST], 0)
    monkeypatch.setattr(setup.fake, "_commands", lambda: {EXHAUST: 0.0, PUMP: 0.0})
    setup.fake.set_value(PUMP_SPEED, 0.0)
    with pytest.raises(FanControlError, match="Cooler stopped"):
        look_for(setup, clock, 10)


LEFT_FAN, LEFT_SPEED = "/lpc/chip/0/control/5", "/lpc/chip/0/fan/5"


@pytest.fixture
def left_fan(tmp_path: Path, clock: Clock) -> Setup:
    """An unticked fan without a pair, which has just stopped in a test."""
    left = control(LEFT_FAN, "Left", PairedFanSensor=UNPAIRED)
    setup = Setup(tmp_path, with_controls(control(EXHAUST, "Exhaust"), left))
    setup.fake.add(Sensor(LEFT_FAN, "Control", "Fan #6", "Some Board", 40.0))
    setup.fake.add(Sensor(LEFT_SPEED, "Rpm", "Fan #6", "Some Board", 900.0))
    setup.link.begin([EXHAUST], 0)
    look_for(setup, clock, 20)
    assert setup.link.read().standing == ()
    setup.fake.set_value(LEFT_SPEED, 0.0)
    look_for(setup, clock, 10)
    assert setup.link.read().standing == ("Left",)
    return setup


def test_an_unticked_fan_that_turns_again_with_the_ticked_ones_runs_along(
    left_fan: Setup, clock: Clock
) -> None:
    left_fan.link.set_percent(EXHAUST, 100)
    look_for(left_fan, clock, 3)
    left_fan.fake.set_value(LEFT_SPEED, 900.0)
    look_for(left_fan, clock, 8)
    with pytest.raises(FanControlError, match="Left stopped.*seems to be linked"):
        look_for(left_fan, clock, 3)


def test_an_unticked_fan_that_stops_by_itself_is_let_be(
    left_fan: Setup, clock: Clock
) -> None:
    left_fan.link.set_percent(EXHAUST, 100)
    look_for(left_fan, clock, 13)
    now = left_fan.link.read()
    assert (now.standing, now.stopped_by_themselves) == ((), ("Left",))
    left_fan.link.set_percent(EXHAUST, 0)
    look_for(left_fan, clock, 100)


def test_an_unticked_fan_that_nobody_looks_into_ends_the_test(
    left_fan: Setup, clock: Clock
) -> None:
    with pytest.raises(FanControlError, match="Left stopped"):
        look_for(left_fan, clock, 60)


def test_an_unticked_fan_that_its_own_curve_stops_is_fine(
    setup: Setup, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.link.begin([FRONT], 100)
    monkeypatch.setattr(setup.fake, "_commands", lambda: {EXHAUST: 0.0, FRONT: 100.0})
    setup.fake.set_value("/lpc/chip/0/fan/0", 0.0)
    look_for(setup, clock, 60)


def test_a_floor_that_does_not_hold_ends_the_test(
    setup: Setup, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.link.begin([FRONT], 0, hold_others=True)
    monkeypatch.setattr(setup.fake, "_commands", lambda: {EXHAUST: 20.0, FRONT: 0.0})
    with pytest.raises(FanControlError, match="Exhaust slowed down"):
        look_for(setup, clock, 10)


def test_a_fan_whose_floor_cannot_be_written_follows_its_curve(
    setup: Setup, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.link.begin([FRONT], 100, hold_others=True)
    (floor,) = setup.work.glob("*/floor-*.sensor")
    written = floor.read_bytes()
    floor.unlink()
    floor.mkdir()
    setup.fake.gets = lambda fan, percent: 60.0
    monkeypatch.setattr(setup.fake, "_commands", lambda: {EXHAUST: 60.0})
    look_for(setup, clock, 10)
    assert setup.link.read().percent[EXHAUST] == 60.0
    floor.rmdir()
    floor.write_bytes(written)
    assert setup.link.read().percent[EXHAUST] == 60.0
    assert floor.read_bytes() == b"055"


IN_RPM = {**graph("Turns", CPU, "50,600", "90,1400"), "CommandMode": 1}


def mixed(name: str) -> dict[str, object]:
    return {"Name": "Both", "CommandMode": 0, "SelectedFanCurves": [{"Name": name}]}


@pytest.mark.parametrize(
    ("entry", "curves"),
    [
        (control(EXHAUST, "AIO pump"), []),
        (control(EXHAUST, "No curve", SelectedFanCurve=None), []),
        (control(EXHAUST, "By hand", ManualControl=True), []),
        (control(EXHAUST, "Off", Enable=False), []),
        (control(EXHAUST, "In rpm", SelectedFanCurve={"Name": "Turns"}), []),
        (control(EXHAUST, "Mix", SelectedFanCurve={"Name": "Both"}), [mixed("Turns")]),
    ],
)
def test_what_cannot_be_held_is_not_touched(
    tmp_path: Path, entry: dict[str, object], curves: list[dict[str, object]]
) -> None:
    config = with_controls(entry, control(FRONT, "Front"))
    inner = section(config, "FanControl")
    more = [IN_RPM, *curves]
    config["FanControl"] = {**inner, "FanCurves": [*objects(inner["FanCurves"]), *more]}
    setup = Setup(tmp_path, config)
    setup.link.begin([FRONT], 100, hold_others=True)
    written = setup.fake.current_config().read_text(encoding="utf-8")
    controls = objects(section(json.loads(written), "FanControl")["Controls"])
    assert controls[0] == entry
    assert list(setup.work.glob("*/floor-*")) == []


def test_the_guard_raises_a_slow_fan(setup: Setup) -> None:
    setup.link.begin([EXHAUST], 10)
    setup.fake.set_value(DIMM, 65.0)
    assert setup.link.read().percent[EXHAUST] == 50.0
    setup.fake.set_value(GPU, 82.0)
    assert setup.link.read().percent[EXHAUST] == 70.0
    setup.fake.set_value(CPU, 95.0)
    assert setup.link.read().percent[EXHAUST] == 100.0


def test_the_guard_uses_the_users_own_limits(setup: Setup) -> None:
    drive = "/nvme/0/temperature/0"
    setup.fake.add(Sensor(drive, "Temperature", "Composite", "Disk", 40.0))
    setup.link.begin([EXHAUST], 10, {DIMM: 60.0, drive: 55.0})
    setup.fake.set_value(DIMM, 62.0)
    assert setup.link.read().percent[EXHAUST] == 50.0
    setup.fake.set_value(drive, 57.5)
    assert setup.link.read().percent[EXHAUST] == 75.0
    setup.link.end()
    setup.fake.set_value(DIMM, 45.0)
    with pytest.raises(FanControlError, match="You set its limit"):
        setup.link.begin([EXHAUST], 10, {drive: 60.0})


@pytest.mark.parametrize(
    ("limits", "starts_below"), [(None, 10), ({}, 2), ({CPU: 95.0}, 2)]
)
def test_the_guard_of_a_long_test_starts_later(
    setup: Setup, limits: dict[str, float] | None, starts_below: float
) -> None:
    """The cooling test measures slow fans under load, with parts at their limits. But
    without a known maximum, every test has its fans at full speed at 90 °C."""
    setup.link.begin([EXHAUST], 0, limits)
    for below, percent in ((starts_below, 0), (starts_below / 2, 50), (0, 100)):
        setup.fake.set_value(CPU, 90.0 - below)
        assert setup.link.read().percent[EXHAUST] == percent


def test_a_long_test_starts_no_warmer_than_others(setup: Setup) -> None:
    setup.fake.set_value(CPU, 80.0)
    with pytest.raises(TooWarmError):
        setup.link.begin([EXHAUST], 100, {})


@pytest.mark.parametrize(
    ("limits", "celsius", "ends"),
    [(None, 79.0, True), ({}, 79.0, False), ({}, 70.0, True), ({CPU: 80.0}, 69, True)],
)
def test_only_a_long_test_lets_a_hot_processor_keep_its_temperature(
    setup: Setup,
    clock: Clock,
    limits: dict[str, float] | None,
    celsius: float,
    ends: bool,
) -> None:
    """The user's own limit is not where a processor holds itself."""
    power = Sensor("/amdcpu/0/power/0", "Power", "Package", "Some CPU", 100.0)
    usage = Sensor("/amdcpu/0/load/0", "UsagePercent", "CPU Total", "Some CPU", 99.0)
    setup.fake.add(power)
    setup.fake.add(usage)
    setup.fake.set_value(CPU, celsius)
    setup.link.begin([EXHAUST], 100, limits)

    def go_on() -> None:
        for second in range(90):
            setup.fake.set_value(power.identifier, 100.0 if second < 60 else 130.0)
            clock.now += 1
            setup.link.read()

    if ends:
        with pytest.raises(FanControlError, match="stuck"):
            go_on()
    else:
        go_on()


def test_memory_and_drives_are_guarded_also_without_a_curve_on_them(
    tmp_path: Path,
) -> None:
    setup = Setup(tmp_path, with_controls(control(EXHAUST, "Exhaust")))
    for identifier, name, value in (
        ("/nvme/0/temperature/0", "Composite Temperature", 41.0),
        ("/nvme/0/temperature/2", "Temperature #2", 62.0),
        ("/nvme/0/temperature/10", "Warning Temperature", 75.0),
        ("/ata/1/temperature/0", "Temperature", 0.0),
        ("/ata/2/temperature/0", "Temperature", None),
        ("/memory/dimm/2/temperature/0", "DIMM #2", 127.0),
        ("/lpc/chip/0/temperature/1", "Temperature #2", 50.0),
    ):
        setup.fake.add(Sensor(identifier, "Temperature", name, "", value))
    guarded = {t.identifier: t.limit_c for t in setup.link.temperatures() if t.guarded}
    # One for each drive, not its hotter second one; and none that cannot be right.
    assert guarded == {CPU: 90, GPU: 85, DIMM: 70, "/nvme/0/temperature/0": 70}
    setup.link.begin([EXHAUST], 0)
    setup.fake.set_value("/nvme/0/temperature/0", 65.0)
    assert setup.link.read().percent[EXHAUST] == 50.0
    setup.fake.set_value(DIMM, 70.0)
    assert setup.link.read().percent[EXHAUST] == 100.0


def test_a_hot_temperature_that_nothing_guards_stops_no_test(setup: Setup) -> None:
    setup.fake.add(Sensor("/lpc/x/temperature/1", "Temperature", "Chipset", "", 95.0))
    setup.link.begin([EXHAUST], 25)
    assert setup.link.read().temperatures["/lpc/x/temperature/1"] == 95.0


def test_speed_files_never_change_length(setup: Setup) -> None:
    setup.link.begin([EXHAUST], 5)
    (file,) = setup.work.glob("*/*.sensor")
    for percent, written in ((100, "100"), (0, "000"), (7.5, "008")):
        setup.link.set_percent(EXHAUST, percent)
        assert file.read_text(encoding="ascii") == written


def test_the_app_can_test_again(setup: Setup) -> None:
    for _ in range(2):
        setup.link.begin([EXHAUST], 25)
        with pytest.raises(FanControlError, match="already running"):
            setup.link.begin([FRONT], 25)
        setup.link.end()
    setup.assert_given_back()


@pytest.mark.parametrize(
    ("sensor", "value", "message"),
    [
        (CPU, 80.0, r"Some CPU Core .* 80 °C"),
        (DIMM, 60.5, r"Left memory .* 60 °C"),
        (CPU, None, "does not show a CPU temperature"),
        (CPU, 0.0, "invalid CPU temperature"),
    ],
)
def test_refuses_to_start_when_hot(
    setup: Setup, sensor: str, value: float | None, message: str
) -> None:
    setup.fake.set_value(sensor, value)
    with pytest.raises(FanControlError, match=message):
        setup.link.begin([EXHAUST], 25)
    assert setup.fake.loads == []


@pytest.mark.parametrize("asleep", [GPU, DIMM])
def test_a_temperature_without_a_value_does_not_stop_a_test(
    setup: Setup, asleep: str
) -> None:
    setup.fake.set_value(asleep, None)
    setup.link.begin([EXHAUST], 10)
    written = setup.fake.current_config().read_text(encoding="utf-8")
    inner = section(json.loads(written), "FanControl")
    guards = [c for c in objects(inner["FanCurves"]) if "guard" in str(c["Name"])]
    guarded = [
        text(section(guard, "SelectedTempSource"), "Identifier") for guard in guards
    ]
    assert CPU in guarded and asleep not in guarded
    setup.fake.set_value(CPU, 90.0)
    assert setup.link.read().percent[EXHAUST] == 100.0


def test_a_card_that_wakes_up_too_warm_ends_the_test(setup: Setup) -> None:
    setup.fake.set_value(GPU, None)
    setup.link.begin([EXHAUST], 10)
    setup.fake.set_value(GPU, 74.0)
    assert setup.link.read().temperatures[GPU] == 74.0
    # Such a number is a reading that failed, as while the card wakes up.
    setup.fake.set_value(GPU, 127.0)
    setup.link.read()
    setup.fake.set_value(GPU, 75.0)
    with pytest.raises(FanControlError, match="the GPU got too hot"):
        setup.link.read()
    setup.link.end()
    setup.assert_given_back()


@pytest.mark.parametrize("shown", [None, 0.0, 127.0, "gone"])
def test_a_processor_temperature_that_is_lost_ends_the_test(
    setup: Setup, clock: Clock, shown: float | str | None
) -> None:
    setup.link.begin([EXHAUST], 10)
    if isinstance(shown, str):
        setup.fake.remove(CPU)
    else:
        setup.fake.set_value(CPU, shown)
    clock.now += 9
    setup.link.read()
    clock.now += 1
    with pytest.raises(
        FanControlError, match="no longer shows a valid CPU temperature"
    ):
        setup.link.read()
    with pytest.raises(
        FanControlError, match="no longer shows a valid CPU temperature"
    ):
        setup.link.set_percent(EXHAUST, 50)
    setup.link.end()
    setup.assert_given_back()


@pytest.mark.parametrize(("lost", "said"), [(GPU, "of the GPU"), (DIMM, "of the RAM")])
@pytest.mark.parametrize("shown", [None, 0.0])
def test_any_guarded_temperature_that_is_lost_ends_the_test(
    setup: Setup, clock: Clock, lost: str, said: str, shown: float | None
) -> None:
    """Without a value, its guard in FanControl does nothing."""
    usage = Sensor("/gpu-nvidia/0/load/0", "UsagePercent", "GPU Core", "Card", 60.0)
    setup.fake.add(usage)
    setup.link.begin([EXHAUST], 10)
    setup.fake.set_value(lost, shown)
    clock.now += 9
    setup.link.read()
    clock.now += 1
    with pytest.raises(
        FanControlError, match=f"no longer shows the temperature {said}"
    ):
        setup.link.read()
    setup.link.end()
    setup.assert_given_back()


CARD_USAGE = "/gpu-nvidia/0/load/0"
CARD_POWER = "/gpu-nvidia/0/power/0"


@pytest.mark.parametrize("shows", ["nothing", "that it is idle"])
def test_an_idle_card_may_go_to_sleep_during_a_test(
    setup: Setup, clock: Clock, shows: str
) -> None:
    setup.fake.add(Sensor(CARD_USAGE, "UsagePercent", "GPU Core", "Some Card", 1.0))
    setup.fake.add(Sensor(CARD_POWER, "Power", "GPU Package", "Some Card", 12.0))
    setup.link.begin([EXHAUST], 10)
    setup.link.read()
    asleep = [GPU, CARD_USAGE, CARD_POWER] if shows == "nothing" else [GPU]
    for sensor in asleep:
        setup.fake.set_value(sensor, None)
    for _ in range(10):
        clock.now += 9
        setup.link.read()
    setup.fake.set_value(GPU, 80.0)
    assert setup.link.read().percent[EXHAUST] == 50.0, "awake, its guard acts again"


@pytest.mark.parametrize(("sensor", "value"), [(CARD_USAGE, 90.0), (CARD_POWER, 150.0)])
def test_a_card_at_work_does_not_sleep(
    setup: Setup, clock: Clock, sensor: str, value: float
) -> None:
    setup.fake.add(Sensor(CARD_USAGE, "UsagePercent", "GPU Core", "Some Card", 1.0))
    setup.fake.add(Sensor(CARD_POWER, "Power", "GPU Package", "Some Card", 12.0))
    setup.link.begin([EXHAUST], 10)
    setup.fake.set_value(GPU, None)
    clock.now += 30
    setup.link.read()
    setup.fake.set_value(sensor, value)
    with pytest.raises(FanControlError, match="temperature of the GPU"):
        setup.link.read()


def test_a_card_that_was_warm_does_not_sleep(setup: Setup, clock: Clock) -> None:
    setup.link.begin([EXHAUST], 10)
    setup.fake.set_value(GPU, 68.0)
    setup.link.read()
    setup.fake.set_value(GPU, None)
    clock.now += 10
    with pytest.raises(FanControlError, match="temperature of the GPU"):
        setup.link.read()


def test_a_card_that_woke_up_is_watched_like_the_others(
    setup: Setup, clock: Clock
) -> None:
    setup.fake.set_value(GPU, None)
    setup.link.begin([EXHAUST], 10)
    clock.now += 60
    setup.link.read()
    setup.fake.set_value(GPU, 70.0)
    setup.link.read()
    setup.fake.set_value(GPU, None)
    clock.now += 10
    with pytest.raises(FanControlError, match="temperature of the GPU"):
        setup.link.read()


def test_a_short_gap_in_the_processors_temperature_does_not_matter(
    setup: Setup, clock: Clock
) -> None:
    setup.link.begin([EXHAUST], 10)
    for _ in range(5):
        setup.fake.set_value(CPU, None)
        clock.now += 9
        setup.link.read()
        setup.fake.set_value(CPU, 45.0)
        clock.now += 1
        setup.link.read()


def test_the_speed_of_a_card_in_the_test_is_nothing_else(tmp_path: Path) -> None:
    card = "/gpu-nvidia/0/control/1"
    setup = Setup(
        tmp_path,
        with_controls(control(card, "Card", Enable=False, PairedFanSensor=None)),
    )
    setup.fake.add(Sensor(card, "Control", "GPU Fan 1", "Some Card", 0.0))
    speed = card.replace("/control/", "/fan/")
    setup.fake.add(Sensor(speed, "Rpm", "GPU Fan 1", "Some Card", 900.0))
    assert setup.link.read().other_rpm["Some Card GPU Fan 1"] == 900.0
    setup.link.begin([card], 40)
    assert "Some Card GPU Fan 1" not in setup.link.read().other_rpm


def test_a_hot_sensor_is_named_in_the_users_unit(tmp_path: Path) -> None:
    setup = Setup(tmp_path, {**user_config(), "MainWindow": {"Fahrenheit": True}})
    setup.fake.set_value(CPU, 85.0)
    with pytest.raises(FanControlError, match="185 °F"):
        setup.link.begin([EXHAUST], 25)


def test_refuses_to_start_without_any_temperature(tmp_path: Path) -> None:
    fan = control(EXHAUST, "Exhaust", SelectedFanCurve=None, ManualControl=True)
    setup = Setup(tmp_path, with_controls(fan))
    for sensor in (CPU, GPU, DIMM):
        setup.fake.remove(sensor)
    with pytest.raises(
        FanControlError, match="does not show a CPU temperature.* CPU source is on"
    ):
        setup.link.begin([EXHAUST], 25)
    assert setup.fake.loads == []


def test_refuses_a_fan_it_does_not_know(setup: Setup) -> None:
    for fans in ((), (EXHAUST, "/lpc/gone/control/0")):
        with pytest.raises(FanControlError):
            setup.link.begin(fans, 25)
    setup.link.begin([EXHAUST], 25)
    with pytest.raises(FanControlError):
        setup.link.set_percent(FRONT, 30)
    with pytest.raises(ValueError, match="percent"):
        setup.link.set_percent(EXHAUST, 101)


def test_no_load_without_a_watchdog(setup: Setup) -> None:
    setup.watchdog.fails = True
    with pytest.raises(FanControlError, match="safety helper"):
        setup.link.begin([EXHAUST], 25)
    assert setup.fake.loads == []
    setup.assert_given_back()


def test_a_restart_is_prepared_before_the_load(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    load = setup.fake.load_config
    prepared: list[bool] = []

    def note(path: Path) -> None:
        prepared.append(setup.startup.command is not None)
        load(path)

    monkeypatch.setattr(setup.fake, "load_config", note)
    link: LongTestLink = setup.link
    link.begin([EXHAUST], 25)
    assert prepared == [True] and link.restart_covered
    link.end()
    setup.assert_given_back()


def test_a_test_goes_on_when_a_restart_cannot_be_prepared(
    setup: Setup, caplog: pytest.LogCaptureFixture
) -> None:
    setup.startup.fails = True
    setup.link.begin([EXHAUST], 25)
    assert not setup.link.restart_covered
    assert "no restore after a restart" in caplog.text
    assert setup.link.read().percent[EXHAUST] == 25.0
    setup.link.end()
    setup.assert_given_back()


def test_load_refused(setup: Setup) -> None:
    setup.fake.refuses = [True]
    with pytest.raises(FanControlError, match="did not accept"):
        setup.link.begin([EXHAUST], 25)
    setup.assert_given_back()


def test_load_that_does_nothing(setup: Setup) -> None:
    setup.fake.load_is_lost = True
    with pytest.raises(FanControlError, match="did not load the test config"):
        setup.link.begin([EXHAUST], 25)
    setup.assert_given_back()


def test_connection_lost_while_loading(setup: Setup) -> None:
    setup.fake.drops_on_load = True
    with pytest.raises(FanControlError, match=r"mine\.json"):
        setup.link.begin([EXHAUST], 25)
    # The watchdog keeps trying, and so does the next end().
    assert setup.watchdog.running
    setup.fake.drops_on_load = False
    setup.fake.answers = True
    setup.link.end()
    setup.assert_given_back()


def test_connection_lost_during_the_test(setup: Setup) -> None:
    setup.link.begin([EXHAUST], 25)
    setup.fake.answers = False
    with pytest.raises(FanControlError, match="not answering"):
        setup.link.read()
    with pytest.raises(FanControlError, match=r"mine\.json"):
        setup.link.end()
    assert setup.watchdog.running
    setup.fake.answers = True
    setup.link.end()
    setup.assert_given_back()


def test_end_tries_again(setup: Setup) -> None:
    setup.link.begin([EXHAUST], 25)
    setup.fake.refuses = [True, True]
    setup.link.end()
    setup.assert_given_back()


def test_the_fans_do_not_wait_for_a_look_that_takes_long(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.link.begin([EXHAUST], 25)
    looking, answer = threading.Event(), threading.Event()

    def slow() -> list[Sensor]:
        looking.set()
        answer.wait(5)
        return []

    monkeypatch.setattr(setup.fake, "sensors", slow)
    assert looking.wait(5)
    ending = threading.Thread(target=setup.link.end)
    ending.start()
    assert within(1, lambda: setup.fake.current_config() == setup.fake.config)
    answer.set()
    ending.join()
    setup.assert_given_back()


def test_a_test_stopped_while_the_helper_starts_moves_no_fan(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    cancelled = threading.Event()
    start = setup.watchdog.start

    def stopped_meanwhile(state_file: Path) -> FakeWatchdog:
        cancelled.set()
        return start(state_file)

    monkeypatch.setattr(setup.watchdog, "start", stopped_meanwhile)
    with pytest.raises(FanControlError, match="stopped"):
        setup.new_link().begin([EXHAUST], 25, cancelled=cancelled)
    assert setup.fake.loads == []
    setup.assert_given_back()


def test_another_config_chosen_during_the_test_is_respected(
    setup: Setup, tmp_path: Path
) -> None:
    other = tmp_path / "theirs" / "other.json"
    other.write_bytes(setup.before)
    setup.link.begin([EXHAUST], 25)
    setup.fake.load_config(other)
    with pytest.raises(FanControlError, match="different config"):
        setup.link.read()
    setup.link.end()
    assert setup.fake.current_config() == other
    assert list(setup.work.iterdir()) == []


def helper_gives_back(setup: Setup) -> None:
    state = restore.state_path(setup.work)
    session = restore.load_session(state)
    assert session is not None
    restore.give_back(setup.fake, state, session, setup.startup)


def test_a_watchdog_that_acts_before_the_load(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    load = setup.fake.load_config

    def late(path: Path) -> None:
        if not setup.fake.loads:
            made = path.read_bytes()
            helper_gives_back(setup)
            path.parent.mkdir()
            path.write_bytes(made)
        load(path)

    monkeypatch.setattr(setup.fake, "load_config", late)
    with pytest.raises(FanControlError, match="settings were restored"):
        setup.link.begin([EXHAUST], 25)
    setup.assert_given_back()


def test_fans_given_back_by_the_watchdog(setup: Setup) -> None:
    setup.link.begin([EXHAUST], 25)
    helper_gives_back(setup)
    with pytest.raises(FanControlError, match="settings were restored"):
        setup.link.set_percent(EXHAUST, 50)
    with pytest.raises(FanControlError, match="settings were restored"):
        setup.link.read()
    loads = setup.fake.loads
    setup.link.end()
    assert setup.fake.loads == loads
    setup.assert_given_back()


def test_a_speed_file_in_use_is_tried_again(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.link.begin([EXHAUST], 25)
    opened = Path.open
    failures = [PermissionError(), PermissionError()]

    def busy(
        self: Path,
        mode: str = "r",
        buffering: int = -1,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> object:
        # Other threads read files meanwhile, such as the watch on the guard.
        if failures and mode == "r+b":
            raise failures.pop()
        return opened(self, mode, buffering, encoding, errors, newline)

    monkeypatch.setattr(Path, "open", busy)
    setup.link.set_percent(EXHAUST, 50)
    monkeypatch.undo()
    assert not failures
    assert setup.link.read().percent[EXHAUST] == 50.0


def connect_to(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(link_module, "connect_rpc", lambda: setup.fake)
    monkeypatch.setattr(link_module, "RunKey", lambda: setup.startup)


@pytest.mark.parametrize(
    ("sensor", "cards", "only", "maximum", "asks"),
    [
        (DIMM, 1, True, 95, 1),
        (DIMM, 1, False, None, 1),
        # Nothing depends on it.
        (DIMM, 2, True, None, 0),
        (DIMM, 0, True, None, 0),
        ("", 1, True, None, 0),
    ],
)
def test_windows_is_only_asked_for_a_named_sensor_and_one_card(
    setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
    sensor: str,
    cards: int,
    only: bool,
    maximum: float | None,
    asks: int,
) -> None:
    connect_to(setup, monkeypatch)
    shown = (Card("NVIDIA TITAN V", 95),) * cards
    monkeypatch.setattr(link_module, "nvidia_cards", lambda: shown)
    asked: list[bool] = []

    def has_only_an_nvidia_card() -> bool:
        asked.append(only)
        return only

    link = link_module.connect(setup.work, Told(sensor), has_only_an_nvidia_card)
    found = {t.identifier: t.maximum_c for t in link.temperatures()}
    assert (found[DIMM], len(asked)) == (maximum, asks)


def test_recover_after_a_crash(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    connect_to(setup, monkeypatch)
    setup.link.begin([EXHAUST], 25)
    setup.watchdog.stop()  # both processes are gone
    assert recover(setup.work)
    setup.assert_given_back()
    assert not recover(setup.work)
    assert len(setup.fake.loads) == 2


def test_recover_after_a_crash_before_the_load(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    connect_to(setup, monkeypatch)

    def crash(path: Path) -> None:
        raise KeyboardInterrupt

    state = restore.state_path(setup.work)
    with monkeypatch.context() as patch:
        patch.setattr(setup.fake, "load_config", crash)
        patch.setattr(link_module, "give_back", crash_give_back)
        with pytest.raises(SystemExit):
            setup.link.begin([EXHAUST], 25)
    setup.watchdog.stop()
    assert state.exists()
    assert recover(setup.work)
    # The user's config was still loaded, so loading it could only do harm.
    assert setup.fake.loads == []
    setup.assert_given_back()


def crash_give_back(*args: object, **kwargs: object) -> None:
    raise SystemExit


def test_nothing_to_recover_needs_no_fancontrol(tmp_path: Path) -> None:
    assert not recover(tmp_path)


def test_begin_recovers_first(setup: Setup) -> None:
    setup.link.begin([EXHAUST], 25)
    again = setup.new_link()
    again.begin([EXHAUST], 30)
    again.end()
    setup.assert_given_back()


def test_a_leftover_test_config_is_never_taken_for_the_users(setup: Setup) -> None:
    setup.link.begin([EXHAUST], 25)
    restore.state_path(setup.work).unlink()
    again = setup.new_link()
    with pytest.raises(FanControlError, match="Load your own config"):
        again.begin([EXHAUST], 25)


def test_a_config_that_cannot_be_read(setup: Setup) -> None:
    setup.fake.config.write_text("{", encoding="utf-8")
    with pytest.raises(FanControlError, match=r"mine\.json"):
        setup.link.fans()
    setup.fake.config.write_text(json.dumps({}), encoding="utf-8")
    with pytest.raises(FanControlError, match=r"mine\.json"):
        setup.link.fans()


def test_a_config_that_was_never_saved(setup: Setup) -> None:
    setup.fake.config.unlink()
    with pytest.raises(FanControlError, match="not saved its settings yet"):
        setup.link.fans()


def test_below_which_speed_a_fan_stands_still(tmp_path: Path) -> None:
    calibration = [[1, 0, False], [10, 290, False], [100, 1400, False]]
    config = with_controls(
        control(EXHAUST, "Exhaust", Calibration=calibration),
        control(FRONT, "Front", Calibration=[]),
    )
    fans = Setup(tmp_path, config).link.fans()
    assert [fan.stands_still_below for fan in fans] == [7, 0]


def test_the_test_config_is_a_full_copy(setup: Setup) -> None:
    setup.link.begin([EXHAUST], 25)
    written = setup.fake.current_config().read_text(encoding="utf-8")
    assert "grün" in written
    controls = objects(section(json.loads(written), "FanControl")["Controls"])
    assert len(controls) == 4


def test_a_sensor_that_a_fan_depends_on_is_missing(tmp_path: Path) -> None:
    config = user_config()
    inner = section(config, "FanControl")
    plugin = "Some Plugin/virtual/1"
    inner["FanCurves"] = [
        *objects(inner["FanCurves"]),
        graph("Card", plugin, "50,30", "80,100"),
        {"Name": "Both", "SelectedFanCurves": [{"Name": "Quiet"}, {"Name": "Card"}]},
    ]
    config["FanControl"] = inner
    assert plugin not in [
        t.identifier for t in Setup(tmp_path / "a", config).link.temperatures()
    ]
    inner["Controls"] = [control(EXHAUST, "Exhaust", SelectedFanCurve={"Name": "Both"})]
    setup = Setup(tmp_path / "b", config)
    assert plugin in [t.identifier for t in setup.link.temperatures()]
    setup.link.begin([EXHAUST], 25)
    assert setup.link.read().percent[EXHAUST] == 25.0


def test_fancontrol_stops_updating(setup: Setup, clock: Clock) -> None:
    setup.link.begin([EXHAUST], 25)
    for _ in range(30):
        clock.now += 1
        setup.link.read()
    setup.fake.frozen = True
    setup.link.read()
    clock.now += 9
    setup.link.read()
    clock.now += 1
    with pytest.raises(FanControlError, match="FanControl stopped updating"):
        setup.link.read()
    # What was measured meanwhile is worthless, so the test does not go on.
    setup.fake.frozen = False
    with pytest.raises(FanControlError, match="FanControl stopped updating"):
        setup.link.read()
    with pytest.raises(FanControlError, match="FanControl stopped updating"):
        setup.link.set_percent(EXHAUST, 50)
    setup.link.end()
    setup.assert_given_back()
    setup.link.read()


def test_a_stall_is_noticed_while_nobody_reads(
    setup: Setup, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stall, "LOOK_EVERY_S", 0.001)
    setup.link.begin([EXHAUST], 25)
    setup.fake.frozen = True
    looks = setup.fake.sensor_calls
    wait_until(lambda: setup.fake.sensor_calls > looks + 2)
    clock.now += 10
    looks = setup.fake.sensor_calls
    wait_until(lambda: setup.fake.sensor_calls > looks + 2)
    setup.fake.frozen = False
    with pytest.raises(FanControlError, match="FanControl stopped updating"):
        setup.link.read()
    setup.link.end()
    looks = setup.fake.sensor_calls
    time.sleep(0.02)
    assert setup.fake.sensor_calls == looks


def wait_until(done: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 10
    while not done():
        assert time.monotonic() < deadline
        time.sleep(0.001)


def test_says_at_once_that_fancontrol_does_not_take_the_fans_back(
    setup: Setup, clock: Clock
) -> None:
    told: list[float] = []
    setup.link.begin([EXHAUST], 0)
    setup.fake.answers = False
    start = clock.now

    def come_back() -> None:
        setup.fake.answers = clock.now > start + 60

    clock.on_sleep = come_back
    setup.link.end(lambda: told.append(clock.now - start))
    assert told == [0], "once, and before it waits"
    setup.assert_given_back()


def test_a_window_that_fails_does_not_keep_the_fans(setup: Setup, clock: Clock) -> None:
    told: list[float] = []

    def fail() -> None:
        told.append(clock.now)
        raise RuntimeError("the window is gone")

    setup.link.begin([EXHAUST], 0)
    setup.fake.answers = False
    start = clock.now

    def come_back() -> None:
        setup.fake.answers = clock.now > start + 60

    clock.on_sleep = come_back
    setup.link.end(fail)
    assert told == [start], "once"
    setup.assert_given_back()


def test_a_locked_file_does_not_hide_that_the_fans_are_back(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.link.begin([EXHAUST], 0)
    unlink = Path.unlink

    def locked(self: Path, missing_ok: bool = False) -> None:
        if self.name == "restore.json":
            raise PermissionError(13, "Access is denied")
        unlink(self, missing_ok)

    with monkeypatch.context() as meanwhile:
        meanwhile.setattr(Path, "unlink", locked)
        setup.link.end()
        assert setup.fake.current_config() == setup.fake.config
    # The file that is left does no harm to the next test.
    setup.new_link().begin([EXHAUST], 0)
    assert len(setup.fake.loads) == 3


def test_says_nothing_when_the_fans_come_back_at_once(setup: Setup) -> None:
    told: list[str] = []
    setup.link.begin([EXHAUST], 0)
    setup.link.end(lambda: told.append("trouble"))
    assert told == []
    setup.assert_given_back()


@pytest.mark.parametrize("shown", ["", "."])
def test_a_fancontrol_that_is_still_starting_has_not_left_the_test(
    setup: Setup, clock: Clock, monkeypatch: pytest.MonkeyPatch, shown: str
) -> None:
    """It answers before it has loaded a config, and then loads the test's again."""
    setup.link.begin([EXHAUST], 0)
    current = setup.fake.current_config
    start = clock.now

    def starting() -> Path:
        return current() if clock.now > start + 5 else setup.fake.config.parent / shown

    monkeypatch.setattr(setup.fake, "current_config", starting)
    setup.link.end()
    monkeypatch.undo()
    setup.assert_given_back()


def test_end_keeps_trying_for_two_minutes(setup: Setup, clock: Clock) -> None:
    setup.link.begin([EXHAUST], 25)
    setup.fake.answers = False
    start = clock.now

    def come_back() -> None:
        setup.fake.answers = clock.now > start + 110

    clock.on_sleep = come_back
    setup.link.end()
    setup.assert_given_back()


def test_a_fault_of_the_guards_is_told_although_nothing_answers(
    setup: Setup, clock: Clock
) -> None:
    """A long test waits a while for an answer, but never for this."""
    setup.link.begin([EXHAUST], 25)
    setup.link.read()
    setup.fake.answers = False
    with pytest.raises(NoAnswerError):
        setup.link.read()
    clock.now += 11
    told: list[str] = []

    def is_told() -> bool:
        with pytest.raises(FanControlError) as ended:
            setup.link.read()
        told.append(str(ended.value))
        return "stopped updating" in told[-1]

    assert within(5, is_told), told[-1]
    setup.fake.answers = True
    setup.link.end()
    setup.assert_given_back()


def test_a_refusal_names_the_users_own_limit_if_that_is_the_reason(
    setup: Setup,
) -> None:
    with pytest.raises(TooWarmError) as refused:
        setup.link.begin([EXHAUST], 100, {GPU: 48})
    assert str(refused.value) == (
        "Some Card GPU Core is at 40 °C. You set its limit to 48 °C, so the test can "
        "only start below 38 °C. Let the PC cool down, then try again."
    )
    setup.fake.set_value(GPU, 80.0)
    with pytest.raises(TooWarmError, match="too hot to slow the fans down"):
        setup.link.begin([EXHAUST], 100, {GPU: 48})


@pytest.mark.parametrize("held", [1, 2, 3])
def test_fancontrol_starts_with_the_users_config_after_a_test(
    setup: Setup, held: int
) -> None:
    """While another program has the file open, FanControl does not note which config it
    loaded, and never makes up for it. After a restart of the PC it would look for the
    test's, which is gone, and control no fan."""
    setup.link.begin([EXHAUST], 25)
    assert setup.fake.remembered_config() == setup.fake.current_config()
    setup.fake.held = held
    setup.link.end()
    assert setup.fake.remembered_config() == setup.fake.config
    setup.assert_given_back()


def test_nothing_is_loaded_again_if_fancontrol_noted_the_users_config(
    setup: Setup,
) -> None:
    setup.link.begin([EXHAUST], 25)
    setup.link.end()
    assert len(setup.fake.loads) == 2


def test_the_config_that_people_chose_during_the_test_is_noted(setup: Setup) -> None:
    setup.link.begin([EXHAUST], 25)
    other = setup.fake.config.with_name("other.json")
    other.write_bytes(setup.before)
    setup.fake.held = 1
    setup.fake.load_config(other)
    setup.link.end()
    assert setup.fake.current_config() == setup.fake.remembered_config() == other


def test_a_file_that_stays_open_does_not_fail_the_test(setup: Setup) -> None:
    setup.link.begin([EXHAUST], 25)
    setup.fake.held = 1000
    setup.link.end()
    setup.assert_given_back()
    # The next time that the app connects, it tries again.
    setup.fake.held = 0
    remind(setup.fake, setup.work, setup.startup)
    assert setup.fake.remembered_config() == setup.fake.config
    setup.assert_given_back()


def test_a_test_of_an_earlier_version_is_made_up_for(setup: Setup) -> None:
    """FanControl notes the folder and the name apart, so that only one can be old."""
    for name in ("theirs", "work/test-1"):
        gone = setup.work.parent / name / "acousticurve-test-1.json"
        gone.parent.mkdir(parents=True, exist_ok=True)
        gone.write_bytes(setup.before)
        setup.fake.load_config(gone)
        setup.fake.held = 1
        setup.fake.load_config(setup.fake.config)
        gone.unlink()
        assert setup.fake.remembered_config() == gone
        remind(setup.fake, setup.work, setup.startup)
        assert setup.fake.remembered_config() == setup.fake.config


def test_a_config_of_their_own_that_people_started_with_is_left_alone(
    setup: Setup,
) -> None:
    other = setup.fake.config.with_name("other.json")
    other.write_bytes(setup.before)
    setup.fake.held = 1
    setup.fake.load_config(other)
    loads = setup.fake.loads
    remind(setup.fake, setup.work, setup.startup)
    assert setup.fake.loads == loads


def test_people_hear_that_fancontrol_started_without_their_config(
    setup: Setup,
) -> None:
    gone = setup.work.parent / "theirs" / "acousticurve-test-1.json"
    gone.write_bytes(setup.before)
    setup.fake.load_config(gone)
    nowhere = setup.fake.config.with_name("userConfig.json")
    nowhere.write_bytes(setup.before)
    setup.fake.held = 1
    setup.fake.load_config(nowhere)
    gone.unlink()
    nowhere.unlink()
    with pytest.raises(FanControlError, match="Load your config in FanControl"):
        remind(setup.fake, setup.work, setup.startup)


@pytest.mark.parametrize("unreadable", [1, 2])
def test_a_note_that_cannot_be_read_is_looked_at_again(
    setup: Setup, unreadable: int
) -> None:
    setup.link.begin([EXHAUST], 25)
    setup.fake.held, setup.fake.unreadable = 1, unreadable
    setup.link.end()
    assert setup.fake.remembered_config() == setup.fake.config
    setup.assert_given_back()


def test_a_note_that_cannot_be_read_keeps_nobody_from_connecting(
    setup: Setup,
) -> None:
    setup.fake.unreadable = 1
    remind(setup.fake, setup.work, setup.startup)
    assert setup.fake.loads == []


def test_nothing_is_said_while_fancontrol_is_still_starting(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It has no config yet, and then takes up the one that it noted."""
    gone = setup.fake.config.with_name("acousticurve-test-1.json")
    monkeypatch.setattr(setup.fake, "remembered_config", lambda: gone)
    monkeypatch.setattr(setup.fake, "current_config", lambda: gone.parent)
    remind(setup.fake, setup.work, setup.startup)
    assert setup.fake.loads == []


def test_the_users_config_is_found_when_fancontrol_started_without_any(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The PC restarted after the test's config was deleted, and before all was done."""
    setup.link.begin([EXHAUST], 25)
    nowhere = setup.fake.config.with_name("userConfig.json")
    nowhere.write_bytes(setup.before)
    setup.fake.load_config(nowhere)
    nowhere.unlink()
    monkeypatch.setattr(link_module, "connect_rpc", lambda: setup.fake)
    setup.watchdog.stop()
    assert recover(setup.work)
    assert setup.fake.current_config() == setup.fake.config


class Died(BaseException):
    pass


def test_a_config_that_people_chose_is_found_after_a_crash_too(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.link.begin([EXHAUST], 25)
    other = setup.fake.config.with_name("other.json")
    other.write_bytes(setup.before)
    setup.fake.held = 1
    setup.fake.load_config(other)

    def die(path: Path) -> None:
        if path != other:
            setup.fake.on_load = lambda path: None
            raise Died

    setup.fake.on_load = die
    with pytest.raises(Died):
        setup.link.end()
    assert setup.fake.current_config() != other, "it died with the copy loaded"
    monkeypatch.setattr(link_module, "connect_rpc", lambda: setup.fake)
    assert recover(setup.work)
    assert setup.fake.current_config() == setup.fake.remembered_config() == other


def test_a_config_that_people_load_meanwhile_stays(setup: Setup) -> None:
    setup.link.begin([EXHAUST], 25)
    other = setup.fake.config.with_name("other.json")
    other.write_bytes(setup.before)
    setup.fake.held = 1
    looks = setup.fake.current_config

    def switch(path: Path) -> None:
        # The copy of their config is there, and they load another one.
        if path.name.startswith("acousticurve-test-") and looks() == path:
            setup.fake.on_load = lambda path: None
            setup.fake.load_config(other)

    setup.fake.on_load = switch
    setup.link.end()
    assert setup.fake.current_config() == setup.fake.remembered_config() == other
