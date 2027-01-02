"""What the window gets from the real cooling test and curves, on a fake FanControl."""

import ctypes
import json
import os
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest
from cooling_results import CHECKED, HALF, NOTHING
from fake_fancontrol import Clock, FakeStartup
from running_pc import RunningPC
from test_curves_samples import FRONT, profile, sound
from typical_pcs import TYPICAL_PCS

from acousticurve.analysis import StepResult
from acousticurve.curves.builder import build_plan
from acousticurve.curves.config import (
    as_object,
    objects,
    section_of,
)
from acousticurve.curves.export import about_cards
from acousticurve.curves.plan import CurveError
from acousticurve.fancontrol import restore
from acousticurve.fancontrol.config import read_config
from acousticurve.fancontrol.model import FanControlError
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    Load,
    TemperatureLog,
)
from acousticurve.measure.cooling_store import load_cooling, save_cooling
from acousticurve.ui import desktop, real_cooling
from acousticurve.ui.cooling_results import spins_from
from acousticurve.ui.own_config import OWN_CONFIGS, OwnConfigs
from acousticurve.ui.services import CoolingSetup, GpuFound, InUse, SavedCurves

GONE = "/gone"


@pytest.fixture
def pc(tmp_path: Path) -> RunningPC:
    return RunningPC(TYPICAL_PCS[0], tmp_path / "pc")


def measured(pc: RunningPC, *, gone: bool = False) -> CoolingResult:
    """One fan, which cools the CPU by 10 degrees, and a drive that no load heats.
    gone: also a temperature that was never shown."""
    fan = pc.pc.fans[0]
    names = {t.identifier: t.name for t in pc.link.temperatures()}
    processor = next(t for t in pc.link.temperatures() if "cpu" in t.identifier)
    known = processor.identifier
    drive = drive_of(pc)
    loads: tuple[tuple[Load, ...], ...] = (("cpu", "gpu", "ram"),)
    steps = [
        CoolingStep(loads[0], {fan: p}, {known: c, drive: 40.0}, settled=True)
        for p, c in ((100.0, 60.0), (50.0, 64.0), (25.0, 70.0))
    ]
    plan = CoolingTestPlan((fan,), loads, (50.0, 25.0), everyday_s=0)
    return CoolingResult(
        plan,
        {fan: name_of(pc, fan)},
        {**names, GONE: "VRM"} if gone else names,
        {known: 85.0, drive: 70.0} | ({GONE: 80.0} if gone else {}),
        steps,
        NOTHING,
        (TemperatureLog(1.0, {known: np.linspace(40, 60, 60)}),),
        has_gpu=False,
    )


def drive_of(pc: RunningPC) -> str:
    return next(t.identifier for t in pc.link.temperatures() if "nvme" in t.identifier)


def name_of(pc: RunningPC, fan: str) -> str:
    return next(f.name for f in pc.link.fans() if f.identifier == fan)


def test_a_part_without_a_temperature_or_a_load_is_told(pc: RunningPC) -> None:
    fan = pc.pc.fans[0]
    known = replace(sound(FRONT), identifier=fan, name=name_of(pc, fan))
    config = read_config(pc.link.user_config())
    plan = build_plan(profile(known), measured(pc, gone=True), config)
    proposed = real_cooling.propose(plan, config, pc.link, config)
    heat = {one.name: (one.celsius is None, one.heated) for one in proposed.expected}
    assert heat["CPU"] == (False, True)
    assert heat["SSD"] == (False, False)
    assert heat["VRM"][0], "it was never measured"
    (curve,) = proposed.fans
    assert (curve.name, curve.part, curve.limit_c) == (name_of(pc, fan), "CPU", 85)
    assert curve.now, "the user's own curve is drawn too"
    assert proposed.plan is plan and proposed.config == config


def test_curves_are_not_saved_over_a_config_that_changed(
    pc: RunningPC, tmp_path: Path
) -> None:
    services = real_cooling.real_cooling(
        tmp_path, tmp_path / "work", pc.link.user_config
    )
    fan = pc.pc.fans[0]
    known = replace(sound(FRONT), identifier=fan, name=name_of(pc, fan))
    proposed = services.propose_curves(pc.link, profile(known), measured(pc))
    own = pc.link.user_config()
    before = own.read_bytes()
    content = json.loads(before.decode("utf-8-sig"))
    own.write_text(json.dumps({**content, "New": 1}), encoding="utf-8-sig")
    with pytest.raises(CurveError, match="has changed since"):
        services.save_curves(pc.link, proposed, "", "")
    assert [*own.parent.glob("AcoustiCurve*")] == []

    own.write_bytes(before)
    saved = services.save_curves(pc.link, proposed, "", "")
    assert saved.path.parent == own.parent and saved.before == own.stem
    assert own.read_bytes() == before


