"""Every part that reads FanControl, on the same set of typical PCs."""

import json
import logging
import math
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from queue import SimpleQueue
from threading import Event
from typing import Literal, override

import pytest
from cooling_pc import FakeMeter
from exported import curves_of, missing, speeds
from fake_fancontrol import Clock, FakeFanControl, FakeStartup, graph
from planned import never_slower, percents
from running_pc import RunningPC, fan_sound
from synth import room_rumble
from test_curves_samples import FRONT, profile, sound
from typical_pcs import (
    TCTL,
    TYPICAL_PCS,
    UNPROTECTED_PCS,
    UNSEEN_CARDS,
    TypicalPC,
    highest,
    synced,
)

from acousticurve.curves.builder import build_plan
from acousticurve.curves.config import identifier, objects, section_of
from acousticurve.curves.export import Export, export_config
from acousticurve.curves.fewer import with_fewer_cards
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.thresholds import Thresholds
from acousticurve.fancontrol import link as link_module
from acousticurve.fancontrol import restart, restore, stall, watchdog
from acousticurve.fancontrol.config import read_config
from acousticurve.fancontrol.guards import list_temperatures
from acousticurve.fancontrol.link import recover
from acousticurve.fancontrol.model import (
    FanControlError,
    FansStandStillError,
    StoppedFan,
)
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.limits import FULL_SPEED_C
from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingTest,
    CoolingTestError,
)
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingTestPlan,
    Load,
    less_load,
)
from acousticurve.measure.model import (
    Progress,
    SoundTestError,
    SoundTestPlan,
    Stage,
)
from acousticurve.measure.soundtest import SoundTest
from acousticurve.profile.store import Profile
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
        has_gpu=running.pc.has_gpu,
    )
    return test.run(lambda progress: None, lambda: False)


def test_a_cooling_test_and_its_curves(with_fans: RunningPC) -> None:
    pc = with_fans.pc
    fans = tuple(pc.fans[:2])
    loads: tuple[tuple[Load, ...], ...] = (("cpu",), ("gpu",))
    plan = CoolingTestPlan(fans, loads, (25.0,), everyday_s=10, longest_step_s=200)
    result = cooling_test(with_fans, plan)

    possible = [one for one in loads if one[0] in pc.heats]
    assert result.plan.loads == tuple(possible)
    assert len(result.steps) == len(possible) * (len(fans) + 2)
    slept = [note for note in result.notes if "the GPU was asleep" in note]
    assert bool(slept) == bool(pc.awake)
    # Some of these processors are too warm under a full load for the 8 degrees of room.
    lowered = [note for note in result.notes if ", so the test used " in note]
    unmeasured = [note for note in result.notes if note.endswith("not measured.")]
    assert [*result.notes] == [*slept, *lowered, *unmeasured]
    assert bool(lowered) == bool(less_load(result.load_shares))
    shown = {s for s, v in with_fans.link.read().temperatures.items() if v is not None}
    shown |= {s for s in pc.awake if "/temperature/" in s and s in result.names}
    memory = {s for s in shown if s.startswith("/memory/")}
    assert set(result.limits) == {*pc.guards} | memory
    assert len(unmeasured) == len(pc.guards.keys() - shown)
    assert all(result.limits[module] == 70 - FULL_SPEED_C for module in memory)
    warmest = {s: max(step.temperatures[s] for step in result.steps) for s in shown}
    for load in possible:
        device = pc.heats[load[0]]
        guards = [g for g in result.limits if g in shown and g.startswith(device)]
        assert all(warmest[guard] > 60 for guard in guards)

    names = {fan.identifier: fan.name for fan in with_fans.link.fans()}
    sounds = profile(
        *(replace(sound(FRONT), identifier=fan, name=names[fan]) for fan in fans)
    )
    config = read_config(with_fans.fake.config)
    today = names | {t.identifier: t.name for t in with_fans.link.temperatures()}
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
            after.fake.set_value(guard, result.limits[guard] + FULL_SPEED_C)
        # Too far above a limit, those that may help do as well: design, 9.19.
        helps = any(one.matters or one.times_noticeable >= 0.4 for one in fan.effects)
        most = 100.0 if helps else percent
        assert math.isclose(after.link.read().percent[fan.identifier] or 0, most)
    speeds_stay_without_unused_curves(
        folder, pc.sensors, config, export, sounds, result, today
    )


