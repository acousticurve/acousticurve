"""The window with the real cooling test, the real curves and the wiring of the app, on
a typical PC that is simulated."""

import json
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import override

import pytest
import running_pc
from cooling_pc import FakeMeter
from exported import sensors_of
from fake_fancontrol import Clock
from fake_link import nobody_checks
from running_pc import RunningPC
from test_curves_samples import FRONT, profile, sound
from typical_pcs import TYPICAL_PCS, UNSEEN_CARDS, TypicalPC

from acousticurve.analysis import FanResult
from acousticurve.fancontrol import restore, stall
from acousticurve.fancontrol.config import read_config
from acousticurve.measure.cooling import (
    CoolingProgress,
    CoolingStage,
    CoolingTest,
    MakeCheck,
)
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.measure.cooling_store import load_cooling
from acousticurve.measure.drift import Drift
from acousticurve.measure.model import SoundTestResult
from acousticurve.sensors.recorder import Recorder
from acousticurve.settings import Settings, save_settings
from acousticurve.ui import real_cooling
from acousticurve.ui.demo_library import DemoLibrary
from acousticurve.ui.own_config import OWN_CONFIGS, OwnConfigs
from acousticurve.ui.pages import CurvesPage, Next
from acousticurve.ui.services import SavedResult, Services
from acousticurve.ui.session import Session


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    monkeypatch.setattr(stall, "monotonic", clock)
    return clock


def shows_rpm(pc: TypicalPC, fan: str) -> bool:
    sensor = fan.replace("/control/", "/fan/")
    return any(s.identifier == sensor and s.value is not None for s in pc.sensors)


def heard(pc: TypicalPC, result: FanResult, fan: str) -> FanResult:
    """With the RPM that this fan of the PC has."""
    full = running_pc._full_rpm([*pc.fans].index(fan)) if shows_rpm(pc, fan) else None
    steps = [
        replace(step, rpm=None if full is None else full * step.percent / 100)
        for step in result.steps
    ]
    return replace(result, identifier=fan, steps=steps)