def write_config(path: Path, change: Callable[[dict[str, object]], object]) -> None:
    config: dict[str, object] = json.loads(path.read_text(encoding="utf-8-sig"))
    change(config)
    path.write_text(json.dumps(config), encoding="utf-8-sig")


def add_unused(config: dict[str, object]) -> None:
    section = section_of(config)
    section["FanCurves"] = [
        *objects(section, "FanCurves"),
        {"Name": "Old", "CommandMode": 0, "Percent": 30},
        {"Name": "Older", "SelectedFanCurves": [{"Name": "Old"}]},
    ]
    config["FanControl"] = section


def hide_all(config: dict[str, object]) -> None:
    """As people do with the cards in FanControl."""
    section = section_of(config)
    for key in ("Controls", "FanCurves", "CustomSensors"):
        section[key] = [{**one, "IsHidden": True} for one in objects(section, key)]
    window = {**as_object(config["MainWindow"]), "ShowHiddenCards": True}
    config |= {"FanControl": section, "MainWindow": window}


def test_it_says_what_is_left_out_and_what_is_hidden(
    pc: RunningPC, tmp_path: Path
) -> None:
    services = real_cooling.real_cooling(
        tmp_path, tmp_path / "work", pc.link.user_config
    )
    own = pc.link.user_config()
    write_config(own, add_unused)
    fan = pc.pc.fans[0]
    known = replace(sound(FRONT), identifier=fan, name=name_of(pc, fan))
    proposed = services.propose_curves(pc.link, profile(known), measured(pc))
    write_config(own, hide_all)
    before = own.read_bytes()
    saved = services.save_curves(pc.link, proposed, "", "")
    assert own.read_bytes() == before
    left_out, hidden = saved.notes[-2:]
    assert left_out.startswith("The new config leaves out ")
    assert " that no running fan needs. " in left_out and f'"{own.stem}"' in left_out
    assert '"Show hidden cards"' in hidden
    made = section_of(read_config(saved.path))
    names = {curve["Name"] for curve in objects(made, "FanCurves")}
    assert names.isdisjoint({"Old", "Older"})
    configs = OwnConfigs(tmp_path / OWN_CONFIGS)
    write_config(saved.path, hide_all)
    assert configs.is_changed(saved.path) is False


@pytest.mark.parametrize(
    ("curves", "sensors", "words"),
    [
        (0, 0, ""),
        (1, 0, "1 curve that no running fan needs. It is still"),
        (2, 0, "2 curves that no running fan needs. They are still"),
        (0, 1, "1 sensor that no running fan needs. It is still"),
        (1, 2, "1 curve and 2 sensors that no running fan needs. They are still"),
    ],
)
def test_it_counts_what_is_left_out(curves: int, sensors: int, words: str) -> None:
    notes = about_cards(curves, sensors, "Mine", hides=False)
    assert " ".join(notes) == (
        f'The new config leaves out {words} in "Mine".' if words else ""
    )


def change_a_point(path: Path) -> None:
    """Of the curve that a tested fan got."""
    config = json.loads(path.read_text(encoding="utf-8"))
    curves = [c for c in config["FanControl"]["FanCurves"] if c.get("Points")]
    for curve in curves:
        degrees, _ = curve["Points"][-1].split(",")
        curve["Points"][-1] = f"{degrees},20"
    path.write_text(json.dumps(config), encoding="utf-8")