def with_unused_curves(config: Mapping[str, object], fan: str) -> dict[str, object]:
    """With curves that drive nothing, under names that the new ones would get."""
    section = section_of(config)
    section["FanCurves"] = [
        *objects(section, "FanCurves"),
        graph(f"{fan} from CPU", "/gone/0/temperature/0", "20,70", "90,100"),
        highest(f"{fan} (highest)", f"{fan} from CPU"),
        synced("Nobody's", identifier(objects(section, "Controls")[0])),
    ]
    return {**config, "FanControl": section}


def speeds_stay_without_unused_curves(
    folder: Path,
    shown: Sequence[Sensor],
    own: Mapping[str, object],
    export: Export,
    sounds: Profile,
    result: CoolingResult,
    today: Mapping[str, str],
) -> None:
    """Of every fan, at any temperature, and also when curves are made for a config that
    already is one of the app's."""
    wanted = speeds(folder / "new", export.config, shown)
    assert not missing(export.config, shown)
    earlier: list[tuple[Mapping[str, object], Sequence[str]]] = [
        (with_unused_curves(own, sounds.fans[0].name), ()),
        (export.config, export.sensors),
        (export.config, ()),
    ]
    for number, (config, of_app) in enumerate(earlier):
        made = export_config(build_plan(sounds, result, config), config, today, of_app)
        assert speeds(folder / str(number), made.config, shown) == wanted
        assert curves_of(made.config).keys() == curves_of(export.config).keys()
        assert not missing(made.config, shown)
    plan = build_plan(sounds, result, own)
    fewer = with_fewer_cards(plan)
    never_slower(plan, fewer)
    load = {s: t.predicted_c for t in plan.temperatures for s in t.sensors}
    warm = {**dict.fromkeys(today, 30.0), **{s: c for s, c in load.items() if c}}
    assert any(load.values())
    usual = percents(plan, warm)
    for fan, percent in percents(fewer, warm).items():
        assert percent <= usual[fan] + 1, "as loud as before under full load"
    planned = {fan.identifier for fan in sounds.fans}
    for fan, before_it in speeds(folder / "before", own, shown).items():
        pairs = zip(before_it, wanted[fan], strict=True)
        assert fan in planned or all((new or 0) >= (old or 0) for old, new in pairs)
    before, after = (
        {t.identifier for t in list_temperatures(config, shown) if t.guarded}
        for config in (own, export.config)
    )
    assert after == before, "the next test protects the same"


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
        "The test config is loaded instead of mine.json",
        "Checking your microphone",
        "Cooling your PC",
        "Cooldown of ",
        "Selected fans stopped",
        "Microphone position: ",
        "Front at 20%: 260 RPM; AMD Ryzen 7 7700X Core (Tctl/Tdie) 48.0 °C",
        "Front is finished: hums at 50%",
        "Recording background noise for ",
        " at 40%: left out, it ran at 60%",
        "Restoring your fan settings",
        "The user's config mine.json is loaded again",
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


@pytest.mark.parametrize("why", UNSEEN_CARDS)
def test_no_cooling_test_for_a_card_that_nobody_sees(why: str, tmp_path: Path) -> None:
    pc = UNSEEN_CARDS[why]
    running = RunningPC(pc, tmp_path)
    fans = tuple(pc.fans[:2])
    with pytest.raises(CoolingTestError, match="GPU") as caught:
        cooling_test(running, CoolingTestPlan.quick(fans, everyday_s=10))
    assert (caught.value.ended_by, caught.value.gpu) == ("gpu", why)
    assert caught.value.fans_back and running.fake.loads == []
    # The sound test does not heat the card.
    running.link.begin(fans, 25)
    running.link.end()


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
    with pytest.raises(SoundTestError, match="no longer shows a valid CPU") as ended:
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
    with pytest.raises(SoundTestError, match="got too hot") as ended:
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
    assert [p.message for p in told if p.lost] == ["Your fans may be stopped"]
    assert ended.value.fans_back is (back_after_s < 120)
    if not ended.value.fans_back:
        assert "may be stopped" in str(ended.value)
        clock.now = back_after_s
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
        ("processor", "no longer shows a valid CPU temperature"),
        ("drive", "no longer shows the temperature of the SSD"),
        ("pump", "Some Cooler Pump stopped"),
        ("frozen", "FanControl stopped updating"),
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
        running.fake.answers = fault != "gone" or clock.now >= 30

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