class Window:
    def __init__(
        self,
        folder: Path,
        monkeypatch: pytest.MonkeyPatch,
        typical: TypicalPC = TYPICAL_PCS[0],
    ) -> None:
        self.pc = pc = RunningPC(typical, folder / "pc")
        self.folder = folder
        self.told: list[CoolingProgress] = []
        self.at: dict[CoolingStage, Callable[[], None]] = {}
        """What happens when the test first gets to a stage."""
        self._ahead_s = 0.0
        window = self

        class Watched(CoolingTest):
            @override
            def run(
                self,
                on_progress: Callable[[CoolingProgress], None],
                cancelled: Callable[[], bool],
                save: Callable[[CoolingResult], None] | None = None,
                make_check: MakeCheck | None = None,
            ) -> CoolingResult:
                def told(now: CoolingProgress) -> None:
                    window.told.append(now)
                    window.at.pop(now.stage, lambda: None)()
                    on_progress(now)

                return super().run(told, cancelled, save, make_check)

        def loads(work: Path) -> RunningPC:
            assert work == folder / "pc" / "work", "where the helper's file is"
            return pc

        test = partial(Watched, clock=pc.clock, sleep=pc.sleep)
        monkeypatch.setattr(real_cooling, "CoolingTest", test)
        monkeypatch.setattr(real_cooling, "ProcessLoads", loads)
        monkeypatch.setattr(real_cooling, "NvidiaPower", lambda: FakeMeter(None))
        monkeypatch.setattr(real_cooling, "ProcessorPower", lambda: FakeMeter(None))
        monkeypatch.setattr(real_cooling, "connect_rpc", lambda: pc.fake)
        monkeypatch.setattr(real_cooling, "has_separate_gpu", lambda: True)
        runs = "gpu" in pc.available()
        monkeypatch.setattr(real_cooling, "has_graphics_card", lambda: runs)
        names = {fan.identifier: fan.name for fan in pc.link.fans()}
        self.fans = [*pc.pc.fans[:2]]
        sounds = profile(
            *(
                heard(
                    typical, replace(sound(FRONT, bad=[(45, 55)]), name=names[fan]), fan
                )
                for fan in self.fans
            )
        )
        latest = SavedResult(SoundTestResult(sounds, {}), folder / "Results.json")
        answered = Settings(water_cooled=False, water_fans=tuple(names))
        save_settings(answered, folder / "settings.json")
        self._latest = latest
        self.open()
        self.session.show("cooling")

    def open(self) -> None:
        """The app starts, also once more, with nothing but its files."""
        pc, folder, latest = self.pc, self.folder, self._latest
        self.session = Session(
            Services(
                list_microphones=list,
                refresh_microphones=list,
                open_microphone=lambda device, on_block: pc,
                connect=lambda told: pc.link,
                run_sound_test=lambda *given: latest.result,
                check_position=nobody_checks,
                save_profile=lambda result, path: folder / "Results.json",
                load_latest=lambda: latest,
                save_report=lambda place, result, said: None,
                cooling=real_cooling.real_cooling(
                    folder, folder / "pc" / "work", pc.link.user_config
                ),
                library=DemoLibrary(),
                recorder=Recorder(folder / "sensors.sqlite3"),
                settings_path=folder / "settings.json",
            ),
            clock=lambda: time.monotonic() + self._ahead_s,
        )
        self.session.start()
        self.until(lambda: self.session.page == "results")
        self.until(lambda: self.session.fans_page().fans != ())
        for fan in pc.link.fans():
            self.session.tick(fan.identifier, fan.identifier in self.fans)

    def until(self, condition: Callable[[], bool]) -> None:
        deadline = time.monotonic() + 120
        while not condition():
            assert time.monotonic() < deadline, "it never happened"
            self.session.pump()
            time.sleep(0.002)

    def second(self) -> None:
        """One more reading of the fans."""
        before = self.session.readings
        self.pc.sleep(1)
        self._ahead_s += 1.01
        self.until(lambda: self.session.readings is not before)
        self.session.pump()

    def run(self) -> None:
        """Once the PC is cool enough, press the main button and wait for the end."""
        for _ in range(900):
            self.pc.sleep(1)
        self._ahead_s += 2
        self.session.pump()
        self._ahead_s += 2
        self.until(lambda: self.session.cooling_page().next.enabled)
        self.session.show_next()
        assert self.session.testing
        self.until(lambda: not self.session.testing)

    def fans_are_back(self) -> bool:
        fake = self.pc.fake
        return fake.current_config() == fake.config and not self.pc.running()

    def saved(self) -> list[Path]:
        return [*self.folder.glob("Cooling *.json")]


@pytest.fixture
def window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Window]:
    window = Window(tmp_path, monkeypatch)
    yield window
    window.session.close()


def test_a_pump_that_went_through_the_test_as_a_fan_gets_no_curve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """People said that they have no water cooling, and see later that they do."""
    typical = next(pc for pc in TYPICAL_PCS if {*pc.pumps} & {*pc.fans[:2]})
    window = Window(tmp_path, monkeypatch, typical)
    session = window.session
    try:
        session.answer_water("no")
        for fan in window.pc.link.fans():
            session.tick(fan.identifier, fan.identifier in window.fans)
        session.show("cooling")
        window.run()
        session.show_next()
        for state in ("ready", "saved", "in-use"):
            window.until(lambda state=state: session.curves_page().state == state)
            if state != "in-use":
                session.show_next()
        session.answer_water("yes")
        window.until(lambda: "Pump Fan" in str(session.fans_page().warning))
        warning = session.fans_page().warning
        assert warning is not None and warning.mark == "problem"
        assert f"load {window.pc.fake.config.stem}" in warning.text.replace('"', "")
        page = session.curves_page()
        assert page.state == "none" and warning in page.messages
        assert session.why_not_save() and session.why_not_switch()
        assert session.why_not_go_back() == ""
    finally:
        session.close()