def test_going_back_loads_the_config_that_the_curves_were_made_for(
    pc: RunningPC, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    monkeypatch.setattr(real_cooling, "connect_rpc", lambda: pc.fake)
    services = real_cooling.real_cooling(
        tmp_path, tmp_path / "work", pc.link.user_config
    )
    own = pc.link.user_config()
    with pytest.raises(FanControlError, match="not using new curves"):
        services.use_own_config(pc.link, own.stem)
    fan = pc.pc.fans[0]
    known = replace(sound(FRONT), identifier=fan, name=name_of(pc, fan))
    proposed = services.propose_curves(pc.link, profile(known), measured(pc))
    saved = services.save_curves(pc.link, proposed, "", "")
    services.use_curves(pc.link, saved)
    assert pc.link.user_config() == saved.path
    configs = OwnConfigs(tmp_path / OWN_CONFIGS)
    assert configs.is_changed(saved.path) is False
    change_a_point(saved.path)
    assert configs.is_changed(saved.path) is True
    with pytest.raises(FanControlError, match='made for "Another"'):
        services.use_own_config(pc.link, "Another")
    assert pc.link.user_config() == saved.path
    services.use_own_config(pc.link, own.stem)
    assert pc.link.user_config() == own


def test_new_curves_know_of_a_damaged_list_of_configs(
    pc: RunningPC, tmp_path: Path
) -> None:
    fan = pc.pc.fans[0]
    known = replace(sound(FRONT), identifier=fan, name=name_of(pc, fan))
    for content, is_damaged in (("{}", False), ("{", True)):
        (tmp_path / OWN_CONFIGS).write_text(content, encoding="utf-8")
        services = real_cooling.real_cooling(
            tmp_path, tmp_path / "work", pc.link.user_config
        )
        proposed = services.propose_curves(pc.link, profile(known), measured(pc))
        assert proposed.list_is_damaged is is_damaged


def test_it_says_which_config_is_in_use_and_what_was_there_before(
    pc: RunningPC, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    monkeypatch.setattr(real_cooling, "connect_rpc", lambda: pc.fake)
    services = real_cooling.real_cooling(
        tmp_path, tmp_path / "work", pc.link.user_config
    )
    own = pc.link.user_config()
    assert services.in_use(pc.link) == InUse(own, own.stem, ours=False)
    fan = pc.pc.fans[0]
    known = replace(sound(FRONT), identifier=fan, name=name_of(pc, fan))
    proposed = services.propose_curves(pc.link, profile(known), measured(pc))
    saved = services.save_curves(pc.link, proposed, "Results.json", "Cooling.json")
    services.use_curves(pc.link, saved)
    in_use = InUse(saved.path, own.stem, ours=True, fans=(fan,))
    assert services.in_use(pc.link) == in_use, "its curve is another one"
    tested = replace(
        measured(pc),
        plan=CoolingTestPlan.quick((fan, "another")),
        measured="2026-12-28T20:00",
    )
    save_cooling(tested, tmp_path / "Cooling.json")
    assert services.in_use(pc.link).fans == (fan, "another")


def test_fancontrol_starts_with_the_curves_that_the_app_loaded(
    pc: RunningPC, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    monkeypatch.setattr(real_cooling, "connect_rpc", lambda: pc.fake)
    monkeypatch.setattr(real_cooling, "RunKey", FakeStartup)
    services = real_cooling.real_cooling(
        tmp_path, tmp_path / "work", pc.link.user_config
    )
    own = pc.link.user_config()
    fan = pc.pc.fans[0]
    known = replace(sound(FRONT), identifier=fan, name=name_of(pc, fan))
    proposed = services.propose_curves(pc.link, profile(known), measured(pc))
    saved = services.save_curves(pc.link, proposed, "", "")
    # Another program has FanControl's file open, which then notes nothing.
    pc.fake.held = 1
    services.use_curves(pc.link, saved)
    assert pc.link.user_config() == pc.fake.remembered_config() == saved.path
    pc.fake.held = 1
    services.use_own_config(pc.link, own.stem)
    assert pc.link.user_config() == pc.fake.remembered_config() == own


def test_a_config_that_fancontrol_does_not_load_is_told(
    pc: RunningPC, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    monkeypatch.setattr(real_cooling, "connect_rpc", lambda: pc.fake)
    pc.fake.load_is_lost = True
    services = real_cooling.real_cooling(tmp_path, tmp_path, pc.link.user_config)
    path = pc.fake.config.with_name("AcoustiCurve quiet.json")
    path.write_text("{}", encoding="utf-8")
    saved = SavedCurves("AcoustiCurve quiet", path, "Mine", ())
    with pytest.raises(FanControlError, match="Load it in FanControl yourself"):
        services.use_curves(pc.link, saved)


def test_results_are_kept_by_day_and_the_latest_is_loaded(
    pc: RunningPC, tmp_path: Path
) -> None:
    services = real_cooling.real_cooling(tmp_path, tmp_path, pc.link.user_config)
    assert services.load_latest() is None
    first = services.save(HALF, None)
    assert first.name.startswith("Cooling ") and first.parent == tmp_path
    assert services.save(HALF, first) == first, "one test has one file"
    second = services.save(CHECKED, None)
    assert second != first
    os.utime(first, (1_000_000, 1_000_000))
    (tmp_path / "Cooling broken.json").write_text("{", encoding="utf-8")
    latest = services.load_latest()
    assert latest is not None and latest.path == second
    assert latest.result.checked == CHECKED.checked
    assert latest.measured == date.today()


def test_two_results_of_one_second_have_their_own_times(tmp_path: Path) -> None:
    """Else it depends on the drive which of them is the latest."""
    services = real_cooling.real_cooling(tmp_path, tmp_path, lambda: tmp_path / "x")
    times = [load_cooling(services.save(CHECKED, None)).measured for _ in range(6)]
    assert len({*times}) == 6 and times == sorted(times)


@pytest.mark.parametrize(
    ("answers", "line", "battery"),
    [(1, 0, True), (1, 1, False), (1, 255, False), (0, 0, False)],
)
def test_a_battery_is_only_told_when_windows_is_sure(
    answers: int, line: int, battery: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    def status(place: ctypes.Array[ctypes.c_ubyte]) -> int:
        place[0] = line
        return answers

    def as_it_is(place: object) -> object:
        return place

    kernel32 = SimpleNamespace(GetSystemPowerStatus=status)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "byref", as_it_is)
    monkeypatch.setattr(
        ctypes, "windll", SimpleNamespace(kernel32=kernel32), raising=False
    )
    assert desktop.on_battery() == battery


def step(percent: float, rpm: float | None, *, masked: bool = False) -> StepResult:
    return StepResult(percent, rpm, 30.0, 0.5, masked, True, [], [])


@pytest.mark.parametrize(
    ("steps", "known"),
    [
        ([step(20, 0), step(30, 400), step(100, 900)], {"a": 30.0}),
        ([step(20, 0), step(30, 400, masked=True), step(100, 900)], {"a": 30.0}),
        # The room hides it at 40%, so what was heard at 20% was not the fan.
        (
            [step(20, None), step(40, None, masked=True), step(60, None)],
            {"a": 60.0},
        ),
        ([step(20, None, masked=True), step(100, None, masked=True)], {}),
        ([step(20, 0), step(100, 0)], {}),
    ],
)
def test_the_slowest_speed_at_which_a_fan_surely_spins(
    steps: list[StepResult], known: dict[str, float]
) -> None:
    fan = replace(sound(FRONT), identifier="a", steps=steps)
    assert spins_from(profile(fan)) == known


def test_a_fan_without_an_identifier_is_left_out() -> None:
    assert spins_from(profile(replace(sound(FRONT), identifier=None))) == {}


def test_the_test_is_told_from_which_speed_each_fan_spins(
    pc: RunningPC, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: dict[str, object] = {}

    def make(*positional: object, **named: object) -> None:
        given.update(named)

    monkeypatch.setattr(real_cooling, "CoolingTest", make)
    services = real_cooling.real_cooling(tmp_path, tmp_path, pc.link.user_config)
    fan = replace(sound(FRONT), identifier="a", steps=[step(25, 0), step(35, 420)])
    plan = CoolingTestPlan.quick(("a",))
    services.prepare_test(pc.link, CoolingSetup(plan, {}, profile(fan)))
    assert given["spins_from"] == {"a": 35.0}


@pytest.mark.parametrize("separate", [True, False, None])
def test_the_gpu_is_only_tried_in_the_app_where_windows_lists_one(
    pc: RunningPC,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    separate: bool | None,
) -> None:
    """A broken driver could take the app with it."""
    tried: list[bool] = []

    def runs() -> bool:
        tried.append(True)
        return True

    monkeypatch.setattr(real_cooling, "has_separate_gpu", lambda: separate)
    monkeypatch.setattr(real_cooling, "has_graphics_card", runs)
    services = real_cooling.real_cooling(tmp_path, tmp_path, pc.link.user_config)
    found = services.look_for_gpu()
    assert found == GpuFound(separate, runs_load=separate is True)
    assert bool(tried) == (separate is True)


def test_a_graphics_driver_that_hangs_ends_the_look_all_the_same(
    pc: RunningPC, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else no curves could be saved, and no cooling test could start."""
    over = Event()

    def hangs() -> bool:
        return over.wait(20)

    monkeypatch.setattr(real_cooling, "has_separate_gpu", lambda: True)
    monkeypatch.setattr(real_cooling, "has_graphics_card", hangs)
    monkeypatch.setattr(real_cooling, "_LONGEST_TRY_S", 0.05)
    services = real_cooling.real_cooling(tmp_path, tmp_path, pc.link.user_config)
    began = time.monotonic()
    found = services.look_for_gpu()
    over.set()
    assert found == GpuFound(separate=True, runs_load=False)
    assert time.monotonic() - began < 10


def test_what_goes_wrong_with_a_graphics_driver_is_not_lost(
    pc: RunningPC, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def breaks() -> bool:
        raise ZeroDivisionError("odd")

    monkeypatch.setattr(real_cooling, "has_separate_gpu", lambda: True)
    monkeypatch.setattr(real_cooling, "has_graphics_card", breaks)
    services = real_cooling.real_cooling(tmp_path, tmp_path, pc.link.user_config)
    assert services.look_for_gpu() == GpuFound(separate=True, runs_load=False)