def with_slow_curves(pc: TypicalPC, percent: float = 30.0) -> TypicalPC:
    """Every curve holds a speed at which the fans turn, but do not start."""
    config = json.loads(json.dumps(pc.config))
    processor = next(guard for guard in pc.guards if "cpu/" in guard)
    config["FanControl"]["FanCurves"] = [
        graph(c["Name"], processor, f"0,{percent:g}", f"100,{percent:g}")
        for c in config["FanControl"]["FanCurves"]
    ]
    for one in config["FanControl"]["Controls"]:
        one["Calibration"] = [[0, 0, False], [10, 0, False], [15, 200, False]]
    return replace(pc, config=config, heats={})


def stop_all(running: RunningPC, fans: Sequence[str]) -> None:
    running.link.begin(fans, 100)
    for fan in fans:
        running.link.set_percent(fan, 0)
    assert not any(running.turns(fan) for fan in fans)


type Way = Literal["end", "closed", "helper", "next start", "sign-in"]


@pytest.fixture
def hands(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> Callable[[RunningPC], None]:
    """The other processes find this FanControl, and use this time."""

    def connect(running: RunningPC) -> None:
        def answer() -> FakeFanControl:
            running.fake.current_config()
            return running.fake

        for module in (link_module, watchdog):
            monkeypatch.setattr(module, "connect_rpc", answer)
        monkeypatch.setattr(link_module, "RunKey", FakeStartup)
        for module in (watchdog, restart):
            monkeypatch.setattr(module, "sleep", clock.sleep)
            monkeypatch.setattr(module, "monotonic", clock)

    return connect


def give_back(running: RunningPC, way: Way, work: Path) -> None:
    state = restore.state_path(work)
    match way:
        case "end":
            running.link.end()
        case "closed":
            # FanControl was closed, and is started again while the app goes on trying.
            running.link.end()
        case "helper":
            watchdog.watch(state, lambda: True, running.fake, FakeStartup())
        case "next start":
            assert recover(work)
        case "sign-in":
            restart.restore(state, link_module.connect_rpc, FakeStartup())


CAN_STAND = [
    pc
    for pc in WITH_FANS
    if any(fan in pc.signals and "/gpu-" not in fan for fan in pc.fans)
]


@pytest.mark.parametrize("way", ["end", "closed", "helper", "next start", "sign-in"])
@pytest.mark.parametrize("pc", CAN_STAND, ids=named)
def test_fans_that_stood_still_turn_again_at_a_slow_speed(
    pc: TypicalPC,
    way: Way,
    clock: Clock,
    tmp_path: Path,
    hands: Callable[[RunningPC], None],
) -> None:
    running = RunningPC(with_slow_curves(pc), tmp_path)
    hands(running)
    fans = [f for f in pc.fans if "/gpu-" not in f and f in pc.signals]
    stop_all(running, fans)
    if way == "closed":
        began, running.fake.answers = clock.now, False

        def start_fancontrol() -> None:
            running.fake.answers = clock.now >= began + 50

        clock.on_sleep = start_fancontrol
    give_back(running, way, tmp_path / "work")
    assert running.fake.current_config() == running.fake.config
    assert running.fake.values(fans) == dict.fromkeys(fans, 30)
    assert all(running.turns(fan) for fan in fans)
    assert running.fake.loads[1:] == [running.fake.config], "at the first try"
    assert list((tmp_path / "work").iterdir()) == []


@pytest.mark.parametrize("way", ["closed", "next start", "sign-in"])
def test_a_fancontrol_that_is_gone_starts_with_the_fans_at_full_speed(
    way: Way, clock: Clock, tmp_path: Path, hands: Callable[[RunningPC], None]
) -> None:
    """Before anything waits, as nobody knows who starts it and when."""
    running = RunningPC(with_slow_curves(TYPICAL_PCS[0]), tmp_path)
    hands(running)
    fans = running.pc.fans[:2]
    stop_all(running, fans)
    began, running.fake.answers = clock.now, False
    seen: list[float] = []

    def look() -> None:
        running.fake.answers = True
        if not seen:
            seen.append(clock.now)
            assert running.fake.values(fans) == dict.fromkeys(fans, 100)
        running.fake.answers = False
        clock.now += 60  # and it does not come back for long

    clock.on_sleep = look
    with suppress(FanControlError):
        give_back(running, way, tmp_path / "work")
    if way == "next start":
        look()
    assert seen and seen[0] - began <= (30 if way == "sign-in" else 1)


@pytest.fixture
def stuck(tmp_path: Path, hands: Callable[[RunningPC], None]) -> RunningPC:
    """Three fans stand still in a test, and the first will not start again."""
    running = RunningPC(with_slow_curves(TYPICAL_PCS[0]), tmp_path)
    hands(running)
    stop_all(running, running.pc.fans[:3])
    running.blocked = {running.pc.fans[0]}
    return running


FIRST = (
    "Front does not spin, although FanControl is telling it to. Briefly set it to 100%"
)


def test_a_fan_that_does_not_start_gets_a_second_try_and_is_named(
    stuck: RunningPC, tmp_path: Path
) -> None:
    fake = stuck.fake
    with pytest.raises(FansStandStillError, match=FIRST):
        stuck.link.end()
    test_config = fake.loads[0]
    assert fake.loads == [test_config, fake.config, test_config, fake.config]
    assert list((tmp_path / "work").iterdir()) == []
    stuck.link.end()
    assert len(fake.loads) == 4, "nothing is left to give back"
    stuck.blocked.clear()
    stuck.link.begin(stuck.pc.fans[:3], 100)


def test_a_fan_that_starts_at_the_second_try_is_back(stuck: RunningPC) -> None:
    fake = stuck.fake
    on_look = fake.on_look

    def look(percents: Mapping[str, float | None]) -> None:
        if len(fake.loads) == 3:
            stuck.blocked.clear()
        on_look(percents)

    fake.on_look = look
    stuck.link.end()
    assert len(fake.loads) == 4 and stuck.turns(stuck.pc.fans[0])


@pytest.mark.parametrize("way", ["helper", "sign-in"])
def test_what_nobody_was_told_is_told_at_the_next_start(
    stuck: RunningPC, way: Way, tmp_path: Path
) -> None:
    give_back(stuck, way, tmp_path / "work")
    assert stuck.fake.current_config() == stuck.fake.config
    with pytest.raises(FansStandStillError, match=FIRST):
        recover(tmp_path / "work")
    assert not recover(tmp_path / "work")


@pytest.mark.parametrize("percent", [0, 9])
def test_a_fan_that_its_own_curve_stops_is_back(percent: float, tmp_path: Path) -> None:
    pc = with_slow_curves(TYPICAL_PCS[0])
    running = RunningPC(pc, tmp_path)
    config = json.loads(json.dumps(pc.config))
    for one in config["FanControl"]["Controls"]:
        one["Calibration"] = [[0, 0, False], [10, 0, False], [15, 300, False]]
    for one in config["FanControl"]["FanCurves"]:
        one["Points"] = [f"0,{percent}", f"100,{percent}"]
    running.fake.config.write_text(json.dumps(config), encoding="utf-8")
    fans = pc.fans[:2]
    for fan in fans:  # they turn when the test begins, and come to rest later
        running.fake.set_value(fan.replace("/control/", "/fan/"), 300.0)
    running.link.begin(fans, 0)
    running.link.end()
    assert not any(running.turns(fan) for fan in fans)
    assert len(running.fake.loads) == 2


def never_calibrated(running: RunningPC, percent: float) -> None:
    config = json.loads(running.fake.config.read_text(encoding="utf-8-sig"))
    for one in config["FanControl"]["Controls"]:
        one["Calibration"] = []
        one["SelectedOffset"] = one["MinimumPercent"] = 0
    for one in config["FanControl"]["FanCurves"]:
        one["Points"] = [f"0,{percent}", f"100,{percent}"]
    running.fake.config.write_text(json.dumps(config), encoding="utf-8")


def left_to_the_bios(running: RunningPC) -> None:
    config = json.loads(running.fake.config.read_text(encoding="utf-8-sig"))
    first = running.pc.fans[0]
    for one in config["FanControl"]["Controls"]:
        if one["Identifier"] == first:
            one["Enable"], one["SelectedFanCurve"] = False, None
    running.fake.config.write_text(json.dumps(config), encoding="utf-8")
    turn = running.fake.on_look

    def look(percents: Mapping[str, float | None]) -> None:
        turn(percents)
        if len(running.fake.loads) > 1:
            running.fake.set_value(first.replace("/control/", "/fan/"), 0.0)

    running.fake.on_look = look


TOO_SLOW = (
    "Front is not spinning. FanControl sets it to 9%, which may be too slow for this "
    "fan. Calibrate it in FanControl to find its lowest speed."
)
NOT_CONTROLLED = (
    "Front is not spinning. FanControl does not control it, so the motherboard or the "
    "GPU decides when it runs. Check it again when the PC is warm."
)


@pytest.mark.parametrize(
    ("way", "message"), [("curve", TOO_SLOW), ("BIOS", NOT_CONTROLLED)]
)
def test_a_fan_that_may_be_resting_is_called_that(
    way: str, message: str, tmp_path: Path
) -> None:
    """Without a curve, or slower than before and never calibrated, nothing tells if it
    should turn."""
    running = RunningPC(with_slow_curves(TYPICAL_PCS[0]), tmp_path)
    first = running.pc.fans[0]
    never_calibrated(running, 30)
    if way == "BIOS":
        left_to_the_bios(running)
    running.link.begin([first], 0)
    if way == "curve":  # the PC has cooled down meanwhile
        never_calibrated(running, 9)
    with pytest.raises(FansStandStillError) as told:
        running.link.end()
    assert str(told.value) == message
    assert len(running.fake.loads) == 2, "no second try"


def test_a_fan_that_turned_at_this_speed_before_the_test_has_to_turn_again(
    tmp_path: Path,
) -> None:
    """Also one that was never calibrated: FanControl shows what it sets."""
    running = RunningPC(with_slow_curves(TYPICAL_PCS[0]), tmp_path)
    never_calibrated(running, 35)
    first = running.pc.fans[0]
    running.fake.set_value(first, 35.0)
    running.fake.set_value(first.replace("/control/", "/fan/"), 500.0)
    stop_all(running, [first])
    running.blocked = {first}
    with pytest.raises(FansStandStillError, match=FIRST):
        running.link.end()
    assert len(running.fake.loads) == 4, "with a second try"


@pytest.mark.parametrize("before", [70, 90])
def test_a_fan_that_is_asked_for_much_is_not_resting(
    before: float, tmp_path: Path
) -> None:
    """Also if the PC has cooled down meanwhile."""
    running = RunningPC(with_slow_curves(TYPICAL_PCS[0]), tmp_path)
    never_calibrated(running, before)
    stop_all(running, running.pc.fans[:2])
    never_calibrated(running, 70)
    running.blocked = {running.pc.fans[0]}
    with pytest.raises(FansStandStillError, match=FIRST):
        running.link.end()
    assert len(running.fake.loads) == 4


def test_both_kinds_of_standing_fans_are_named() -> None:
    unsure = [StoppedFan("Left", 9), StoppedFan("Rear", None)]
    told = str(FansStandStillError(["Front"], unsure))
    assert told.startswith("Front does not spin, although FanControl is telling it to.")
    assert "Left is not spinning. FanControl sets it to 9%" in told
    assert "Rear is not spinning. FanControl does not control it" in told


@pytest.mark.parametrize("blocked", [True, False])
def test_another_config_chosen_meanwhile_stays_but_its_fans_are_looked_at(
    stuck: RunningPC, blocked: bool, tmp_path: Path
) -> None:
    other = tmp_path / "theirs" / "other.json"
    config = with_slow_curves(TYPICAL_PCS[0], 30 if blocked else 50).config
    other.write_text(json.dumps(config), encoding="utf-8")
    if not blocked:
        stuck.blocked.clear()
    stuck.fake.load_config(other)
    loads = len(stuck.fake.loads)
    if blocked:
        with pytest.raises(FansStandStillError, match="Front, .* do not spin"):
            stuck.link.end()
    else:
        stuck.link.end()
    assert len(stuck.fake.loads) == loads
    assert stuck.fake.current_config() == other


def test_fans_without_a_speed_signal_get_the_whole_time_to_start(
    clock: Clock, tmp_path: Path
) -> None:
    (pc,) = [pc for pc in TYPICAL_PCS if "no rpm" in pc.name]
    running = RunningPC(with_slow_curves(pc), tmp_path)
    stop_all(running, pc.fans)
    began = clock.now
    clock.on_sleep = lambda: running.fake.on_look(running.fake.values(pc.fans))
    running.link.end()
    assert 3 <= clock.now - began < 5, "and nobody can look at them afterwards"
    assert all(running.turns(fan) for fan in pc.fans)


HUB = Sensor("/usb/hub/fan/3", "Rpm", "Fan 4", "Some Hub", 700.0)


@pytest.mark.parametrize("ticked", [1, 2])
def test_a_fan_that_the_board_stops_by_itself_ends_no_test(
    ticked: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pc = replace(TYPICAL_PCS[0], heats={})
    running = RunningPC(pc, tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)
    front, _, rear = pc.fans[:3]
    fans = (front, *pc.fans[3 : 2 + ticked])
    looked: list[str] = []

    def look(progress: Progress) -> None:
        if progress.percent == 50:
            running.board_stops = {rear}
        if progress.message.startswith("Rear has stopped"):
            looked.append(progress.detail)

    test = SoundTest(
        running.link,
        running,
        SoundTestPlan(fans, percents=(30, 40, 50, 60, 70, 80)),
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    profile = test.run(look, Event()).profile
    assert [len(fan.steps) for fan in profile.fans] == [6] * len(fans)
    assert len(looked) == 1 and "full speed" in looked[0]
    (note,) = [n for fan in profile.fans for n in fan.notes if "Rear" in n]
    assert note == (
        "Rear stopped for a while, even when the selected fans ran at full speed. "
        "You did not select it, so the test continued without monitoring it"
    )


def test_a_fan_that_the_board_stops_by_itself_ends_no_cooling_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pc = TYPICAL_PCS[0]
    running = RunningPC(pc, tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)

    def look(progress: CoolingProgress) -> None:
        if progress.stage == "step":
            running.board_stops = {pc.fans[2]}

    plan = CoolingTestPlan((pc.fans[0],), (("cpu",),), (25.0, 50.0), everyday_s=0)
    test = CoolingTest(
        running.link, running, plan, {}, running.clock, running.sleep, FakeMeter(None)
    )
    result = test.run(look, lambda: False)
    assert len(result.steps) == 4
    assert [n for n in result.notes if "Rear stopped" in n]


def test_a_fan_on_a_ticked_fans_connector_ends_the_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pc = replace(TYPICAL_PCS[0], heats={})
    running = RunningPC(pc, tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)
    front, _, rear = pc.fans[:3]
    running.along = {rear: front}
    test = SoundTest(
        running.link,
        running,
        SoundTestPlan((front,)),
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    with pytest.raises(
        SoundTestError, match="Rear stopped.*seems to be linked"
    ) as ended:
        test.run(lambda progress: None, Event())
    assert running.now < 120
    assert ended.value.fans_back


@pytest.mark.parametrize(
    ("share", "ends"),
    [(1.0, False), (0.95, True), (0.6, True)],
    ids=["the same speed", "almost", "another"],
)
def test_a_speed_that_nothing_in_fancontrol_drives_is_watched_too(
    share: float, ends: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Some boards show a fan twice, through two of their chips. Nothing tells that from
    a second, equal fan on the same connector, so a note says so."""
    pc = replace(TYPICAL_PCS[0], heats={})
    running = RunningPC(pc, tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)
    running.fake.add(HUB)
    running.sensors_along = {HUB.identifier: (pc.fans[0], share)}
    test = SoundTest(
        running.link,
        running,
        SoundTestPlan(tuple(pc.fans[:2]), percents=(30, 40, 50, 60, 70, 80)),
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    if ends:
        with pytest.raises(SoundTestError, match="Some Hub Fan 4 stopped"):
            test.run(lambda progress: None, Event())
        return
    profile = test.run(lambda progress: None, Event()).profile
    assert [len(fan.steps) for fan in profile.fans] == [6, 6]
    (note,) = [n for fan in profile.fans for n in fan.notes if "Hub" in n]
    assert note == (
        "Some Hub Fan 4 was not selected, but its speed changed together with a "
        "selected fan. FanControl may be showing the same fan twice, or the two "
        "fans are linked"
    )


@pytest.mark.parametrize("air_cooled", [True, False])
def test_the_answer_about_water_decides_about_a_cpu_fan_that_rests(
    air_cooled: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pc = replace(TYPICAL_PCS[0], heats={})
    running = RunningPC(pc, tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)
    front, cpu = pc.fans[:2]

    def look(progress: Progress) -> None:
        if progress.percent == 50:
            running.board_stops = {cpu}

    plan = SoundTestPlan((front,), percents=(30, 40, 50, 60, 70), air_cooled=air_cooled)
    test = SoundTest(
        running.link,
        running,
        plan,
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    if not air_cooled:
        with pytest.raises(SoundTestError, match="CPU Fan stopped"):
            test.run(look, Event())
        return
    (fan,) = test.run(look, Event()).profile.fans
    assert len(fan.steps) == 5
    assert [n for n in fan.notes if n.startswith("CPU Fan stopped for a while")]


@pytest.mark.parametrize("along", [False, True])
def test_sensors_with_other_numbers_than_their_fans_end_no_good_test(
    along: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nobody paired them. Full speed at the start shows whose sensor is whose."""
    pc = replace(TYPICAL_PCS[0], heats={})
    config = json.loads(json.dumps(pc.config))
    for one in config["FanControl"]["Controls"]:
        one["PairedFanSensor"] = None
    running = RunningPC(replace(pc, config=config), tmp_path)
    monkeypatch.setattr(stall, "monotonic", running.clock)
    front, _, rear = pc.fans[:3]
    if along:
        running.along = {rear: front}
    one, other = (fan.replace("/control/", "/fan/") for fan in (front, rear))
    turn = running.fake.on_look

    def crossed(percents: Mapping[str, float | None]) -> None:
        turn(percents)
        speeds = running.fake.known(one), running.fake.known(other)
        running.fake.set_value(one, speeds[1])
        running.fake.set_value(other, speeds[0])

    running.fake.on_look = crossed
    test = SoundTest(
        running.link,
        running,
        SoundTestPlan((front,), percents=(30, 40, 50, 60, 70)),
        Thresholds(),
        running.clock,
        running.sleep,
        FakeMeter(None),
    )
    if along:
        with pytest.raises(SoundTestError, match="stopped.*pair that fan"):
            test.run(lambda progress: None, Event())
        return
    (fan,) = test.run(lambda progress: None, Event()).profile.fans
    assert len(fan.steps) == 5
    (note,) = [n for n in fan.notes if "not selected" in n]
    assert note.startswith("Rear was not selected, but its speed changed")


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
    assert result.limits[module] == 70 - FULL_SPEED_C
    assert began and began[0] >= 90


def test_a_laptop_has_nothing_to_test(tmp_path: Path) -> None:
    (pc,) = [pc for pc in TYPICAL_PCS if not pc.fans]
    laptop = RunningPC(pc, tmp_path)
    with pytest.raises(FanControlError, match="Select the fans"):
        laptop.link.begin([], 25)
    with pytest.raises(CoolingTestError, match="at least one fan"):
        cooling_test(laptop, CoolingTestPlan(()))