def test_from_the_cooling_test_to_the_new_config(window: Window) -> None:
    session = window.session
    before = window.pc.fake.config.read_bytes()
    window.run()
    page = session.cooling_page()
    assert window.fans_are_back()
    assert [f.name for f in page.fans] and page.messages[0].mark == "good", page
    assert page.next.label == "Create curves"
    (path,) = window.saved()
    assert load_cooling(path).checked.keys() == {*window.fans}
    assert load_cooling(path).has_gpu is True
    assert any(now.stage == "check" and now.round for now in window.told)

    session.show_next()
    window.until(lambda: session.curves_page().state == "ready")
    curves = session.curves_page()
    assert len(curves.fans) == 2
    assert all(chart.skips == ((45.0, 55.0),) for chart in curves.fans)
    assert all(chart.new[-1][1] == 100 for chart in curves.fans)
    names = [row.name for row in curves.heat]
    assert "CPU" in names and "RAM" in names and any("GPU" in one for one in names)
    assert "than at full speed" in curves.loudness or "as loud as" in curves.loudness
    session.show_next()
    window.until(lambda: session.curves_page().state == "saved")
    assert window.pc.fake.current_config() == window.pc.fake.config
    session.show_next()
    window.until(lambda: session.curves_page().state == "in-use")
    used = window.pc.fake.current_config()
    assert used.parent == window.pc.fake.config.parent
    assert used.name.startswith("AcoustiCurve quiet (")
    earlier, now = (sensors_of(read_config(p)) for p in (window.pc.fake.config, used))
    of_app = OwnConfigs(window.folder / OWN_CONFIGS).sensors_of(used)
    assert of_app and {*of_app} == now.keys() - earlier.keys()
    assert window.pc.fake.config.read_bytes() == before


