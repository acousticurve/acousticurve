"""Every part that reads FanControl, on the same set of typical PCs."""

import logging
import math
from dataclasses import replace
from pathlib import Path
from queue import SimpleQueue
from threading import Event
from typing import override

import pytest
from cooling_pc import FakeMeter
from fake_fancontrol import Clock, FakeStartup
from running_pc import RunningPC, fan_sound
from synth import room_rumble
from test_curves_samples import FRONT, profile, sound
from typical_pcs import TCTL, TYPICAL_PCS, UNPROTECTED_PCS, TypicalPC

from acousticurve.curves.builder import build_plan
from acousticurve.curves.export import export_config
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.thresholds import Thresholds
from acousticurve.fancontrol import link as link_module
from acousticurve.fancontrol import restore, stall
from acousticurve.fancontrol.config import read_config
from acousticurve.fancontrol.link import recover
from acousticurve.fancontrol.model import FanControlError
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import CoolingResult, CoolingTestPlan, Load
from acousticurve.measure.model import (
    Progress,
    SoundTestError,
    SoundTestPlan,
    Stage,
)
from acousticurve.measure.soundtest import SoundTest
from acousticurve.ui.heat import obstacle

WITH_FANS = [pc for pc in TYPICAL_PCS if pc.fans]


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    monkeypatch.setattr(stall, "monotonic", clock)
    return clock


def named(pc: TypicalPC) -> str:
    return pc.name


@pytest.fixture(params=TYPICAL_PCS, ids=named)
def running(request: pytest.FixtureRequest, tmp_path: Path) -> RunningPC:
    pc = request.param
    assert isinstance(pc, TypicalPC)
    return RunningPC(pc, tmp_path)


@pytest.fixture(params=WITH_FANS, ids=named)
def with_fans(request: pytest.FixtureRequest, tmp_path: Path) -> RunningPC:
    pc = request.param
    assert isinstance(pc, TypicalPC)
    return RunningPC(pc, tmp_path)


def test_fans(running: RunningPC) -> None:
    pc, fans = running.pc, running.link.fans()
    assert [fan.identifier for fan in fans] == [*pc.fans]
    assert all(fan.name for fan in fans)
    assert {f.identifier for f in fans if f.has_speed_signal} == {*pc.signals}
    assert {f.identifier for f in fans if f.maybe_pump} == {*pc.pumps}


def test_unused_headers(running: RunningPC) -> None:
    unused = [header.identifier for header in running.link.unused_headers()]
    assert unused == [*running.pc.unused]


def test_guards_and_limits(running: RunningPC) -> None:
    listed = running.link.temperatures()
    guards = {t.identifier: t.limit_c for t in listed if t.guarded}
    assert guards == running.pc.guards
    readings = running.link.read().temperatures
    shown = [value for value in readings.values() if value is not None]
    assert all(0 < value < 110 for value in shown)
    names = [t.name for t in listed]
    assert not any("Warning" in name or "Distance" in name for name in names)


def test_power_usage_and_unit(running: RunningPC) -> None:
    readings = running.link.read()
    for shown, expected in (
        (readings.power_w, running.pc.power_w),
        (readings.usage, running.pc.usage),
    ):
        assert {s: v for s, v in shown.items() if v is not None} == expected
    assert running.link.uses_fahrenheit() is running.pc.fahrenheit


def test_every_fan_can_be_taken_over(with_fans: RunningPC) -> None:
    link, fans = with_fans.link, with_fans.pc.fans
    link.begin(fans, 25)
    assert link.read().percent == dict.fromkeys(fans, 25)
    for fan in fans:
        link.set_percent(fan, 100)
        assert link.read().percent[fan] == 100
        link.set_percent(fan, 0)
        assert link.read().percent[fan] == 0
    link.end()
    assert with_fans.fake.current_config() == with_fans.fake.config


def test_each_guard_speeds_the_fans_up(with_fans: RunningPC) -> None:
    link, pc = with_fans.link, with_fans.pc
    link.begin(pc.fans, 0)
    idle = link.read().temperatures
    for guard, limit in pc.guards.items():
        if idle[guard] is None:
            continue
        with_fans.fake.set_value(guard, limit)
        assert link.read().percent == dict.fromkeys(pc.fans, 100)
        with_fans.fake.set_value(guard, idle[guard])
        assert link.read().percent == dict.fromkeys(pc.fans, 0)


def cooling_test(running: RunningPC, plan: CoolingTestPlan) -> CoolingResult:
    test = CoolingTest(
        running.link,
        running,
        plan,
        {},
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    return test.run(lambda progress: None, lambda: False)


def test_a_cooling_test_and_its_curves(with_fans: RunningPC) -> None:
    pc = with_fans.pc
    fans = tuple(pc.fans[:2])
    loads: tuple[tuple[Load, ...], ...] = (("cpu",), ("gpu",))
    plan = CoolingTestPlan(fans, loads, (25.0,), everyday_s=10, longest_step_s=200)
    before = with_fans.link.read().temperatures
    awake = {
        load
        for load, device in pc.heats.items()
        if any(v is not None for s, v in before.items() if s.startswith(device))
    }
    result = cooling_test(with_fans, plan)

    possible = [one for one in loads if one[0] in awake]
    assert result.plan.loads == tuple(possible)
    assert len(result.steps) == len(possible) * (len(fans) + 2)
    left_out = [note for note in result.notes if "load was left out" in note]
    assert [*result.notes] == left_out
    assert len(left_out) == len(pc.heats.keys() & {"cpu", "gpu"} - awake)
    shown = {s for s, v in with_fans.link.read().temperatures.items() if v is not None}
    memory = {s for s in shown if s.startswith("/memory/")}
    assert set(result.limits) == ({*pc.guards} & shown) | memory
    assert all(result.limits[module] == 70 for module in memory)
    warmest = {s: max(step.temperatures[s] for step in result.steps) for s in shown}
    for load in possible:
        guards = [g for g in result.limits if g.startswith(pc.heats[load[0]])]
        assert all(warmest[guard] > 60 for guard in guards)

    names = {fan.identifier: fan.name for fan in with_fans.link.fans()}
    sounds = profile(
        *(replace(sound(FRONT), identifier=fan, name=names[fan]) for fan in fans)
    )
    config = read_config(with_fans.fake.config)
    today = {t.identifier: t.name for t in with_fans.link.temperatures()}
    made = build_plan(sounds, result, config)
    assert [fan.identifier for fan in made.fans] == [*fans]
    export = export_config(made, config, today)
    folder = with_fans.fake.config.parent
    after = RunningPC(replace(pc, config=export.config), folder / "after")
    percents = after.link.read().percent
    for fan in made.fans:
        percent = percents[fan.identifier]
        assert percent is not None and percent >= fan.quiet_percent
        for guard in result.limits:
            after.fake.set_value(guard, result.limits[guard])
        assert math.isclose(after.link.read().percent[fan.identifier] or 0, 100)


def test_the_log_tells_the_story_of_a_sound_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    pc = replace(TYPICAL_PCS[0], heats={})
    front, processor = pc.fans[:2]
    running = RunningPC(pc, tmp_path, hums={front: 50.0})
    monkeypatch.setattr(stall, "monotonic", running.clock)
    gets = running.fake.gets
    running.fake.gets = lambda fan, percent: (
        60.0 if (fan, percent) == (processor, 40) else gets(fan, percent)
    )
    percents = tuple(float(p) for p in range(20, 101, 10))
    plan = SoundTestPlan((front, processor), percents=percents)
    meter = FakeMeter(None)
    test = SoundTest(
        running.link, running, plan, Thresholds(), running.clock, running.sleep, meter
    )
    test.run(lambda progress: None, Event())
    lines = [record.getMessage() for record in caplog.records]
    story = "\n".join(lines)
    order = [
        "The test's config is loaded in place of mine.json",
        "Checking your microphone",
        "Cooling your PC",
        "Flush of ",
        "The tested fans are off",
        "Microphone's place: ",
        "Front at 20 %: 260 rpm; AMD Ryzen 7 7700X Core (Tctl/Tdie) 48.0 °C",
        "Front is finished: hums at 50 %",
        "Listening without ",
        " at 40 %: left out, it ran at 60 %",
        "Giving your fans back",
        "The user's own config mine.json is loaded again",
    ]
    found = [story.find(text) for text in order]
    assert -1 not in found and found == sorted(found), story
    assert len(lines) < 50


@pytest.mark.parametrize("pc", UNPROTECTED_PCS, ids=named)
def test_no_test_without_a_processor_temperature(pc: TypicalPC, tmp_path: Path) -> None:
    running = RunningPC(pc, tmp_path)
    link, fans = running.link, tuple(pc.fans[:2])
    guards = [t for t in link.temperatures() if t.guarded]
    found = obstacle(guards, link.read(), False, 0)
    assert found is not None and "CPU temperature" in found.fact
    with pytest.raises(FanControlError, match="CPU temperature"):
        link.begin(fans, 25)
    with pytest.raises(CoolingTestError, match="CPU temperature"):
        cooling_test(running, CoolingTestPlan(fans, (("gpu",),), everyday_s=10))
    assert running.fake.loads == []


@pytest.mark.parametrize(
    ("stage", "shown"),
    [
        ("microphone", None),
        ("flush", 0.0),
        ("room", 127.0),
        ("step", None),
        ("background", 0.0),
    ],
)
def test_a_processor_temperature_lost_midway_ends_the_sound_test(
    stage: Stage, shown: float | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pc = replace(TYPICAL_PCS[0], heats={})
    running = RunningPC(pc, tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)

    def lose(progress: Progress) -> None:
        if progress.stage == stage:
            running.fake.set_value(TCTL, shown)

    test = SoundTest(
        running.link,
        running,
        SoundTestPlan(tuple(pc.fans[:2]), percents=(30, 50, 70)),
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    with pytest.raises(SoundTestError, match="no longer shows a CPU") as ended:
        test.run(lose, Event())
    assert ended.value.fans_back
    assert running.fake.current_config() == running.fake.config


@pytest.mark.parametrize(
    "part", ["/memory/dimm/1/temperature/0", "/nvme/0/temperature/0"]
)
@pytest.mark.parametrize("cools", [True, False])
def test_warm_memory_or_a_warm_drive_is_flushed_and_ends_the_test(
    part: str, cools: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """None of the user's curves looks at it."""
    pc = replace(TYPICAL_PCS[0], heats={})
    running = RunningPC(pc, tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)
    limit = pc.guards[part]
    stages: list[Stage] = []

    def look(progress: Progress) -> None:
        stages.append(progress.stage)
        if progress.percent == 50 and "flush" in stages:
            running.fake.set_value(part, limit - (12 if cools else 1))
        elif progress.stage == "flush" and cools:
            running.fake.set_value(part, 40.0)

    test = SoundTest(
        running.link,
        running,
        SoundTestPlan((pc.fans[0],), percents=(30, 40, 50, 60, 70, 80)),
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    if cools:
        assert len(test.run(look, Event()).profile.fans[0].steps) == 6
        assert stages.count("flush") > 1
        return
    with pytest.raises(SoundTestError, match="got too warm") as ended:
        test.run(look, Event())
    assert ended.value.result is not None and ended.value.fans_back
    assert ended.value.result.profile.ended_by == "heat"


@pytest.mark.parametrize("back_after_s", [60, 300])
@pytest.mark.parametrize("by_hand", [True, False])
def test_fancontrol_dies_while_the_fans_stand_still(
    back_after_s: int,
    by_hand: bool,
    clock: Clock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Also just when somebody presses Stop. It is started again, sooner or later, and
    begins with the test's config, as that was its last."""
    pc = replace(TYPICAL_PCS[0], heats={})
    running = RunningPC(pc, tmp_path)
    cancelled = Event()
    fans = tuple(pc.fans[:2])
    told: list[Progress] = []

    def look(progress: Progress) -> None:
        told.append(progress)
        if progress.stage == "restoring" and progress.lost:
            assert clock.now == 0, "before it waits for anything"
        if progress.percent == 50:
            running.fake.answers = False
            if by_hand:
                cancelled.set()

    def start_fancontrol() -> None:
        running.fake.answers = clock.now >= back_after_s

    clock.on_sleep = start_fancontrol
    test = SoundTest(
        running.link,
        running,
        SoundTestPlan(fans, percents=(30, 40, 50, 60, 70, 80)),
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    with pytest.raises(SoundTestError) as ended:
        test.run(look, cancelled)
    assert [p.message for p in told if p.lost] == ["Your fans may be standing still"]
    assert ended.value.fans_back is (back_after_s < 120)
    if not ended.value.fans_back:
        assert "may be standing still" in str(ended.value)
        running.fake.answers = True
        monkeypatch.setattr(link_module, "connect_rpc", lambda: running.fake)
        monkeypatch.setattr(link_module, "RunKey", FakeStartup)
        assert recover(tmp_path / "work"), "what the window does every few seconds"
    assert running.fake.current_config() == running.fake.config


def test_a_warm_part_that_no_flush_cools_costs_no_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Such as a drive that is always near the limit it reports itself."""
    pc = replace(TYPICAL_PCS[0], heats={})
    running = RunningPC(pc, tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)
    drive = "/nvme/0/temperature/0"
    running.fake.set_value(drive, pc.guards[drive] - 11)
    stages: list[Stage] = []
    test = SoundTest(
        running.link,
        running,
        SoundTestPlan((pc.fans[0],), percents=(30, 40, 50, 60, 70, 80)),
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    test.run(lambda progress: stages.append(progress.stage), Event())
    assert stages.count("flush") == 1


def test_unticked_fans_neither_slow_down_nor_spoil_a_sound_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The processor gets warm for a while, and its fan follows the user's curve."""
    pc = replace(TYPICAL_PCS[0], heats={})
    front, processor, rear = pc.fans[:3]
    running = RunningPC(pc, tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)
    shown: list[float] = []

    def look(progress: Progress) -> None:
        warm = progress.percent is not None and 40 <= progress.percent <= 50
        celsius = 68.0 if warm else 48.0
        running.fake.set_value(TCTL, celsius)
        percent = running.link.read().percent[processor] or 0.0
        curve = 30 + max(celsius - 50, 0) * 70 / 35
        assert percent >= curve - 0.1, "never slower than the user's curve"
        if progress.stage == "step":
            shown.append(percent)

    plan = SoundTestPlan((front, rear), percents=(20, 30, 40, 50, 60, 70, 80))
    test = SoundTest(
        running.link,
        running,
        plan,
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    result = test.run(look, Event())
    assert shown == sorted(shown) and round(shown[-1]) == 66
    for fan in result.profile.fans:
        assert len(fan.steps) == 7
        assert not any("changed its speed" in note for note in fan.notes)
    assert running.fake.current_config() == running.fake.config


class FarPC(RunningPC):
    """Its microphone hears only the room, so the guide to a better place opens."""

    @override
    def record(self, seconds: float) -> tuple[Floats, int]:
        sound, rate = super().record(seconds)
        room = fan_sound(0, 9, 1, 10, hums=False)[: len(sound)]
        return room + room_rumble(len(sound), len(sound)), rate


USB_PUMP = Sensor("/usb/cooler/fan/0", "Rpm", "Pump", "Some Cooler", 2500.0)


@pytest.mark.parametrize(
    ("fault", "said"),
    [
        ("processor", "no longer shows a CPU temperature"),
        ("drive", "no longer shows the temperature of the drive"),
        ("pump", "Some Cooler Pump stood still"),
        ("frozen", "has stopped updating"),
        ("gone", "is not answering"),
        ("stop", "You stopped the test"),
    ],
)
def test_all_is_watched_while_people_look_for_a_place(
    fault: str,
    said: str,
    clock: Clock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pc = replace(TYPICAL_PCS[0], heats={})
    running = FarPC(pc, tmp_path)
    running.fake.add(USB_PUMP)
    monkeypatch.setattr(stall, "monotonic", running.clock)
    cancelled = Event()
    told: list[Progress] = []
    began: list[float] = []

    def look(progress: Progress) -> None:
        told.append(progress)
        if progress.stage != "place" or began or running.now < 90:
            return
        began.append(running.now)
        match fault:
            case "processor":
                running.fake.set_value(TCTL, None)
            case "drive":
                running.fake.set_value("/nvme/0/temperature/0", None)
            case "pump":
                running.fake.set_value(USB_PUMP.identifier, 0.0)
            case "frozen":
                running.fake.frozen = True
            case "gone":
                running.fake.answers = False
            case _:
                cancelled.set()

    def start_fancontrol() -> None:
        running.fake.answers = clock.now >= 30

    clock.on_sleep = start_fancontrol
    plan = SoundTestPlan(tuple(pc.fans[:2]), wishes=SimpleQueue())
    test = SoundTest(
        running.link,
        running,
        plan,
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    with pytest.raises(SoundTestError, match=said) as ended:
        test.run(look, cancelled)
    assert running.now - began[0] <= 12
    assert ended.value.fans_back
    assert any(p.lost for p in told) is (fault == "gone")
    assert running.fake.current_config() == running.fake.config


(FOLLOWERS,) = [pc for pc in TYPICAL_PCS if "follow" in pc.name]


@pytest.mark.parametrize("ticked", [(0,), (0, 2), (2,), (0, 2, 3)])
def test_no_unticked_fan_slows_down_with_the_ticked_ones(
    ticked: tuple[int, ...], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whichever fans are ticked, the pump and all others run as fast as before."""
    pc = replace(FOLLOWERS, heats={})
    running = RunningPC(pc, tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)
    fans = tuple(pc.fans[number] for number in ticked)
    before = running.link.read().percent
    slowest = {fan: before[fan] or 0.0 for fan in pc.fans if fan not in fans}
    assert all(percent > 30 for percent in slowest.values())

    def look(progress: Progress) -> None:
        now = running.link.read().percent
        for fan, percent in slowest.items():
            assert (now[fan] or 0.0) >= percent - 0.1, (progress.message, fan)

    percents = (20, 30, 40, 50, 60, 70, 80)
    test = SoundTest(
        running.link,
        running,
        SoundTestPlan(fans, percents=percents),
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    result = test.run(look, Event())
    assert [len(fan.steps) for fan in result.profile.fans] == [7] * len(fans)
    first = result.profile.fans[0]
    assert any("Pump Fan" in note for note in first.notes) == (0 in ticked)
    assert running.fake.current_config() == running.fake.config


def test_the_unticked_fans_keep_their_speed_while_people_look_for_a_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pc = replace(FOLLOWERS, heats={})
    running = FarPC(pc, tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)
    ticked, *others = pc.fans
    before = running.link.read().percent
    seen: list[float] = []

    def look(progress: Progress) -> None:
        now = running.link.read().percent
        for fan in others:
            assert (now[fan] or 0.0) >= (before[fan] or 0.0) - 0.1, progress.message
        if progress.stage == "place":
            seen.append(now[ticked] or 0.0)

    test = SoundTest(
        running.link,
        running,
        SoundTestPlan((ticked,), wishes=SimpleQueue()),
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    began = running.now
    with pytest.raises(SoundTestError, match="waited 10 minutes") as ended:
        test.run(look, Event())
    assert set(seen[10:]) == {100.0}, "the ticked fan is at full speed"
    assert 600 < running.now - began < 800
    assert ended.value.fans_back
    assert running.fake.current_config() == running.fake.config


def test_the_memory_is_guarded_while_the_cooling_test_heats_it(tmp_path: Path) -> None:
    """Also when none of the user's curves uses its temperature."""
    module = "/memory/dimm/1/temperature/0"
    running = RunningPC(TYPICAL_PCS[0], tmp_path)
    fan = running.pc.fans[0]
    plan = CoolingTestPlan((fan,), (("cpu", "ram"),), (25.0,), everyday_s=0)
    began: list[float] = []

    def look(progress: CoolingProgress) -> None:
        if progress.stage == "step" and not began:
            running.fake.set_value(module, 69.0)
            began.append(running.link.read().percent[fan] or 0)
            running.fake.set_value(module, 39.0)

    test = CoolingTest(
        running.link, running, plan, {}, running.clock, running.sleep, FakeMeter(None)
    )
    result = test.run(look, lambda: False)
    assert result.limits[module] == 70
    assert began and began[0] >= 90


def test_a_laptop_has_nothing_to_test(tmp_path: Path) -> None:
    (pc,) = [pc for pc in TYPICAL_PCS if not pc.fans]
    laptop = RunningPC(pc, tmp_path)
    with pytest.raises(FanControlError, match="Choose the fans"):
        laptop.link.begin([], 25)
    with pytest.raises(CoolingTestError, match="at least one fan"):
        cooling_test(laptop, CoolingTestPlan(()))