def test_the_page_of_a_finished_test_is_calculated_once(
    window: Window, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window asks for it 30 times a second. With the result of a PC with many
    temperatures that took all of a processor core."""
    window.run()
    first = window.session.cooling_page()
    monkeypatch.delattr(Drift, "of")
    assert window.session.cooling_page() == first


@pytest.mark.parametrize("why", UNSEEN_CARDS)
def test_a_separate_gpu_that_is_not_seen_ends_at_what_to_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    window = Window(tmp_path, monkeypatch, UNSEEN_CARDS[why])
    session = window.session
    try:
        window.until(lambda: "Looking" not in session.cooling_page().next.note)
        if why == "no-value":
            # Only the test can wake it up, to see that it still shows nothing.
            window.run()
            assert session.cooling_page().next.label == "Show what to do"
            session.show_next()
        page = session.cooling_page()
        assert page.steps_title == "What to do" and page.next == Next("Check again")
        assert window.fans_are_back() and window.saved() == []
    finally:
        session.close()


def saved_curves(window: Window) -> CurvesPage:
    """As soon as they can be, by the main button."""
    session = window.session
    session.show("curves")
    window.until(lambda: session.curves_page().state == "ready")
    for _ in range(60):
        # After a restart, it first compares the fans.
        if (following := session.curves_page().next) is None or following.enabled:
            break
        window.second()
    session.show_next()
    window.until(lambda: session.curves_page().state != "saving")
    return session.curves_page()


def switched(window: Window) -> CurvesPage:
    window.session.show_next()
    window.until(lambda: window.session.curves_page().state == "in-use")
    return window.session.curves_page()


@pytest.mark.parametrize("restarted", [False, True])
def test_going_back_always_leads_to_the_users_own_config(
    window: Window, *, restarted: bool
) -> None:
    window.run()
    back = "To go back, load mine in FanControl."
    assert back in saved_curves(window).messages[1].text
    assert back in switched(window).messages[0].text
    first = window.pc.fake.current_config()

    if restarted:
        window.session.close()
        window.open()
    else:
        window.session.change_cooling_limits()
        window.session.set_limit("RAM", 64)
        window.run()
    window.session.show("curves")
    window.until(lambda: window.session.curves_page().state == "ready")
    page = window.session.curves_page()
    used = f'FanControl is using "{first.stem}" from AcoustiCurve.'
    assert (used, True) in [(m.fact, back in m.text) for m in page.messages]
    assert page.fans[0].now, "the curve in use is the current one"
    page = saved_curves(window)
    assert page.state == "saved" and back in page.messages[1].text
    assert back in switched(window).messages[0].text
    second = window.pc.fake.current_config()
    assert second not in (first, window.pc.fake.config)
    curves = json.loads(second.read_text(encoding="utf-8"))["FanControl"]["FanCurves"]
    names = [curve["Name"] for curve in curves]
    before = json.loads(first.read_text(encoding="utf-8"))["FanControl"]["FanCurves"]
    assert len(names) == len(before), "the first one's curves are not in it"


def test_an_original_that_nobody_knows_is_said_to_be_unknown(window: Window) -> None:
    window.run()
    saved_curves(window)
    switched(window)
    window.session.close()
    (window.folder / "own-configs.json").unlink()
    window.open()
    window.session.show("curves")
    window.until(lambda: window.session.curves_page().state == "ready")
    unknown = "does not know which config you used before"
    ours = window.pc.fake.current_config().stem
    messages = window.session.curves_page().messages
    assert any(ours in m.fact and unknown in m.text for m in messages)
    for page in (saved_curves(window), switched(window)):
        said = " ".join(m.text for m in page.messages)
        assert unknown in said and f"load {ours}" not in said


@pytest.mark.parametrize("way", ["stop", "close"])
@pytest.mark.parametrize(
    "stage", ["checking", "everyday", "cool-down", "load-rise", "step", "check"]
)
def test_stop_in_every_stage(window: Window, stage: CoolingStage, way: str) -> None:
    session = window.session
    session.choose_level("high")
    assert {row.part: row.degrees for row in session.limits}["GPU"] == 80
    # Neither fan gets this card too warm at 40%, so no speed in between is tried.
    session.record_everyday(stage in ("checking", "everyday"))
    window.at[stage] = session.stop_test
    if way == "close":
        window.at[stage] = session.ask_to_close
    window.run()
    assert window.fans_are_back()
    last = [now.stage for now in window.told if now.stage != "restoring"][-1]
    assert last == stage
    if way == "close":
        window.until(lambda: session.can_close)
        return
    page = session.cooling_page()
    assert page.state == "after" and page.title == "You stopped the test"
    assert session.fans_left is None
    steps = len(load_cooling(path).steps) if (path := _only(window.saved())) else 0
    if page.next.label == "Start again":
        assert steps == 0
        session.show_next()
    window.told.clear()
    window.run()
    page = session.cooling_page()
    assert page.next.label == "Create curves", page
    (path,) = window.saved()
    result = load_cooling(path)
    assert result.checked and len(result.steps) >= 4
    measured = [now for now in window.told if now.stage == "step"]
    assert len({(now.fan, now.percent) for now in measured}) <= 5 - steps


def _only(paths: list[Path]) -> Path | None:
    assert len(paths) <= 1
    return paths[0] if paths else None


class TooHot:
    """A check that no speeds pass."""

    over = False
    confirmed = False

    def __init__(self, fans: list[str]) -> None:
        self.speeds = dict.fromkeys(fans, 60.0)

    def measured(
        self,
        temperatures: Mapping[str, float],
        percents: Mapping[str, float],
        held: float,
    ) -> None:
        self.over = True

    def too_hot(self, sensor: str) -> None:
        self.over = True


@pytest.mark.parametrize("lower", [0, 1])
def test_a_check_that_confirms_nothing_can_run_again(
    window: Window, monkeypatch: pytest.MonkeyPatch, lower: int
) -> None:
    """lower: how far the limits are below the highest that the page allows."""
    session = window.session
    # The board's sensors never change here, so the test does without their limits.
    rows = [row for row in session.cooling_page().limits if not row.on_board]
    for row in rows:
        session.set_limit(row.part, row.highest - lower)
    highest = {float(row.highest) for row in rows}

    def too_hot(*given: object) -> TooHot:
        return TooHot(window.fans)

    with monkeypatch.context() as patch:
        patch.setattr(real_cooling, "CurveCheck", too_hot)
        window.run()
    page = session.cooling_page()
    assert page.next.label == ("Change the limits" if lower else "Check again")
    assert ("Set a higher limit" in page.messages[-1].text) == bool(lower)
    assert page.messages[-1].fact.startswith("The new speeds are not confirmed")
    session.show("curves")
    window.until(lambda: session.curves_page().state != "making")
    following = session.curves_page().next
    assert following is not None and following.label == "Go to the cooling test"
    session.show_next()
    assert session.page == "cooling"
    if lower:
        session.show_next()
        for row in rows:
            session.set_limit(row.part, row.highest)
    window.told.clear()
    (first,) = window.saved()
    before = first.read_bytes()
    window.run()
    assert not any(now.stage == "step" for now in window.told), "only the check runs"
    page = session.cooling_page()
    assert page.next.label == "Create curves", page
    (path,) = {*window.saved()} - {first}
    assert first.read_bytes() == before, "a check has a file of its own"
    assert highest <= {*load_cooling(path).limits.values()}
