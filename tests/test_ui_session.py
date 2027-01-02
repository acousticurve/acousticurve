import json
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal, override

import numpy as np
import pytest
from fake_cooling import no_cooling

from acousticurve.analysis import FanResult, StepResult
from acousticurve.audio.capture import MicrophoneError
from acousticurve.audio.devices import InputDevice
from acousticurve.dsp.airflow import Airflow
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.badspeeds import BadRange
from acousticurve.dsp.following import Series
from acousticurve.dsp.tones import Tone
from acousticurve.fancontrol.model import (
    Fan,
    FanControlError,
    FanLink,
    FansStandStillError,
    Finding,
    LongTestLink,
    NewerFanControlError,
    NotPump,
    OwnConfigError,
    PossiblePump,
    Readings,
    Temperature,
    Told,
    UnusedHeader,
    WrongFanControlError,
)
from acousticurve.measure.heat_history import HeatHistory, HeatPhase, PartHeat
from acousticurve.measure.model import (
    STOPPED,
    HeardBefore,
    Place,
    Progress,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
)
from acousticurve.measure.placement import Placement
from acousticurve.measure.soundtest import CheckedPlace
from acousticurve.pairs import ListenedPair
from acousticurve.profile.store import FanToTest, Profile
from acousticurve.sensors.recorder import Recorder
from acousticurve.settings import Settings, load_settings, save_settings
from acousticurve.ui import microphones
from acousticurve.ui.demo_library import DemoLibrary
from acousticurve.ui.pages import Message, Next, Page, Pages
from acousticurve.ui.services import (
    CoolingServices,
    DevicesChanged,
    LiveMicrophone,
    OnBlock,
    SavedResult,
    Services,
)
from acousticurve.ui.session import Session
from acousticurve.updates import Release

RATE = 8000
NOON = datetime(2026, 12, 28, 12)
WEBCAM = InputDevice(1, "Microphone (HD Webcam)", 1, RATE)
UMIK = InputDevice(2, "Umik-1  Gain: 18dB", 1, RATE)
USB = InputDevice(3, "Microphone (USB Audio Device)", 1, RATE)
MIXER = InputDevice(4, "Mixer Out 1 (Virtual Audio)", 1, RATE)
GOOD_PLACE = CheckedPlace(
    Placement("good", 20.0, 3, Airflow("none", False, 0.0, 0.0), ())
)
CALIBRATION = '"Sens Factor =-18.0dB, SERNO: 0"\n10 6\n20000 6\n'
CPU, GPU = "/amdcpu/0/temperature/0", "/gpu-nvidia/0/temperature/0"
BACK = (
    "Your fan settings are restored. FanControl shows no RPM for Intake, so "
    "check that it is spinning."
)


class FakeMicrophone:
    mode = "exclusive"
    rate = RATE

    def __init__(self, device: InputDevice, on_block: OnBlock) -> None:
        self.name = device.name
        self.index = device.index
        self.on_block = on_block
        self.lost: str | None = None
        self.broken = False
        self.stopped = False

    @property
    def error(self) -> str | None:
        if self.broken:
            raise RuntimeError("Unanticipated host error")
        return self.lost

    def record(self, seconds: float) -> tuple[Floats, int]:
        return np.zeros(int(seconds * RATE)), RATE

    def stop(self) -> None:
        self.stopped = True
        if self.broken:
            raise RuntimeError("Unanticipated host error")


class FakeLink:
    def __init__(self) -> None:
        self.ends = 0
        self.broken = False
        self.never_ends = False
        self.stands_still = False
        """The Exhaust does not turn after the test."""
        self.restart_covered = True
        self.cpu_c: float | None = 45.0
        self.usage: dict[str, float | None] = {}
        self.gaps: list[Finding] = []
        self.pumps: list[PossiblePump] = []
        """Those that FanControl only shows."""
        self.rpm: dict[str, float | None] = {"a": 800.0, "b": None, "p": 2800.0}
        self.reads = 0

    def fans(self) -> list[Fan]:
        return [
            Fan("a", "Exhaust", True, False),
            Fan("b", "Intake", False, False),
            Fan("p", "Pump", True, True),
        ]

    def unused_headers(self) -> list[UnusedHeader]:
        return [UnusedHeader("u", "System Fan #2")]

    def possible_pumps(self) -> list[PossiblePump]:
        fans = [f for f in self.fans() if f.maybe_pump]
        return [
            *(
                PossiblePump(f.identifier, f.name, self.rpm.get(f.identifier))
                for f in fans
            ),
            *self.pumps,
        ]

    def temperatures(self) -> list[Temperature]:
        return [
            Temperature(CPU, "Some CPU Package", 90),
            Temperature(GPU, "Some Card GPU Core", 85),
            Temperature("/lpc/x/temperature/1", "Board", 80, guarded=False),
        ]

    def findings(self) -> list[Finding]:
        return self.gaps

    def uses_fahrenheit(self) -> bool:
        return False

    def read(self) -> Readings:
        if self.broken:
            raise FanControlError("FanControl went away. Start it again.")
        self.reads += 1
        return Readings(
            {**self.rpm},
            {"a": 50.0, "b": 40.0, "p": 100.0},
            {CPU: self.cpu_c, GPU: 40.0, "/lpc/x/temperature/1": 99.0},
            usage=self.usage,
            pump_rpm={one.identifier: one.rpm for one in self.pumps},
        )

    def begin(
        self,
        fans: Sequence[str],
        percent: float,
        limits: Mapping[str, float] | None = None,
        *,
        hold_others: bool = False,
        air_cooled: bool = False,
        cancelled: threading.Event | None = None,
    ) -> None: ...

    def set_percent(self, fan: str, percent: float) -> None: ...

    def end(self, on_trouble: Callable[[], None] | None = None) -> None:
        self.ends += 1
        if self.never_ends:
            raise FanControlError("Your fans are still using the test config. Help.")
        if self.stands_still:
            raise FansStandStillError(["Exhaust"], [])


def fan_result(identifier: str, name: str, *, hums: bool = False) -> FanResult:
    steps = [
        StepResult(p, p * 15, -80 + p / 5, 1, False, True, [], [])
        for p in SoundTestPlan(()).percents
    ]
    bad = [BadRange(45, 55, None, None)] if hums else []
    return FanResult(name, identifier, steps, [], bad, [], [], [])


EXHAUST, INTAKE = fan_result("a", "Exhaust", hums=True), fan_result("b", "Intake")


def result_with(*fans: FanResult, remaining: Sequence[str] = ()) -> SoundTestResult:
    names = {"a": "Exhaust", "b": "Intake"}
    return SoundTestResult(
        Profile(
            WEBCAM.name,
            "webcam",
            "exclusive",
            None,
            list(fans),
            measured="2026-12-28T14:32",
            room_db=-80.0,
            remaining=[FanToTest(i, names[i]) for i in remaining],
        ),
        {},
    )


class Rig:
    """Everything outside the window, under the test's control."""

    def __init__(self, folder: Path, cooling: CoolingServices | None = None) -> None:
        self.folder = folder
        self.devices = [WEBCAM]
        self.link = FakeLink()
        self.opened: list[FakeMicrophone] = []
        self.connect_error: Exception | None = None
        self.open_error: Exception | None = None
        self.save_error: Exception | None = None
        self.latest: SavedResult | None = None
        self.saved: list[tuple[SoundTestResult, Path | None]] = []
        self.plan: SoundTestPlan | None = None
        self.cancelled = threading.Event()
        self.on_progress: Callable[[Progress], None] = lambda progress: None
        self.outcome: SoundTestResult | Exception | None = None
        self.release = threading.Event()
        self.checked: CheckedPlace | Exception = GOOD_PLACE
        """What a check of the position finds."""
        self.checks = 0
        self.heard: HeardBefore | None = None
        """What a check or a test leaves for the next one."""
        self.ahead_s = 0.0
        self.connects = 0
        self.told = Told()
        """What the window last connected with."""
        self.hangs = False
        """The test takes long to end, as FanControl does not answer."""
        self.library = DemoLibrary()
        self.looks = 0
        """How often GitHub would have been asked for a newer version."""
        self.looks_ended = 0
        self.answers = threading.Event()
        self.answers.set()
        """Cleared: GitHub does not answer."""
        self.newer: Release | Exception | None = None
        self.devices_changed: DevicesChanged = lambda changed: None
        """Called when Windows tells that a device was plugged in or out."""
        self.watch_ended = False
        self.refreshed = 0
        self.refresh_error: Exception | None = None
        self.answers_refresh = threading.Event()
        self.answers_refresh.set()
        self.session = Session(
            Services(
                list_microphones=lambda: self.devices,
                refresh_microphones=self.refresh,
                open_microphone=self.open,
                connect=self.connect,
                run_sound_test=self.run,
                check_position=self.check,
                save_profile=self.save,
                load_latest=lambda: self.latest,
                save_report=lambda place, result, said: None,
                cooling=cooling or no_cooling(),
                library=self.library,
                recorder=Recorder(folder / "sensors.sqlite3"),
                settings_path=folder / "settings.json",
                look_for_update=self.look_for_update,
                watch_microphones=self.watch_microphones,
            ),
            clock=lambda: time.monotonic() + self.ahead_s,
            today=lambda: date(2026, 12, 28),
            now=lambda: NOON + timedelta(seconds=self.ahead_s),
        )

    def watch_microphones(self, changed: DevicesChanged) -> Callable[[], None]:
        self.devices_changed = changed

        def end() -> None:
            self.watch_ended = True

        return end

    def look_for_update(self, ended: threading.Event) -> Release | None:
        """Even if it is ended, the answer may just have come."""
        self.looks += 1
        while not (self.answers.is_set() or ended.is_set()):
            time.sleep(0.01)
        self.looks_ended += ended.is_set()
        if isinstance(self.newer, Exception):
            raise self.newer
        return self.newer

    def refresh(self) -> list[InputDevice]:
        assert all(m.stopped for m in self.opened), "a stream was open"
        self.refreshed += 1
        devices = [replace(device) for device in self.devices]
        self.answers_refresh.wait(10)
        if self.refresh_error is not None:
            raise self.refresh_error
        return devices

    def open(self, device: InputDevice, on_block: OnBlock) -> LiveMicrophone:
        if self.open_error is not None:
            raise self.open_error
        self.opened.append(FakeMicrophone(device, on_block))
        return self.opened[-1]

    def connect(self, told: Told) -> LongTestLink:
        self.connects += 1
        self.told = told
        if isinstance(self.connect_error, FansStandStillError):
            self.connect_error, error = None, self.connect_error
            raise error  # only once, as nothing is left to give back then
        if self.connect_error is not None:
            raise self.connect_error
        return self.link

    def run(
        self,
        link: FanLink,
        microphone: LiveMicrophone,
        plan: SoundTestPlan,
        on_progress: Callable[[Progress], None],
        cancelled: threading.Event,
    ) -> SoundTestResult:
        self.plan, self.on_progress, self.cancelled = plan, on_progress, cancelled
        link.read()
        step = Progress("step", "Measuring Exhaust at 45%", 9, 39, fan="a", percent=45)
        pair = Progress("pair", "Listening to Exhaust and Intake together", 3, 4)
        on_progress(step if plan.still_to_test else pair)
        self.tell_heard(plan)
        while not self.release.wait(0.005):
            if cancelled.is_set() and not self.hangs:
                if self.link.stands_still:
                    link.end()
                partial = self.outcome
                if isinstance(partial, Exception):
                    raise partial
                raise SoundTestError("You stopped the test.", partial)
        self.release.clear()
        if self.link.stands_still:
            link.end()
        if isinstance(self.outcome, Exception):
            raise self.outcome
        assert self.outcome is not None
        return self.outcome

    def tell_heard(self, plan: SoundTestPlan) -> None:
        if self.heard is not None and plan.on_heard is not None:
            plan.on_heard(self.heard)

    def check(
        self,
        link: FanLink,
        microphone: LiveMicrophone,
        plan: SoundTestPlan,
        on_progress: Callable[[Progress], None],
        cancelled: threading.Event,
    ) -> CheckedPlace:
        self.checks += 1
        self.plan, self.on_progress, self.cancelled = plan, on_progress, cancelled
        link.read()
        on_progress(Progress("microphone", "Checking your microphone", 0, 3, "Loud."))
        while not self.release.wait(0.005):
            if cancelled.is_set() and not self.hangs:
                link.end()
                raise SoundTestError(STOPPED)
        self.release.clear()
        link.end()
        if isinstance(self.checked, Exception):
            raise self.checked
        self.tell_heard(plan)
        return self.checked

    def save(self, result: SoundTestResult, path: Path | None) -> Path:
        if self.save_error is not None:
            raise self.save_error
        self.saved.append((result, path))
        return path or self.folder / "Results 28 December.json"

    def until(self, condition: Callable[[], bool]) -> None:
        deadline = time.monotonic() + 10
        while not condition():
            assert time.monotonic() < deadline, "it never happened"
            self.session.pump()
            time.sleep(0.002)

    def connected(self, *, answer: bool = True) -> None:
        """answer: that there is no water cooling, so that the fans are ticked. People
        leave the one on the pump header out."""
        self.session.start()
        self.until(lambda: "°C" in self.session.status().detail)
        self.until(lambda: self.session.microphone_page().state == "off")
        if answer and self.session.fans_page().water == "ask":
            self.session.answer_water("no")
            self.session.tick("p", False)

    def read(self, times: int) -> None:
        """Let the window ask FanControl this often, once a second."""
        fans = self.session._fans
        for _ in range(times + 1):  # the last one only shows the one before
            # An answer that is still on its way would put the next one off.
            self.until(lambda: not fans._reading)
            before = self.link.reads
            self.ahead_s += 1
            self.until(lambda before=before: self.link.reads > before)

    def ready(self) -> None:
        """Set up, with a microphone that hears."""
        self.connected()
        self.listen()

    def listen(self) -> None:
        self.session.start_microphone()
        self.until(lambda: self.session.microphone_page().state == "on")
        self.hear(0.01)
        self.until(lambda: self.session.microphone_page().level is not None)

    def hear(self, loudness: float, seconds: float = 2) -> None:
        noise = np.random.default_rng(1).normal(size=int(seconds * RATE)) * loudness
        self.opened[-1].on_block(noise, False)

    def begin_test(self) -> None:
        self.ready()
        self.session.show("test")
        self.session.start_test()
        self.until(lambda: "Exhaust" in self.session.test_page().title)

    def finish(self, outcome: SoundTestResult | Exception) -> None:
        self.outcome = outcome
        self.release.set()
        self.until(lambda: not self.session.testing)

    def finish_fan(self, result: SoundTestResult) -> None:
        """As the sound test reports it."""
        fan = result.profile.fans[-1]
        self.on_progress(
            Progress(
                "step",
                f"{fan.name} is finished",
                21,
                39,
                fan=fan.identifier,
                finished=fan,
                result=result,
            )
        )


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    rig = Rig(tmp_path)
    yield rig
    rig.hangs = False
    rig.session.close()


def test_has_every_page_the_window_asks_for(rig: Rig) -> None:
    pages: Pages = rig.session
    pages.start_page()
    pages.microphone_page()
    pages.fans_page()
    pages.test_page()
    pages.results_page()
    pages.fan_page()
    pages.live_page()
    assert pages.page == "start"


# Start


def test_start_when_all_is_there(rig: Rig) -> None:
    rig.devices = [WEBCAM, UMIK, USB, MIXER]
    rig.connected()
    page = rig.session.start_page()
    assert [(n.name, n.message, n.button) for n in page.needs] == [
        ("FanControl", Message("good", "", "Running, 3 fans found"), ""),
        (
            "A microphone",
            Message("good", "", "HD Webcam, Umik-1  Gain: 18dB and 1 more"),
            "",
        ),
        ("A cool PC", Message("good", "", "CPU 45 °C, GPU 40 °C"), ""),
    ]
    assert page.next.label == "Select the fans"
    assert page.next.note == "About 7 to 13 minutes per fan, mostly waiting"
    assert page.next.enabled
    rig.session.show_next()
    assert rig.session.page == "fans"
    rig.session.show_next()
    assert rig.session.page == "microphone"
    rig.listen()
    rig.session.show_next()
    assert rig.session.page == "test"


def test_without_fancontrol_one_can_try_again(rig: Rig) -> None:
    rig.connect_error = FanControlError("FanControl is not answering. Start it.")
    rig.session.start()
    need = rig.session.start_page().needs[0]
    assert need.message == Message("unknown", "", "Looking for FanControl...")
    rig.until(lambda: rig.session.status().lamp == "lost")
    page = rig.session.start_page()
    assert page.needs[0].message.text == "FanControl is not answering. Start it."
    assert page.needs[0].button == "try-again"
    assert page.needs[2].message.text == "Shown once FanControl is running."
    assert (page.next.note, page.next.enabled) == ("Start FanControl first.", False)
    status = rig.session.status()
    assert (status.text, status.detail) == (
        "Not connected",
        "FanControl is not answering",
    )
    rig.session.show_next()
    assert rig.session.page == "start"
    rig.connect_error = None
    rig.session.connect()
    assert rig.session.status().lamp == "looking"
    rig.until(lambda: rig.session.status().lamp == "own")


def test_a_missing_or_wrong_fancontrol_has_a_way_to_get_it(rig: Rig) -> None:
    rig.connect_error = WrongFanControlError("Your FanControl is too old.")
    rig.session.start()
    rig.until(lambda: rig.session.status().lamp == "lost")
    need = rig.session.start_page().needs[0]
    assert (need.button, need.can_retry) == ("get-fancontrol", True)


def test_a_fancontrol_that_is_too_new_asks_for_another_acousticurve(rig: Rig) -> None:
    rig.connect_error = NewerFanControlError("AcoustiCurve does not know it.")
    rig.session.start()
    rig.until(lambda: rig.session.status().lamp == "lost")
    assert rig.session.start_page().needs[0].button == "try-again"
    assert rig.session._fans.why_not_ready() == "Update AcoustiCurve first."


def ask_for_the_own_config(rig: Rig) -> str:
    rig.connect_error = OwnConfigError(["Rear fan"], Path("configs", "quiet.json"))
    return str(rig.connect_error)


def test_it_goes_on_by_itself_once_people_have_loaded_their_config(rig: Rig) -> None:
    text = ask_for_the_own_config(rig)
    session = rig.session
    session.start()
    rig.until(lambda: session.status().lamp == "lost")
    assert session.start_page().needs[0].message == Message("problem", "", text)
    assert session._fans.why_not_ready() == "Load your own config in FanControl first."
    rig.ahead_s += 6
    rig.until(lambda: rig.connects == 2 and not session._fans._connecting)
    assert session.start_page().needs[0].message.text == text
    rig.connect_error = None
    rig.ahead_s += 6
    rig.until(lambda: session.status().lamp == "own")
    assert not session._fans.needs_config


def test_a_lost_fancontrol_that_is_back_may_still_need_the_own_config(rig: Rig) -> None:
    rig.begin_test()
    rig.link.never_ends = True
    rig.connect_error = FanControlError("FanControl isn't running.")
    rig.finish(ZeroDivisionError("oops"))
    rig.until(lambda: not rig.session._fans._connecting)
    text = ask_for_the_own_config(rig)
    rig.ahead_s += 6
    rig.until(lambda: rig.session._fans.needs_config)
    assert rig.session.start_page().needs[0].message.text == text


def test_losing_fancontrol_keeps_the_ticks(rig: Rig) -> None:
    rig.connected()
    rig.session.tick("a", False)
    rig.link.broken = True
    rig.ahead_s += 2
    rig.until(lambda: rig.session.status().lamp == "lost")
    assert rig.session.fans_page().fans == ()
    rig.link.broken = False
    rig.session.connect()
    rig.until(lambda: rig.session.status().lamp == "own")
    ticks = {f.identifier: f.ticked for f in rig.session.fans_page().fans}
    assert ticks == {"a": False, "b": True, "p": False}


# Too warm


class OrdinaryLink(FakeLink):
    """A processor and whatever fans; no graphics card, usage, power or curves."""

    def __init__(self, *fans: Fan) -> None:
        super().__init__()
        self._fans = list(fans)
        self.rpm = {}

    @override
    def fans(self) -> list[Fan]:
        return self._fans

    @override
    def unused_headers(self) -> list[UnusedHeader]:
        return []

    @override
    def temperatures(self) -> list[Temperature]:
        return [Temperature(CPU, "Core (Tctl/Tdie)", 90)]

    @override
    def read(self) -> Readings:
        self.reads += 1
        return Readings(
            {f.identifier: self.rpm.get(f.identifier) for f in self._fans},
            {},
            {CPU: 40.0},
            pump_rpm={one.identifier: one.rpm for one in self.pumps},
        )


@pytest.mark.parametrize("count", [1, 3, 8])
def test_an_ordinary_pc_can_start_with_what_it_has(rig: Rig, count: int) -> None:
    rig.link = OrdinaryLink(
        *(Fan(str(i), f"Fan #{i}", False, False) for i in range(1, count + 1))
    )
    rig.devices = [InputDevice(1, "Mikrofon (Some New Device)", 1, RATE)]
    rig.ready()
    session = rig.session
    assert session.microphone_page().kind is None
    assert session.microphone_page().real[0].label == "Some New Device"
    assert session.status().detail == "CPU 40 °C"
    page = session.fans_page()
    assert [f.name for f in page.fans] == [f"Fan #{i}" for i in range(1, count + 1)]
    assert {f.speed for f in page.fans} == {"No RPM"}
    assert [row.name for row in page.heat] == ["CPU"]
    assert (page.unused, page.warning) == ("", None)
    assert session.test_page().warning is None
    session.start_test()
    rig.until(lambda: rig.plan is not None and session.testing)
    session.stop_test()
    rig.until(lambda: not session.testing)


def test_a_laptop_without_fans_to_set_says_so(rig: Rig) -> None:
    rig.link = OrdinaryLink()
    rig.connected()
    need = rig.session.start_page().needs[0]
    assert need.message.mark == "problem"
    assert need.message.text == (
        "FanControl cannot control any fans on this PC. This is common on laptops."
    )
    assert not rig.session.fans_page().next.enabled


def test_a_busy_pc_is_said_but_does_not_block(rig: Rig) -> None:
    rig.ready()
    session = rig.session
    assert session.test_page().warning is None
    rig.link.usage = {"cpu": 98.0}
    rig.read(5)
    assert session.test_page().warning == Message(
        "problem",
        "The PC is under load: CPU at 98%.",
        "Close demanding programs for a better result.",
    )
    assert session.test_page().next.enabled
    assert session.fans_page().warning is None
    rig.link.usage = {"cpu": 3.0}
    rig.read(5)
    assert session.test_page().warning is None


def test_without_a_drive_temperature_nothing_should_be_copied(rig: Rig) -> None:
    advice = "Pause any large file copies or downloads."
    rig.connected()
    assert rig.session.test_page().text.endswith(advice)


def test_a_drive_that_is_watched_needs_no_advice(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    drive = Temperature("/nvme/0/temperature/0", "Some Drive Temperature", 79)
    shown = [*rig.link.temperatures(), drive]
    monkeypatch.setattr(rig.link, "temperatures", lambda: shown)
    rig.connected()
    assert "copy" not in rig.session.test_page().text
    assert [row.name for row in rig.session.fans_page().heat][-1] == "SSD"


def test_a_short_burst_is_not_busy(rig: Rig) -> None:
    rig.link.usage = {"cpu": 3.0}
    rig.ready()
    rig.read(4)
    rig.link.usage = {"cpu": 98.0}
    rig.read(2)
    assert rig.session.test_page().warning is None


def test_too_warm_is_said_everywhere_and_clears_by_itself(rig: Rig) -> None:
    rig.ready()
    session = rig.session
    rig.link.cpu_c = 84
    rig.ahead_s += 2
    rig.until(lambda: session.status().too_warm != "")
    assert session.status().too_warm == "CPU too hot to test"
    cool = session.start_page().needs[2]
    assert cool.message == Message(
        "problem", "The CPU is at 84 °C.", "The test can start below 80 °C."
    )
    help_text = "Close games and other demanding programs, then wait a few minutes."
    assert cool.help == help_text
    start = session.start_page().next
    assert start.enabled
    assert start.note == "You can set everything up while the PC cools down."
    warning = Message(
        "problem",
        "The CPU is at 84 °C.",
        f"The test can start below 80 °C. {help_text}",
    )
    assert session.fans_page().warning == warning
    assert session.fans_page().heat[0].warm
    assert session.fans_page().next.enabled
    assert session.test_page().warning == warning
    begin = session.test_page().next
    assert not begin.enabled
    assert begin.note == "You can start once the CPU is below 80 °C."
    session.start_test()
    assert not session.testing

    rig.ahead_s += 601
    rig.until(lambda: "Task Manager" in session.start_page().needs[2].help)
    rig.link.cpu_c = 74
    rig.ahead_s += 2
    rig.until(lambda: session.status().too_warm == "")
    assert session.fans_page().warning is None
    assert session.test_page().next.enabled


def test_a_temperature_that_goes_missing_keeps_the_test_from_starting(
    rig: Rig,
) -> None:
    rig.ready()
    rig.link.cpu_c = None
    rig.ahead_s += 2
    rig.until(lambda: rig.session.status().too_warm != "")
    assert not rig.session.test_page().next.enabled


class NoProcessorLink(FakeLink):
    """FanControl's source for the processor is off."""

    @override
    def temperatures(self) -> list[Temperature]:
        return [Temperature(GPU, "Some Card GPU Core", 80)]


def test_without_a_processor_temperature_it_says_what_to_do(rig: Rig) -> None:
    rig.link = NoProcessorLink()
    rig.ready()
    session = rig.session
    fact = "FanControl does not show a CPU temperature."
    start = session.start_page()
    need = start.needs[2]
    assert (need.message.mark, need.message.fact) == ("problem", fact)
    assert "make sure the CPU source is on" in need.message.text
    assert need.button == "try-again"
    assert start.next.note == "The test needs a CPU temperature."
    warning = session.fans_page().warning
    assert warning is not None and warning.fact == fact
    assert warning.text == (
        f"{need.message.text} Then press Try again on the Start page."
    )
    assert session.status().too_warm == "No CPU temperature"
    begin = session.test_page().next
    assert (begin.note, begin.enabled) == (start.next.note, False)
    session.start_test()
    assert not session.testing

    rig.link = FakeLink()
    session.connect()
    rig.until(lambda: session.test_page().next.enabled)
    assert session.fans_page().warning is None


# The microphone


def test_starting_opens_no_microphone_and_takes_windows_own_choice(rig: Rig) -> None:
    rig.devices = [MIXER, WEBCAM, UMIK]
    rig.connected()
    page = rig.session.microphone_page()
    assert [(r.index, r.label, r.chosen) for r in page.real] == [
        (1, "HD Webcam", True),
        (2, "Umik-1  Gain: 18dB", False),
    ]
    assert [(r.index, r.label, r.chosen) for r in page.virtual] == [
        (0, "Mixer Out 1 (Virtual Audio)", False)
    ]
    assert page.kind == "webcam"
    assert page.message.text.startswith("Start listening, then tap the desk.")
    assert (page.next.label, page.next.enabled) == (
        "Continue to the sound test",
        False,
    )
    assert page.next.note == "Start listening to check the microphone."
    assert rig.opened == []


def test_a_virtual_microphone_is_never_chosen_for_people(rig: Rig) -> None:
    rig.devices = [MIXER]
    rig.connected()
    page = rig.session.microphone_page()
    assert (page.real, len(page.virtual), page.kind) == ((), 1, None)
    assert not page.virtual[0].chosen
    assert page.message.fact == "No real microphone found."
    assert "press Refresh" in page.message.text
    need = rig.session.start_page().needs[1]
    assert need.message.mark == "problem"
    rig.session.start_microphone()
    assert rig.opened == []

    rig.session.choose_device(0)
    page = rig.session.microphone_page()
    assert page.virtual[0].chosen
    assert page.message == Message(
        "problem",
        "",
        "This is a virtual microphone, created by another program. It may filter "
        "out the hum. Choose a real microphone if you can.",
    )
    rig.session.start_microphone()
    rig.until(lambda: rig.session.microphone_page().state == "on")
    rig.hear(0.01)
    rig.until(lambda: rig.session.microphone_page().next.enabled)


def test_no_microphone_at_all(rig: Rig) -> None:
    rig.devices = []
    rig.connected()
    page = rig.session.microphone_page()
    assert page.message.fact == "No microphone found."
    rig.session.show_next()
    assert rig.session.page == "fans"
    assert rig.session.fans_page().next.enabled, "the cooling test needs them too"
    rig.session.show_next()
    assert rig.session.page == "microphone"
    assert not rig.session.microphone_page().next.enabled


def test_each_new_device_gives_a_new_guess(rig: Rig) -> None:
    rig.devices = [WEBCAM, UMIK, USB]
    rig.connected()
    session = rig.session
    session.choose_kind("desk")
    assert session.microphone_page().kind == "desk"
    session.choose_device(1)
    assert session.microphone_page().kind == "measurement"
    session.choose_device(2)
    unsure = session.microphone_page()
    assert unsure.kind is None
    assert unsure.advice == (
        "Put it near the PC if you can, and do not move it during the test."
    )


def test_a_tap_on_the_desk_proves_that_it_hears(rig: Rig) -> None:
    rig.ready()
    page = rig.session.microphone_page()
    assert page.message == Message(
        "unknown", "", "Tap the desk. The level bar should jump."
    )
    assert page.level is not None and page.highest is not None
    rig.hear(0.3, 0.1)
    rig.until(lambda: rig.session.microphone_page().message.mark == "good")
    after = rig.session.microphone_page()
    assert after.message.text == (
        "The microphone works. The level jumped when you tapped the desk."
    )
    assert after.highest is not None and after.highest > page.highest
    rig.session.stop_microphone()
    assert rig.session.microphone_page().level is None
    rig.until(lambda: rig.opened[0].stopped)


def test_a_filtered_microphone_says_so_once_it_hears(rig: Rig) -> None:
    rig.ready()
    rig.opened[0].mode = "shared"
    rig.hear(0.3, 0.1)
    rig.until(lambda: rig.session.microphone_page().message.mark == "problem")
    assert rig.session.microphone_page().message.text == (
        "The microphone works, but Windows may be filtering it, so a steady hum "
        "may measure too low."
    )


def test_a_muted_microphone_keeps_the_button_waiting(rig: Rig) -> None:
    rig.ready()
    rig.opened[0].on_block(np.zeros(2 * RATE), False)
    rig.until(lambda: not rig.session.microphone_page().next.enabled)
    page = rig.session.microphone_page()
    assert page.message.text == "No signal. Is the microphone muted?"
    assert page.next.note == "Waiting for a signal from the microphone."


def test_choosing_another_device_moves_a_running_microphone(rig: Rig) -> None:
    rig.devices = [WEBCAM, UMIK]
    rig.ready()
    rig.session.choose_device(1)
    rig.until(lambda: len(rig.opened) == 2)
    rig.until(lambda: rig.session.microphone_page().state == "on")
    assert [m.stopped for m in rig.opened] == [True, False]


def test_refresh_closes_the_microphone_and_opens_it_again(rig: Rig) -> None:
    rig.ready()
    rig.session.choose_kind("desk")
    rig.devices = [UMIK, InputDevice(7, WEBCAM.name, 1, RATE)]
    rig.session.refresh_microphones()
    rig.until(lambda: len(rig.opened) == 2)
    rig.until(lambda: rig.session.microphone_page().state == "on")
    page = rig.session.microphone_page()
    assert [r.chosen for r in page.real] == [False, True]
    assert page.kind == "desk", "it is the same microphone"


def test_refresh_without_the_old_microphone_opens_none(rig: Rig) -> None:
    rig.ready()
    rig.devices = [UMIK]
    rig.session.refresh_microphones()
    rig.until(lambda: rig.session.microphone_page().state == "off")
    assert rig.session.microphone_page().real[0].chosen
    assert len(rig.opened) == 1


def test_says_why_a_microphone_does_not_open(rig: Rig) -> None:
    rig.open_error = MicrophoneError("Could not open it.")
    rig.connected()
    rig.session.start_microphone()
    rig.until(lambda: rig.session.microphone_page().can_retry)
    assert rig.session.microphone_page().message.text == "Could not open it."
    rig.open_error = None
    rig.session.start_microphone()
    rig.until(lambda: rig.session.microphone_page().state == "on")
    assert not rig.session.microphone_page().can_retry


def test_unplugging_is_noticed(rig: Rig) -> None:
    rig.ready()
    rig.opened[0].lost = "Unplugged?"
    rig.until(lambda: rig.session.microphone_page().state == "off")
    assert rig.session.microphone_page().message.text == "Unplugged?"
    live = rig.session.live_page()
    assert live.message == Message("problem", "", "Unplugged?")


def test_a_failing_audio_library_does_not_close_the_window(rig: Rig) -> None:
    rig.ready()
    rig.opened[0].broken = True
    rig.until(lambda: rig.session.microphone_page().can_retry)
    assert rig.session.microphone_page().message.text == (
        "HD Webcam stopped. Was it unplugged?"
    )


def test_a_failing_audio_library_does_not_stop_the_window_from_closing(
    rig: Rig,
) -> None:
    rig.ready()
    rig.opened[0].broken = True
    rig.session.close()
    assert rig.opened[0].stopped


def test_dba_takes_a_umik_its_file_and_the_tick(rig: Rig) -> None:
    file = rig.folder / "umik.txt"
    file.write_text(CALIBRATION)
    rig.devices = [UMIK]
    rig.connected()
    session = rig.session
    session.load_calibration(file)
    session.confirm_volume(True)
    page = session.microphone_page()
    assert (page.calibration, page.volume_confirmed) == ("umik.txt", True)
    assert load_settings(rig.folder / "settings.json").calibration_file == str(file)
    rig.listen()
    session.start_test()
    rig.until(lambda: rig.plan is not None)
    assert rig.plan is not None and rig.plan.calibration is not None
    assert rig.plan.calibration.name == "umik.txt"
    assert rig.plan.calibration.dba_offset_db == pytest.approx(100 + 18)


def test_the_calibration_is_only_for_a_measurement_microphone(rig: Rig) -> None:
    file = rig.folder / "umik.txt"
    file.write_text(CALIBRATION)
    rig.session.load_calibration(file)
    rig.begin_test()
    assert rig.plan is not None and rig.plan.calibration is None


def test_a_wrong_calibration_file_is_refused(rig: Rig) -> None:
    rig.session.load_calibration(rig.folder / "none.txt")
    assert rig.session.problem is not None
    assert "none.txt" in rig.session.problem
    assert load_settings(rig.folder / "settings.json") == Settings()


# Live sound


def test_live_sound(rig: Rig) -> None:
    assert rig.session.live_page().state == "off"
    rig.ready()
    t = np.arange(2 * RATE) / RATE
    both = 0.05 * np.sin(2 * np.pi * 243 * t) + 0.02 * np.sin(2 * np.pi * 1000 * t)
    noise = np.random.default_rng(1).normal(size=2 * RATE) * 5e-3
    rig.opened[0].on_block(both + noise, False)
    rig.until(lambda: len(rig.session.live_page().tones) == 2)
    page = rig.session.live_page()
    assert [tone.text for tone in page.tones] == ["Tone at 1,000 Hz", "243 Hz"]
    assert len(page.now.across) == len(page.now.down) > 100


# Fans


def test_the_fans(rig: Rig) -> None:
    rig.connected()
    page = rig.session.fans_page()
    assert [(f.name, f.ticked, f.percent, f.speed) for f in page.fans] == [
        ("Exhaust", True, 50, "800 RPM"),
        ("Intake", True, 40, "No RPM"),
        ("Pump", False, 100, "2,800 RPM"),
    ]
    assert page.maybe_pumps == (), "nobody has water cooling here"
    assert page.unused == "Not listed because it looks unused: System Fan #2."
    assert [h.name for h in page.heat] == ["CPU", "GPU"]
    assert page.next.label == "Set up the microphone"
    assert page.next.note == "2 fans, about 14 to 30 minutes"
    rig.session.tick("a", False)
    rig.session.tick("b", False)
    empty = rig.session.fans_page().next
    assert (empty.note, empty.enabled) == ("Select at least one fan.", False)


CARD_FAN = "/gpu-nvidia/0/control/1"
QUESTION = "Does your PC have water cooling?"


def ticked(session: Session) -> list[str]:
    page = session.fans_page()
    return [f.identifier for f in (*page.fans, *page.maybe_pumps) if f.ticked]


def asked(rig: Rig, *more: Fan) -> Session:
    """With names that speak of a cooler and names that tell nothing."""
    rig.link = OrdinaryLink(
        Fan("1", "Fan #1", True, False),
        Fan("2", "CPU Fan", True, False, for_cpu_cooler=True),
        Fan("p", "CPU pump", True, True, for_cpu_cooler=True),
        Fan(CARD_FAN, "GPU Fan 1", True, False),
        *more,
    )
    rig.connected(answer=False)
    return rig.session


def possible_pumps(session: Session) -> list[str]:
    return [f.identifier for f in session.fans_page().maybe_pumps]


def test_nothing_is_ticked_before_people_say_if_there_is_water(rig: Rig) -> None:
    session = asked(rig)
    page = session.fans_page()
    assert (page.water, ticked(session)) == ("ask", [])
    assert possible_pumps(session) == ["p"]
    assert page.pump_note == Message(
        "unknown",
        QUESTION,
        "For the CPU, the GPU or anything else, including AIO coolers. A pump must "
        "keep running, so no fans are selected until you answer.",
    )
    assert (page.next.note, page.next.enabled) == (
        "Answer the question about water cooling first.",
        False,
    )
    session.start_microphone()
    assert session.test_page().next.note.endswith("on the Fans page first.")
    session.tick("1", True)
    assert session.fans_page().next.enabled, "it is their choice"


def test_without_water_a_pump_header_has_a_fan_like_any_other(rig: Rig) -> None:
    session = asked(rig)
    session.answer_water("no")
    page = session.fans_page()
    assert (page.water, ticked(session)) == ("no", ["1", "2", "p"]), "only no card"
    assert [f.identifier for f in page.fans] == ["1", "2", "p", CARD_FAN]
    assert page.maybe_pumps == ()
    assert page.pump_note == Message("none", "Your PC has no water cooling.", "")
    assert page.next.enabled
    assert session.may_be_tested("p")
    session.tick("p", False)
    assert ticked(session) == ["1", "2"] and not session.may_be_tested("p")


def test_with_water_no_fan_is_ticked(rig: Rig) -> None:
    session = asked(rig)
    session.tick("1", True)
    session.answer_water("yes")
    page = session.fans_page()
    assert (page.water, ticked(session)) == ("yes", [])
    assert possible_pumps(session) == ["p"] and not session.may_be_tested("p")
    assert page.pump_note == Message(
        "none",
        "Your PC has water cooling.",
        "One of these may be the pump, which must keep running. Only select fans "
        "that you are sure about. If you are not sure, check in FanControl which "
        "one is which. Pumps often run above 2,000 RPM at an almost constant "
        "speed, but not always.",
    )
    assert (page.next.note, page.next.enabled) == (
        "Select at least one fan that is not the pump.",
        False,
    )
    session.tick("1", True)
    assert ticked(session) == ["1"] and session.fans_page().next.enabled


@pytest.mark.parametrize(("water", "air"), [("no", True), ("yes", False)])
def test_the_sound_test_hears_whether_there_is_water(
    rig: Rig, water: Literal["no", "yes"], air: bool
) -> None:
    rig.connected(answer=False)
    rig.session.answer_water(water)
    rig.session.tick("a", True)
    rig.listen()
    rig.session.start_test()
    rig.until(lambda: rig.plan is not None)
    assert rig.plan is not None and rig.plan.air_cooled is air
    assert ("p" in rig.plan.fans) is air


@pytest.mark.parametrize("water", ["no", "yes"])
def test_the_steps_speak_of_a_pump_only_where_there_can_be_one(
    rig: Rig, water: Literal["no", "yes"]
) -> None:
    rig.connected(answer=False)
    rig.session.answer_water(water)
    text = rig.session.test_page().steps[1].text
    assert text.endswith("Fans you did not select keep running.")
    assert ("pump" in text) is (water == "yes")


CPU_PUMP = NotPump("p", "CPU pump", turned=False)


def answered_before(rig: Rig, *pumps: NotPump, water: bool = False) -> None:
    """In an earlier run. pumps: the possible ones that a "no" was about."""
    settings = Settings(water_cooled=water, water_fans=("1", "2", "p"), not_pumps=pumps)
    save_settings(settings, rig.folder / "settings.json")


def test_the_answer_is_remembered_and_can_be_changed(rig: Rig) -> None:
    answered_before(rig, CPU_PUMP)
    session = asked(rig)
    assert (session.fans_page().water, ticked(session)) == ("no", ["1", "2", "p"])
    session.answer_water("ask")
    assert (session.fans_page().water, ticked(session)) == ("ask", [])
    session.answer_water("yes")
    assert (session.fans_page().water, ticked(session)) == ("yes", [])


def test_a_no_says_nothing_of_a_pump_header_that_it_was_not_about(rig: Rig) -> None:
    answered_before(rig)
    session = asked(rig)
    assert (session.fans_page().water, ticked(session)) == ("ask", [])
    assert possible_pumps(session) == ["p"]
    session.answer_water("no")
    assert load_settings(rig.folder / "settings.json").not_pumps == (CPU_PUMP,)
    session.connect()
    rig.until(lambda: session.status().lamp == "own")
    assert session.fans_page().water == "no", "only once"


def test_a_no_about_the_cpu_is_kept_where_nothing_speaks_of_a_pump(rig: Rig) -> None:
    answered_before(rig)
    rig.link = OrdinaryLink(
        Fan("1", "Fan #1", True, False),
        Fan("2", "CPU Fan", True, False, for_cpu_cooler=True),
    )
    rig.connected(answer=False)
    assert rig.session.fans_page().water == "no"
    assert ticked(rig.session) == ["1", "2"]


def test_a_no_about_the_cpu_says_nothing_of_a_pump_that_is_only_shown(
    rig: Rig,
) -> None:
    answered_before(rig)
    rig.link = OrdinaryLink(Fan("1", "Fan #1", True, False))
    shown = PossiblePump("/usb/cooler/fan/0", "Some Cooler Pump", 2500.0)
    rig.link.pumps = [shown]
    rig.connected(answer=False)
    session = rig.session
    assert (session.fans_page().water, ticked(session)) == ("ask", [])
    session.answer_water("no")
    assert (session.fans_page().water, ticked(session)) == ("no", ["1"])
    rig.link.pumps = [replace(shown, name="Another Cooler Pump")]
    session.connect()
    rig.until(lambda: session.fans_page().water == "ask")


def test_a_pump_that_is_only_shown_and_does_not_turn_is_no_question(rig: Rig) -> None:
    """Boards show such a speed for a header without anything on it."""
    answered_before(rig)
    rig.link = OrdinaryLink(Fan("1", "Fan #1", True, False))
    still = PossiblePump("/board/fan/6", "Some Board Pump Fan", 0.0)
    rig.link.pumps = [still]
    rig.connected(answer=False)
    rig.read(2)
    assert rig.session.fans_page().water == "no"
    rig.link.pumps = [replace(still, rpm=2500.0)]
    rig.read(2)
    assert rig.session.fans_page().water == "ask"
    rig.session.answer_water("no")
    for rpm in (0.0, 2500.0):
        rig.link.pumps = [replace(still, rpm=rpm)]
        rig.read(2)
        assert rig.session.fans_page().water == "no"


def test_another_name_of_a_pump_header_brings_the_question_back(rig: Rig) -> None:
    """Such as "AIO pump", once people have built one in."""
    session = asked(rig)
    session.answer_water("no")
    session.tick("p", True)
    fans = [replace(f, name="AIO pump") if f.maybe_pump else f for f in rig.link.fans()]
    rig.link = OrdinaryLink(*fans)
    session.connect()
    rig.until(lambda: session.fans_page().water == "ask")
    assert ticked(session) == [], "what was selected after the no counts no more"
    assert not session.fans_page().next.enabled
    assert possible_pumps(session) == ["p"]


def test_a_header_that_showed_no_speed_and_then_does_is_asked_about_once(
    rig: Rig,
) -> None:
    session = asked(rig)
    session.answer_water("no")
    rig.read(3)
    assert session.fans_page().water == "no", "a fan without a signal stays one"
    for resting in (None, 0.0):
        rig.link.rpm = {"p": resting}
        rig.read(2)
        assert session.fans_page().water == "no"
    rig.link.rpm = {"p": 2600.0}
    rig.read(2)
    assert (session.fans_page().water, ticked(session)) == ("ask", [])
    rig.link.rpm = {"p": 0.0}
    rig.read(2)
    assert session.fans_page().water == "ask", "until somebody answers"
    session.answer_water("no")
    saved = load_settings(rig.folder / "settings.json").not_pumps
    assert saved == (replace(CPU_PUMP, turned=True),)
    for rpm in (2600.0, 0.0, 900.0, None, 2600.0):
        rig.link.rpm = {"p": rpm}
        rig.read(2)
        assert session.fans_page().water == "no", "it is settled"


def test_that_it_turned_is_never_taken_back(rig: Rig) -> None:
    session = asked(rig)
    rig.link.rpm = {"p": 2600.0}
    rig.read(2)
    session.answer_water("no")
    rig.link.rpm = {"p": 0.0}
    rig.read(2)
    session.answer_water("ask")
    session.answer_water("no")
    rig.link.rpm = {"p": 700.0}
    rig.read(2)
    assert session.fans_page().water == "no"


def test_a_selection_after_a_yes_does_not_say_that_it_turned(rig: Rig) -> None:
    """That was about another cooler, so a first speed after the next no is news."""
    session = asked(rig)
    session.answer_water("yes")
    session.tick("p", True)
    session.answer_water("no")
    rig.link.rpm = {"p": 0.0}
    rig.read(2)
    assert session.fans_page().water == "no"
    rig.link.rpm = {"p": 2600.0}
    rig.read(2)
    assert (session.fans_page().water, ticked(session)) == ("ask", [])


def test_a_speed_that_was_there_from_the_start_is_no_news(rig: Rig) -> None:
    """Before anything was read a second time, or a first."""
    session = asked(rig)
    rig.link.rpm = {"p": 2600.0}
    session.connect()
    rig.until(lambda: session.status().lamp == "own")
    session.answer_water("no")
    rig.read(2)
    assert session.fans_page().water == "no"


def test_a_test_that_makes_it_turn_is_not_disturbed(rig: Rig) -> None:
    rig.link.rpm = {"a": 800.0, "b": None, "p": 0.0}
    rig.ready()
    rig.link.rpm = {"a": 800.0, "b": None, "p": 1500.0}
    rig.session.start_test()
    rig.until(lambda: "Exhaust" in rig.session.test_page().title)
    readings = rig.session.readings
    assert readings is not None and readings.rpm["p"] == 1500
    assert rig.session.testing and rig.session.fans_page().water == "no"
    assert rig.plan is not None and rig.plan.air_cooled
    rig.finish(result_with(EXHAUST, INTAKE))
    rig.read(2)
    assert rig.session.fans_page().water == "ask", "once nothing runs any more"


@pytest.mark.parametrize("saved", [["p"], [["p", "CPU pump", True]], "p", None])
def test_an_answer_that_only_has_identifiers_is_asked_for_again(
    rig: Rig, saved: object
) -> None:
    known = {"water_cooled": False, "water_fans": ["1", "2", "p"], "not_pumps": saved}
    (rig.folder / "settings.json").write_text(json.dumps(known))
    assert asked(rig).fans_page().water == "ask"


def test_a_yes_about_the_cpu_counts_for_the_whole_pc(rig: Rig) -> None:
    answered_before(rig, water=True)
    session = asked(rig)
    assert (session.fans_page().water, ticked(session)) == ("yes", [])
    assert possible_pumps(session) == ["p"]


def test_a_fan_that_people_call_a_pump_later_brings_the_question_back(
    rig: Rig,
) -> None:
    session = asked(rig)
    session.answer_water("no")
    first, *others = rig.link.fans()
    renamed = replace(first, name="Loop pump", maybe_pump=True)
    rig.link = OrdinaryLink(renamed, *others)
    session.connect()
    rig.until(lambda: session.fans_page().water == "ask")
    assert possible_pumps(session) == ["1", "p"] and ticked(session) == []


def test_it_asks_too_where_all_headers_are_named_after_a_pump(rig: Rig) -> None:
    rig.link = OrdinaryLink(
        Fan("1", "Fan #1 / Pump", True, True), Fan("2", "Fan #2 / Pump", True, True)
    )
    rig.connected(answer=False)
    session = rig.session
    assert (session.fans_page().water, ticked(session)) == ("ask", [])
    session.answer_water("no")
    assert ticked(session) == ["1", "2"] and session.fans_page().next.enabled


@pytest.mark.parametrize("water", [True, False])
def test_a_fan_that_was_not_there_at_the_answer_brings_the_question_back(
    rig: Rig, water: bool
) -> None:
    session = asked(rig)
    session.answer_water("yes" if water else "no")
    known = load_settings(rig.folder / "settings.json")
    assert known == Settings(
        water_cooled=water,
        water_fans=("1", "2", "p"),
        not_pumps=() if water else (CPU_PUMP,),
    )

    rig.link = OrdinaryLink(*rig.link.fans(), Fan("3", "Fan #3", True, False))
    session.connect()
    rig.until(lambda: session.fans_page().water == "ask")
    assert ticked(session) == []
    session.answer_water("no")
    assert ticked(session) == ["1", "2", "p", "3"]


def test_a_fan_that_comes_and_goes_is_asked_about_only_once(rig: Rig) -> None:
    """Such as one that FanControl lists only while it turns."""
    session = asked(rig, Fan("3", "Fan #3", True, False))
    session.answer_water("no")
    for count in (3, 4):
        some = OrdinaryLink(*rig.link.fans()[:count])
        every = rig.link
        rig.link = some
        session.connect()
        rig.until(lambda some=some: session.status().lamp == "own")
        rig.until(lambda n=count: len(session.fans_page().fans) == n)
        session.answer_water("no")
        rig.link = every
        session.connect()
        rig.until(lambda: len(session.fans_page().fans) == 5)
        assert session.fans_page().water == "no"


def test_a_card_whose_fans_appear_is_no_reason_to_ask_again(rig: Rig) -> None:
    session = asked(rig)
    session.answer_water("no")
    card = Fan("/gpu-nvidia/0/control/2", "GPU Fan 2", True, False)
    rig.link = OrdinaryLink(*rig.link.fans(), card)
    session.connect()
    rig.until(lambda: len(session.fans_page().fans) == 5)
    assert session.fans_page().water == "no"


def test_nobody_asks_where_only_a_graphics_card_has_fans(rig: Rig) -> None:
    rig.link = OrdinaryLink(Fan(CARD_FAN, "GPU Fan 1", True, False))
    rig.connected(answer=False)
    page = rig.session.fans_page()
    assert (page.water, page.pump_note) == ("", None)
    assert page.next.note == "Select at least one fan."


def test_a_graphics_card_that_fancontrol_does_not_read(rig: Rig) -> None:
    unseen = "Your graphics card's fans are not shown."
    rig.link.gaps = [
        Finding("card-fans", "test", unseen, ("GPU",)),
        Finding("memory", "protect", "Something else.", ("Memory",)),
    ]
    rig.connected()
    assert rig.session.fans_page().unused == (
        f"Not listed because it looks unused: System Fan #2. {unseen}"
    )


def test_the_unit_and_the_colours_are_remembered(rig: Rig) -> None:
    rig.connected(answer=False)
    rig.session.choose_unit("fahrenheit")
    rig.session.choose_colours("dark")
    assert rig.session.status().detail == "CPU 113 °F · GPU 104 °F"
    assert (rig.session.temperature_unit, rig.session.colours) == ("fahrenheit", "dark")
    saved = load_settings(rig.folder / "settings.json")
    assert saved == Settings("fahrenheit", None, "dark")


# Moving around


def test_the_rail_shows_what_is_done(rig: Rig) -> None:
    rig.connected()
    session = rig.session
    assert [(s.page, s.label) for s in session.rail()] == [
        ("start", "Start"),
        ("fans", "Fans"),
        ("microphone", "Microphone"),
        ("test", "Sound test"),
        ("results", "Results"),
        ("cooling", "Cooling test"),
        ("curves", "Curves"),
    ]
    groups = [s.group for s in session.rail()]
    assert groups == ["Find the hum"] * 5 + ["Make it quiet"] * 2
    assert [s.state for s in session.rail()] == ["current", *["later"] * 6]
    assert [s.page for s in session.rail() if not s.enabled] == ["cooling", "curves"]
    assert not any(s.running for s in session.rail())
    rig.listen()
    session.show("test")
    states = [s.state for s in session.rail()]
    assert states == ["done", "done", "done", "current", "later", "later", "later"]


def test_the_fans_are_done_once_people_have_gone_on(rig: Rig) -> None:
    rig.connected()
    rig.session.show("fans")
    rig.session.show_next()
    states = [s.state for s in rig.session.rail()][:4]
    assert states == ["done", "done", "current", "later"]


def test_every_step_can_be_looked_at(rig: Rig) -> None:
    session = rig.session
    session.show("results")
    page = session.results_page()
    assert (page.title, page.rows, page.can_save) == ("No results yet", (), False)
    session.show("test")
    assert session.test_page().next.note == "Looking for FanControl..."


def test_back_goes_one_step_back(rig: Rig) -> None:
    session = rig.session
    session.show("test")
    visited: list[Page] = []
    for _ in range(4):
        session.back()
        visited.append(session.page)
    assert visited == ["microphone", "fans", "start", "start"]
    session.show("fans")
    session.show("live")
    session.back()
    assert session.page == "fans"


def test_the_spectrum_is_quick_only_while_it_is_looked_at(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It takes the processor time that a test should not be disturbed by."""
    seen: list[bool] = []

    def pause(took_s: float, *, watched: bool) -> float:
        seen.append(watched)
        return 0.01

    monkeypatch.setattr(microphones, "pause_after", pause)
    rig.ready()
    pages: tuple[tuple[Page, bool], ...] = (("live", True), ("test", False))
    for page, watched in pages:
        rig.session.show(page)
        rig.session.pump()
        seen.clear()
        rig.until(lambda: len(seen) > 2)
        assert seen[-1] is watched


# The sound test


def test_before_the_test(rig: Rig) -> None:
    rig.connected()
    page = rig.session.test_page()
    assert not page.running
    assert page.title == "What happens in the sound test"
    assert page.text == (
        "The test takes about 14 to 30 minutes for 2 fans and runs automatically. "
        "The time depends on how often the PC needs to cool down. "
        "Pause any large file copies or downloads."
    )
    assert [s.time for s in page.steps] == [
        "1 minute",
        "Most of the test",
        "6 to 13 minutes each",
        "15 seconds",
    ]
    assert page.steps[1].title == "Then they stop for minutes at a time"
    assert page.steps[1].text == "Fans you did not select keep running."
    assert page.steps[2].text.startswith(
        "Exhaust and Intake. When the PC needs cooling"
    )
    assert page.next.label == "Start the sound test"
    assert page.next.note == "Start listening on the Microphone page first."
    assert not page.next.enabled


def test_the_time_for_each_fan_is_known_before_one_is_selected(rig: Rig) -> None:
    rig.connected()
    for fan in ("a", "b"):
        rig.session.tick(fan, False)
    assert rig.session.test_page().steps[2].time == "6 to 13 minutes"


def test_a_test_from_start_to_saved(rig: Rig) -> None:
    rig.begin_test()
    session = rig.session
    assert session.testing
    page = session.test_page()
    assert page.running
    assert page.title == "Measuring Exhaust at 45%"
    assert page.fans[0].message.text == "Now at 45%, 800 RPM"
    assert page.minutes_left is not None
    status = session.status()
    assert (status.lamp, status.text) == ("test", "Under test")
    assert status.detail == "CPU 45 °C · GPU 40 °C"
    assert rig.plan == SoundTestPlan(("a", "b"), "webcam", air_cooled=True)

    rig.finish_fan(result_with(EXHAUST, remaining=["b"]))
    rig.until(lambda: len(rig.saved) == 1)
    assert rig.saved[0][1] is None
    assert session.testing, "a crash now would lose nothing"

    whole = result_with(EXHAUST, INTAKE)
    rig.finish_fan(whole)
    rig.finish(whole)
    assert session.page == "results"
    rig.until(lambda: session.results_page().saved != "")
    results = session.results_page()
    assert results.title == "1 of your 2 fans hums"
    assert results.measured == "Measured today with HD Webcam"
    assert results.saved == "Saved as Results 28 December."
    assert results.saved_file == str(rig.folder / "Results 28 December.json")
    assert not results.can_save
    assert results.next is None
    assert [path for _, path in rig.saved] == [None, Path(results.saved_file)]
    assert session.status().lamp == "own"


HEAT = HeatHistory(
    (0, 60), (PartHeat("CPU", 75, (45, 60)),), (HeatPhase("off", 0, 60),)
)


def with_heat(result: SoundTestResult) -> SoundTestResult:
    return replace(result, profile=replace(result.profile, temperatures=HEAT))


def test_the_temperatures_of_a_test_from_its_start_to_the_results(rig: Rig) -> None:
    session = rig.session
    assert session.temperatures() is None
    rig.begin_test()
    chart = session.temperatures()
    assert chart is not None and chart.lines == ()
    assert rig.plan is not None and rig.plan.on_heat is not None
    rig.plan.on_heat(HEAT)
    session.pump()
    chart = session.temperatures()
    assert chart is not None and chart.lines[0].reading == "60 °C"
    assert (chart.present, chart.until) == ("Selected fans stopped", 5)
    session.choose_unit("fahrenheit")
    chart = session.temperatures()
    assert chart is not None and chart.lines[0].reading == "140 °F"
    rig.finish(with_heat(result_with(EXHAUST, INTAKE)))
    chart = session.temperatures()
    assert chart is not None and (chart.present, chart.until) == ("", 1)
    assert chart.spoken.startswith("Temperatures during the test, 1 minute.")
    assert session.temperatures() is chart


def test_a_result_from_before_temperatures_were_kept_has_no_chart(rig: Rig) -> None:
    rig.latest = SavedResult(result_with(EXHAUST), rig.folder / "Results.json")
    rig.connected()
    assert rig.session.results_page().rows != ()
    assert rig.session.temperatures() is None


def test_a_test_that_measured_nothing_does_not_show_an_older_chart(rig: Rig) -> None:
    rig.latest = SavedResult(
        with_heat(result_with(EXHAUST)), rig.folder / "Results.json"
    )
    rig.begin_test()
    rig.session.stop_test()
    rig.until(lambda: not rig.session.testing)
    assert rig.session.results_page().text == "Nothing was measured."
    assert rig.session.temperatures() is None


def test_one_fans_page(rig: Rig) -> None:
    rig.latest = SavedResult(result_with(INTAKE, EXHAUST), rig.folder / "old.json")
    rig.session.start()
    rig.until(lambda: rig.session.page == "results")
    row = rig.session.results_page().rows[0]
    rig.session.show_fan(row.index)
    assert rig.session.page == "fan"
    assert rig.session.fan_page().title == "Exhaust hums at 45 to 55%"
    current = [s.page for s in rig.session.rail() if s.state == "current"]
    assert current == ["results"]
    rig.session.back()
    assert rig.session.page == "results"
    rig.session.show_fan(-1)
    assert rig.session.page == "results"


def test_a_result_that_cannot_be_saved_can_be_tried_again(rig: Rig) -> None:
    rig.save_error = PermissionError("no access")
    rig.begin_test()
    rig.finish(result_with(EXHAUST, INTAKE))
    rig.until(lambda: rig.session.results_page().can_save)
    page = rig.session.results_page()
    assert page.saved == "Could not save: no access"
    rig.save_error = None
    rig.session.save_result()
    rig.until(lambda: rig.session.results_page().saved_file is not None)
    assert not rig.session.results_page().can_save


def test_looking_for_a_better_place(rig: Rig) -> None:
    rig.begin_test()
    session = rig.session
    assert session.test_page().place is None
    title, found = (
        "The fans are too quiet at this position",
        "The fans are quiet.",
    )
    now = Place(
        "Put the webcam closer to the PC.",
        0.2,
        good=False,
        can_go_on=True,
        hint="",
        minutes_left=1,
    )
    rig.on_progress(Progress("place", title, 2, 39, found, place=now))
    rig.until(lambda: session.test_page().place is not None)
    page = session.test_page()
    assert (page.title, page.text) == (title, found)
    assert page.place is not None
    assert (page.place.advice, page.place.good_from) == (now.advice, 0.6)
    assert page.place.waits == (
        "The selected fans run at full speed on purpose while you move the "
        "microphone, for 1 more minute at most."
    )
    assert rig.plan is not None and rig.plan.wishes is not None
    session.check_place()
    session.go_on_anyway()
    assert [rig.plan.wishes.get() for _ in range(2)] == ["check", "go on"]
    session.stop_test()
    assert session.test_page().place is None


def test_the_pairs_at_the_end_can_be_skipped(rig: Rig) -> None:
    rig.begin_test()
    session = rig.session
    assert not session.test_page().can_skip
    rig.on_progress(Progress("pair", "Listening to A and B together", 38, 40))
    rig.until(lambda: session.test_page().can_skip)
    session.skip_pairs()
    assert rig.plan is not None and rig.plan.wishes is not None
    assert rig.plan.wishes.get() == "skip"
    session.stop_test()
    assert not session.test_page().can_skip


def test_stopping_before_a_fan_is_finished(rig: Rig) -> None:
    rig.begin_test()
    rig.session.stop_test()
    page = rig.session.test_page()
    assert page.stopping
    assert (page.title, page.text) == (
        "Stopping",
        "Restoring your fan settings.",
    )
    assert rig.session.status().text == "Restoring"
    rig.until(lambda: not rig.session.testing)
    assert rig.session.page == "results"
    page = rig.session.results_page()
    assert (page.title, page.text) == (
        "You stopped the test",
        "Nothing was measured.",
    )
    assert page.messages == (Message("good", "", BACK),)
    assert (page.next, page.again, page.rows) == (Next("Start again"), "", ())
    assert rig.saved == []


def test_stopping_keeps_the_finished_fans_and_offers_the_others(rig: Rig) -> None:
    rig.begin_test()
    partial = result_with(EXHAUST, remaining=["b"])
    rig.finish_fan(partial)
    partial = stopped(partial)
    rig.outcome = partial
    rig.session.stop_test()
    rig.until(lambda: not rig.session.testing)
    assert rig.session.page == "results"
    page = rig.session.results_page()
    assert (page.title, page.messages) == (
        "You stopped the test",
        (Message("good", "", BACK),),
    )
    assert [r.verdict for r in page.rows] == ["hums", "not-tested"]
    assert page.next == Next("Test the remaining fan", "About 8 to 16 minutes")
    rig.until(lambda: rig.session.results_page().saved_file is not None)

    rig.outcome = None
    rig.session.resume_test()
    rig.until(lambda: rig.session.testing)
    assert rig.session.page == "test"
    rig.until(lambda: rig.plan is not None and rig.plan.earlier is not None)
    assert rig.plan is not None
    assert rig.plan.earlier == partial
    assert rig.plan.still_to_test == ("b",)
    assert rig.session.test_page().fans[0].message.text == "Hums at 45 to 55%"
    rig.finish(result_with(EXHAUST, INTAKE))
    rig.until(lambda: len(rig.saved) == 3)
    paths = [path for _, path in rig.saved]
    assert paths == [None, *[rig.folder / "Results 28 December.json"] * 2]


HOT = "The test stopped because the CPU got too hot. Close demanding programs."
DEAF = "The microphone picked up almost no difference. Put the webcam closer to the PC."


def stopped(result: SoundTestResult) -> SoundTestResult:
    return ended(result, "You stopped the test.", "stop")


def ended(result: SoundTestResult, why: str, by: str) -> SoundTestResult:
    return replace(result, profile=replace(result.profile, ended=why, ended_by=by))


def test_results_open_however_a_test_ends(rig: Rig) -> None:
    rig.begin_test()
    rig.session.show("live")
    result = ended(result_with(remaining=["a", "b"]), HOT, "heat")
    rig.finish(SoundTestError(HOT, result))
    assert rig.session.page == "results"
    page = rig.session.results_page()
    assert page.title == "The test stopped: the CPU got too hot"
    assert page.messages == (
        Message("problem", "", f"{BACK} Close demanding programs."),
    )
    assert [r.verdict for r in page.rows] == ["not-tested", "not-tested"]
    assert (page.next, page.again) == (Next("Start again"), "")
    rig.until(lambda: rig.session.results_page().saved != "")
    assert [r for r, _ in rig.saved] == [result]
    before = rig.session.test_page()
    assert len(before.steps) == 4 and before.next == Next("Start the sound test")


def test_after_a_test_that_heard_nothing_the_microphone_is_next(rig: Rig) -> None:
    rig.begin_test()
    session = rig.session
    result = ended(result_with(remaining=["a", "b"]), DEAF, "microphone")
    rig.finish(SoundTestError(DEAF, result, by_microphone=True))
    page = session.results_page()
    assert (
        page.title == "The test stopped: the microphone picked up almost no difference"
    )
    assert page.messages == (
        Message("problem", "", f"{BACK} Put the webcam closer to the PC."),
    )
    assert page.next == Next("Go to the Microphone page")
    assert page.again == "Start again"
    session.show_next()
    assert session.page == "microphone"
    session.show_next()
    assert session.page == "test" and not session.testing
    session.show_next()
    assert session.testing
    rig.until(lambda: rig.plan is not None)
    assert rig.plan is not None and rig.plan.earlier is None, "all of it afresh"


def test_a_test_that_heard_nothing_can_start_again_at_once(rig: Rig) -> None:
    rig.begin_test()
    result = ended(result_with(remaining=["a", "b"]), DEAF, "microphone")
    rig.finish(SoundTestError(DEAF, result, by_microphone=True))
    rig.session.resume_test()
    assert rig.session.testing and rig.session.page == "test"


def test_a_microphone_that_was_lost_comes_before_the_remaining_fans(rig: Rig) -> None:
    rig.begin_test()
    session = rig.session
    result = ended(result_with(EXHAUST, remaining=["b"]), DEAF, "microphone")
    rig.finish(SoundTestError(DEAF, result, by_microphone=True))
    page = session.results_page()
    assert page.next == Next("Go to the Microphone page")
    assert page.again == "Test the remaining fan"
    session.show_next()
    assert session.microphone_page().next.label == "Test the remaining fan"


def test_a_test_with_nothing_measured_does_not_hide_the_last_result(rig: Rig) -> None:
    rig.latest = SavedResult(result_with(EXHAUST, INTAKE), rig.folder / "old.json")
    rig.begin_test()
    rig.finish(SoundTestError(HOT))
    page = rig.session.results_page()
    assert page.title == "The test stopped: the CPU got too hot"
    assert page.text == "Nothing was measured."
    assert page.next == Next("Start again")
    assert rig.saved == []
    rig.session.show("fans")
    rig.session.show("results")
    assert rig.session.results_page().title == "1 of your 2 fans hums"


def test_after_the_heat_the_test_waits_for_a_cooler_pc(rig: Rig) -> None:
    rig.begin_test()
    rig.link.cpu_c = 84
    rig.finish(SoundTestError(HOT))

    def following() -> Next:
        page = rig.session.results_page()
        assert page.next is not None
        return page.next

    rig.until(lambda: not following().enabled)
    assert following().label == "Start again" and "below 80 °C" in following().note


@pytest.mark.parametrize(
    "outcome",
    [
        result_with(EXHAUST, INTAKE),
        SoundTestError("You stopped the test.", stopped(result_with(EXHAUST, INTAKE))),
        SoundTestError(HOT, ended(result_with(EXHAUST, INTAKE), HOT, "heat")),
    ],
    ids=["finished", "stopped", "fault"],
)
def test_lets_go_of_the_microphone_once_all_fans_are_tested(
    rig: Rig, outcome: SoundTestResult | Exception
) -> None:
    rig.begin_test()
    rig.finish(outcome)
    rig.until(lambda: rig.opened[0].stopped)
    rig.until(lambda: rig.session.microphone_page().state == "off")
    assert microphone_step(rig) == "done", "it was heard, and nothing is left to do"
    rig.session.start_microphone()
    rig.until(lambda: len(rig.opened) == 2)
    rig.until(lambda: rig.session.microphone_page().state == "on")
    assert microphone_step(rig) == "later", "it has to be heard again"


def test_a_fault_after_the_last_fan_lets_go_of_the_microphone_too(rig: Rig) -> None:
    rig.begin_test()
    rig.finish_fan(result_with(EXHAUST, INTAKE))
    rig.finish(ZeroDivisionError("oops"))
    rig.until(lambda: rig.opened[0].stopped)
    assert microphone_step(rig) == "done"


@pytest.mark.parametrize(
    "outcome",
    [
        SoundTestError(HOT, ended(result_with(EXHAUST, remaining=["b"]), HOT, "heat")),
        SoundTestError(HOT, ended(result_with(remaining=["a", "b"]), HOT, "heat")),
        SoundTestError(HOT),
    ],
    ids=["one left", "all left", "nothing measured"],
)
def test_keeps_the_microphone_while_fans_are_left_to_test(
    rig: Rig, outcome: Exception
) -> None:
    rig.begin_test()
    rig.finish(outcome)
    assert rig.session.microphone_page().state == "on"
    assert not rig.opened[0].stopped
    assert microphone_step(rig) == "done"


def test_another_microphone_has_to_be_heard_first(rig: Rig) -> None:
    rig.devices = [WEBCAM, UMIK]
    rig.begin_test()
    rig.finish(result_with(EXHAUST, INTAKE))
    rig.until(lambda: rig.session.microphone_page().state == "off")
    rig.session.choose_device(1)
    assert microphone_step(rig) == "later"


def microphone_step(rig: Rig) -> str:
    return next(s.state for s in rig.session.rail() if s.page == "microphone")


def test_never_says_the_fans_are_back_when_they_are_not(rig: Rig) -> None:
    rig.begin_test()
    text = "Your fans are still using the test config. Open FanControl."
    whole = result_with(EXHAUST, INTAKE)
    rig.finish(SoundTestError(text, whole, fans_back=False))
    (message,) = rig.session.results_page().messages
    assert message.fact == "Your fans are still using the test config."
    assert message.text.startswith("Open FanControl. AcoustiCurve keeps trying")
    rig.session.show("start")
    assert rig.session.fans_left == message, "until they are back"
    assert rig.session.status().lamp == "lost"
    assert rig.session.results_page().rows != ()


def test_says_why_and_that_the_fans_are_not_back(rig: Rig) -> None:
    rig.begin_test()
    lost = "Your fans are still using the test config. Open FanControl."
    result = ended(result_with(remaining=["a", "b"]), HOT, "heat")
    rig.finish(SoundTestError(lost, result, fans_back=False))
    page = rig.session.results_page()
    fans, why = page.messages
    assert fans.fact == "Your fans are still using the test config."
    assert page.title == "The test stopped: the CPU got too hot"
    assert (why.fact, why.text) == ("", "Close demanding programs.")
    assert page.next is not None and page.next.label == "Go to the Start page"
    rig.session.show_next()
    assert rig.session.page == "start"


def test_a_failure_nobody_foresaw_still_gives_the_fans_back(rig: Rig) -> None:
    rig.begin_test()
    partial = result_with(EXHAUST, remaining=["b"])
    rig.finish_fan(partial)
    rig.finish(ZeroDivisionError("oops"))
    assert rig.link.ends == 1
    page = rig.session.results_page()
    assert "oops" in page.messages[0].fact and len(page.rows) == 2
    assert page.next is not None and page.next.label == "Test the remaining fan"


def test_a_failure_nobody_foresaw_with_fans_that_do_not_come_back(rig: Rig) -> None:
    rig.begin_test()
    rig.link.never_ends = True
    rig.finish(ZeroDivisionError("oops"))
    (message,) = rig.session.results_page().messages
    assert message.fact == "Your fans are still using the test config."
    assert rig.session.status().lamp == "lost"


def test_says_when_a_restart_would_not_give_the_fans_back(rig: Rig) -> None:
    rig.link.restart_covered = False
    rig.begin_test()
    rig.finish(result_with(EXHAUST, INTAKE))
    assert rig.session.results_page().messages == (
        Message(
            "unknown",
            "",
            "If the PC restarts during a test, open AcoustiCurve again to restore "
            "your fan settings.",
        ),
    )


def test_nothing_changes_under_a_running_test(rig: Rig) -> None:
    rig.devices = [WEBCAM, UMIK]
    rig.begin_test()
    session = rig.session
    enabled = [s.page for s in session.rail() if s.enabled]
    assert enabled == ["test"]
    for page_open in ("test", "live"):
        session.show(page_open)
        assert [s.page for s in session.rail() if s.running] == ["test"]
    session.show("test")
    session.show("start")
    session.back()
    assert session.page == "test"
    session.choose_device(1)
    session.choose_kind("desk")
    session.stop_microphone()
    session.refresh_microphones()
    session.connect()
    session.tick("a", False)
    session.start_test()
    page = session.microphone_page()
    assert (page.real[0].chosen, page.kind, page.state) == (True, "webcam", "on")
    assert not rig.opened[0].stopped
    session.show("live")
    assert session.page == "live"
    session.back()
    assert session.page == "test"


# Opened again


def test_opened_again_it_starts_on_the_results(rig: Rig) -> None:
    path = rig.folder / "Results 1 December.json"
    result = result_with(EXHAUST, INTAKE)
    old = replace(result.profile, measured="2026-12-01T10:00")
    rig.latest = SavedResult(replace(result, profile=old), path)
    rig.session.start()
    rig.until(lambda: rig.session.page == "results")
    page = rig.session.results_page()
    assert page.measured == "Measured on 1 December with HD Webcam"
    assert (page.can_save, page.saved, page.saved_file) == (False, "", str(path))


def test_opening_does_not_pull_people_away(rig: Rig) -> None:
    rig.latest = SavedResult(result_with(EXHAUST), rig.folder / "old.json")
    rig.session.start()
    rig.session.show("microphone")
    rig.until(lambda: rig.session.results_page().rows != ())
    assert rig.session.page == "microphone"


def test_an_unfinished_result_can_be_finished_after_opening_again(rig: Rig) -> None:
    path = rig.folder / "Results 1 December.json"
    rig.latest = SavedResult(result_with(EXHAUST, remaining=["b"]), path)
    rig.connected()
    session = rig.session
    assert session.page == "results"
    page = session.results_page()
    note = "Start listening on the Microphone page first."
    assert page.next == Next("Test the remaining fan", note)
    session.resume_test()
    assert session.page == "microphone"
    rig.listen()
    assert session.microphone_page().next.label == "Test the remaining fan"
    session.show_next()
    assert session.testing
    rig.until(lambda: rig.plan is not None)
    rig.finish(result_with(EXHAUST, INTAKE))
    rig.until(lambda: len(rig.saved) == 1)
    assert rig.saved[0][1] == path


def test_a_remaining_fan_that_is_gone_is_not_offered(rig: Rig) -> None:
    gone = result_with(EXHAUST)
    profile = replace(gone.profile, remaining=[FanToTest("x", "Old fan")])
    rig.latest = SavedResult(replace(gone, profile=profile), rig.folder / "old.json")
    rig.ready()
    assert rig.session.results_page().next is None


def unfinished_from_another_day(rig: Rig, water: bool | None) -> Session:
    path = rig.folder / "Results 1 December.json"
    rig.latest = SavedResult(result_with(EXHAUST, remaining=["b"]), path)
    fans = () if water is None else ("a", "b", "p")
    pumps = (NotPump("p", "Pump", turned=True),) if water is False else ()
    answered = Settings(water_cooled=water, water_fans=fans, not_pumps=pumps)
    save_settings(answered, rig.folder / "settings.json")
    rig.connected(answer=False)
    rig.listen()
    rig.session.show("results")
    return rig.session


@pytest.mark.parametrize(
    ("water", "why", "here"),
    [
        (
            None,
            "Answer the question about water cooling on the Fans page first.",
            "Answer the question about water cooling first.",
        ),
        (
            True,
            "Select Intake on the Fans page first, unless it is the pump.",
            "Select Intake to continue, unless it is the pump.",
        ),
    ],
)
def test_the_remaining_fans_wait_until_nobody_can_mistake_a_pump_for_one(
    rig: Rig, water: bool | None, why: str, here: str
) -> None:
    session = unfinished_from_another_day(rig, water)
    page = session.results_page()
    assert (page.next, page.again) == (Next("Go to the Fans page", why), "")
    session.resume_test()
    assert not session.testing and session.page == "fans"
    session.show("results")
    session.show_next()
    assert session.page == "fans"
    assert session.fans_page().next == Next("Test the remaining fan", here, False)
    session.show_next()
    assert session.page == "fans" and not session.testing

    session.tick("b", True)
    assert session.fans_page().next == Next(
        "Test the remaining fan", "About 8 to 15 minutes", True
    )
    session.show_next()
    assert session.testing
    rig.until(lambda: rig.plan is not None)
    assert rig.plan is not None and rig.plan.earlier is not None
    assert rig.plan.fans == ("b",), "the finished one is not ticked, so it runs on"


def test_with_air_the_remaining_fans_are_tested_at_once(rig: Rig) -> None:
    session = unfinished_from_another_day(rig, False)
    assert session.results_page().next == Next(
        "Test the remaining fan", "About 8 to 16 minutes"
    )
    session.tick("b", False)
    page = session.results_page()
    assert page.next is not None and page.next.label == "Go to the Fans page"
    session.tick("b", True)
    session.show_next()
    rig.until(lambda: rig.plan is not None)
    assert rig.plan is not None and rig.plan.fans == ("a", "b")


def test_the_remaining_fans_wait_for_a_cool_pc_and_for_fancontrol(rig: Rig) -> None:
    """A press could do nothing there."""
    session = unfinished_from_another_day(rig, False)
    rig.link.cpu_c = 84.0
    rig.read(1)
    warm = session.results_page().next
    assert warm is not None and not warm.enabled
    assert (warm.label, warm.note) == (
        "Test the remaining fan",
        "You can start once the CPU is below 80 °C.",
    )
    rig.link.cpu_c = 45.0
    rig.read(1)
    cool = session.results_page().next
    assert cool is not None and cool.enabled

    rig.link.broken = True
    rig.ahead_s += 1
    rig.until(lambda: session.status().lamp == "lost")
    assert session.results_page().next == Next(
        "Test the remaining fan", "Start FanControl first.", False
    )


def test_saying_air_on_the_way_goes_on_with_the_remaining_fans(rig: Rig) -> None:
    session = unfinished_from_another_day(rig, None)
    session.show_next()
    session.answer_water("no")
    assert session.fans_page().next.enabled
    session.show_next()
    assert session.testing


def test_a_poor_microphone_comes_before_the_question(rig: Rig) -> None:
    result = ended(result_with(EXHAUST, remaining=["b"]), DEAF, "microphone")
    rig.latest = SavedResult(result, rig.folder / "old.json")
    rig.connected(answer=False)
    rig.listen()
    session = rig.session
    session.show("results")
    assert session.results_page().next == Next("Go to the Microphone page")
    session.show_next()
    why = "Answer the question about water cooling on the Fans page first."
    assert session.microphone_page().next == Next("Go to the Fans page", why)
    session.show_next()
    assert session.page == "fans"
    assert session.fans_page().next.label == "Test the remaining fan"


def test_what_is_left_is_reached_from_start_without_choosing_fans_again(
    rig: Rig,
) -> None:
    session = unfinished_from_another_day(rig, False)
    session.stop_microphone()
    rig.until(lambda: session.microphone_page().state == "off")
    session.resume_test()
    assert session.page == "microphone"
    session.show("start")
    assert session.start_page().next.label == "Set up the microphone"
    session.show_next()
    assert session.page == "microphone"
    assert session.microphone_page().next.label == "Test the remaining fan"
    session.back()
    assert session.page == "fans"
    assert session.fans_page().next.label == "Test the remaining fan"
    session.show_next()
    assert session.page == "microphone", "it does not listen yet"
    rig.listen()
    session.show_next()
    assert session.testing


def test_fans_and_microphone_both_missing_after_a_test_come_in_their_order(
    rig: Rig,
) -> None:
    rig.begin_test()
    rig.finish(SoundTestError(HOT))
    session = rig.session
    session.stop_microphone()
    session.tick("a", False)
    session.tick("b", False)
    rig.until(lambda: session.microphone_page().state == "off")
    following = session.results_page().next
    assert following is not None and following.label == "Go to the Fans page"
    session.show_next()
    session.tick("a", True)
    session.show_next()
    assert session.page == "microphone"


def test_nothing_finished_starts_afresh_by_the_usual_steps(rig: Rig) -> None:
    """Resuming with nothing left to resume does not skip what the page says."""
    session = unfinished_from_another_day(rig, False)
    session.stop_microphone()
    rig.until(lambda: session.microphone_page().state == "off")
    session.resume_test()
    rig.listen()
    session.show("fans")
    session.tick("b", False)
    session.show("microphone")
    assert session.microphone_page().next.label == "Go to the Fans page"
    session.show_next()
    assert session.page == "fans" and not session.testing


# The end


def test_closing_waits_for_the_fans(rig: Rig) -> None:
    rig.begin_test()
    rig.session.ask_to_close()
    assert rig.session.closing
    assert not rig.session.can_close
    rig.until(lambda: rig.session.can_close)
    assert rig.cancelled.is_set()


LEFT = Message(
    "problem",
    "Your fans are still using the test config.",
    "Help. AcoustiCurve keeps trying while this window is open. A background "
    "helper also keeps trying for about 10 minutes, even after you close the "
    "window.",
)
MAY_STAND = "Your fans may be stopped"


def loses_fancontrol(rig: Rig) -> None:
    """As the sound test reports it, at the first attempt that fails."""
    rig.on_progress(
        Progress("restoring", MAY_STAND, 9, 39, "Start FanControl now.", lost=True)
    )
    rig.until(lambda: rig.session.status().lamp == "lost")


@pytest.mark.parametrize("stopped_by_hand", [False, True])
def test_a_lost_fancontrol_is_said_while_the_test_still_ends(
    rig: Rig, stopped_by_hand: bool
) -> None:
    rig.begin_test()
    rig.hangs = True
    session = rig.session
    session.show("live")
    if stopped_by_hand:
        session.stop_test()
    loses_fancontrol(rig)
    assert session.testing and session.page == "test"
    page = session.test_page()
    assert (page.title, page.text) == (MAY_STAND, "Start FanControl now.")
    assert page.stopping and page.minutes_left is None
    assert session.status().text == "Fans may be stopped"
    assert session.status().detail == "Start FanControl now"
    rig.hangs = False
    rig.finish(result_with(EXHAUST, INTAKE))
    assert session.fans_left is None
    assert session.results_page().messages == (Message("good", "", BACK),)


def test_a_closing_window_says_that_the_fans_may_stand_still(rig: Rig) -> None:
    rig.begin_test()
    rig.hangs = True
    session = rig.session
    session.ask_to_close()
    loses_fancontrol(rig)
    assert session.fans_left == Message(
        "problem", f"{MAY_STAND}.", "Start FanControl now."
    )
    assert session.testing and not session.can_close
    session.ask_to_close()
    assert session.can_close, "the helper goes on trying"
    rig.hangs = False


def test_goes_on_trying_until_the_fans_are_back(rig: Rig) -> None:
    rig.begin_test()
    rig.link.never_ends = True
    rig.connect_error = FanControlError("FanControl isn't running.")
    rig.finish(ZeroDivisionError("oops"))
    session, tries = rig.session, rig.connects
    for _ in range(3):
        rig.until(lambda: not session._fans._connecting)  # so that the time counts
        rig.ahead_s += 6
        rig.until(lambda before=rig.connects: rig.connects > before)
        assert session.status().text == "Not connected", "it does not flicker"
        assert session.fans_left == LEFT
    assert rig.connects == tries + 3
    rig.until(lambda: not session._fans._connecting)
    rig.connect_error = None
    rig.ahead_s += 6
    rig.until(lambda: session.fans_left is None)
    assert session.results_page().messages[0] == Message("good", "", BACK)
    assert session.status().lamp == "own"


def test_a_closing_window_goes_once_the_fans_are_back(rig: Rig) -> None:
    rig.begin_test()
    rig.link.never_ends = True
    rig.finish(ZeroDivisionError("oops"))
    rig.session.ask_to_close()
    assert not rig.session.can_close
    rig.ahead_s += 6
    rig.until(lambda: rig.session.can_close)


def test_without_a_lost_fan_nothing_connects_by_itself(rig: Rig) -> None:
    rig.connect_error = FanControlError("FanControl isn't running.")
    rig.session.start()
    rig.until(lambda: rig.session.status().lamp == "lost")
    rig.ahead_s += 60
    for _ in range(20):
        rig.session.pump()
        time.sleep(0.002)
    assert rig.connects == 1


def test_closing_says_that_the_fans_did_not_come_back(rig: Rig) -> None:
    rig.begin_test()
    rig.link.never_ends = True
    rig.outcome = ZeroDivisionError("oops")
    session = rig.session
    session.ask_to_close()
    session.ask_to_close()  # still waiting for the fans, so this does not count
    rig.until(lambda: not session.testing)
    assert session.closing
    assert session.fans_left == LEFT
    assert not session.can_close
    session.pump()
    assert not session.can_close
    session.ask_to_close()
    assert session.can_close


def test_closing_later_says_once_more_that_the_fans_are_not_back(rig: Rig) -> None:
    rig.begin_test()
    rig.link.never_ends = True
    rig.finish(ZeroDivisionError("oops"))
    session = rig.session
    assert session.results_page().messages == (session.fans_left,) == (LEFT,)
    session.ask_to_close()
    assert not session.can_close
    session.ask_to_close()
    assert session.can_close


def test_connecting_again_gives_the_fans_back(rig: Rig) -> None:
    rig.begin_test()
    rig.link.never_ends = True
    rig.finish(ZeroDivisionError("oops"))
    rig.session.connect()
    rig.until(lambda: rig.session.status().lamp == "own")
    assert rig.session.fans_left is None
    assert rig.session.results_page().messages == (Message("good", "", BACK),)
    rig.session.ask_to_close()
    assert rig.session.can_close


STANDS = Message(
    "problem",
    "Exhaust does not spin, although FanControl is telling it to.",
    "Briefly set it to 100% in FanControl, then back to its curve.",
)


def test_a_fan_that_does_not_turn_after_the_test_is_not_called_back(rig: Rig) -> None:
    rig.begin_test()
    rig.link.stands_still = True
    session = rig.session
    rig.finish(result_with(EXHAUST, INTAKE))
    assert session.results_page().messages == (STANDS,)
    assert session.status().lamp == "own", "the settings are back"
    session.ask_to_close()
    assert session.can_close, "they have seen it"


def test_a_closing_window_says_that_a_fan_does_not_turn(rig: Rig) -> None:
    rig.begin_test()
    rig.link.stands_still = True
    session = rig.session
    session.ask_to_close()
    rig.until(lambda: not session.testing)
    assert session.fans_left == STANDS
    assert not session.can_close
    session.ask_to_close()
    assert session.can_close


def test_a_fan_that_does_not_turn_after_a_crash_is_named_at_the_start(rig: Rig) -> None:
    rig.connect_error = FansStandStillError(["Exhaust"])
    rig.connected()
    need = rig.session.start_page().needs[0]
    assert (need.message, need.button) == (STANDS, "try-again")
    assert rig.session.start_page().next.enabled
    rig.session.connect()
    rig.until(lambda: rig.session.start_page().needs[0].message.mark == "good")


def test_a_fan_that_does_not_turn_once_fancontrol_is_back_is_named(rig: Rig) -> None:
    rig.begin_test()
    rig.link.never_ends = True
    rig.finish(ZeroDivisionError("oops"))
    rig.connect_error = FansStandStillError(["Exhaust"])
    rig.ahead_s += 6
    rig.until(lambda: rig.session.fans_left is None)
    assert rig.session.results_page().messages == (STANDS,)


def test_a_window_that_is_gone_still_waits_for_the_fans_and_saves(rig: Rig) -> None:
    rig.begin_test()
    rig.outcome = result_with(EXHAUST, remaining=["b"])
    rig.session.close()
    assert rig.cancelled.is_set()
    assert rig.opened[0].stopped
    assert [r for r, _ in rig.saved] == [rig.outcome]


def test_closing_without_a_test_is_immediate(rig: Rig) -> None:
    rig.ready()
    rig.session.ask_to_close()
    assert rig.session.can_close


def humming(identifier: str, name: str) -> FanResult:
    """At nine times its speed, as every other one of the same kind."""
    fan = fan_result(identifier, name)
    steps = [
        replace(s, tones=[Tone(s.percent * 15 * 9 / 60, s.level_db - 10, 20)])
        for s in fan.steps
    ]
    return replace(fan, steps=steps, series=[Series(9.0, 17)])


def test_fans_can_be_checked_together_without_another_test(rig: Rig) -> None:
    both = humming("a", "Exhaust"), humming("b", "Intake")
    whole = result_with(*both)
    rig.begin_test()
    rig.finish(whole)
    session = rig.session
    offer = session.results_page().together
    assert offer is not None and offer.label == "Check fans together"
    assert "Exhaust and Intake" in offer.note and "minutes" in offer.note
    # The microphone is off by now, as the test was over.
    session.check_together()
    assert session.page == "microphone" and not session.testing
    rig.until(lambda: session.microphone_page().state == "off")
    rig.listen()
    session.show_next()
    assert session.testing and session.page == "test"
    rig.until(lambda: "Exhaust" in session.test_page().title)
    assert rig.plan is not None and rig.plan.fans == ("a", "b")
    assert rig.plan.still_to_test == () and rig.plan.earlier is whole
    pair = ListenedPair(("a", "b"), (80.0, 78.0), 180.0, 2.5, 8.0)
    rig.finish(replace(whole, profile=replace(whole.profile, pairs=[pair])))
    assert session.page == "results" and session.results_page().together is None


def test_a_check_that_ends_early_says_why_and_keeps_the_result(rig: Rig) -> None:
    whole = result_with(humming("a", "Exhaust"), humming("b", "Intake"))
    rig.begin_test()
    rig.finish(whole)
    rig.session.check_together()
    rig.until(lambda: rig.session.microphone_page().state == "off")
    rig.listen()
    rig.session.show_next()
    rig.finish(SoundTestError("The microphone is gone.", whole))
    page = rig.session.results_page()
    assert any("The microphone is gone." in m.text for m in page.messages)
    assert len(page.rows) == 2 and page.together is not None


def test_a_saved_result_can_be_checked_once_the_microphone_hears(rig: Rig) -> None:
    whole = result_with(humming("a", "Exhaust"), humming("b", "Intake"))
    rig.latest = SavedResult(whole, rig.folder / "Results.json")
    rig.connected()
    rig.until(lambda: rig.session.results_page().rows != ())
    rig.session.check_together()
    assert rig.session.page == "microphone"
    rig.session.back()
    assert rig.session.fans_page().next.label == "Check fans together"
    rig.session.show_next()
    assert rig.session.page == "microphone"
    rig.listen()
    assert rig.session.microphone_page().next.label == "Check fans together"
    rig.session.show_next()
    rig.until(lambda: rig.plan is not None)
    assert rig.plan is not None and rig.plan.still_to_test == ()
    rig.finish(whole)


def test_one_fan_is_not_checked_together(rig: Rig) -> None:
    rig.begin_test()
    rig.finish(result_with(humming("a", "Exhaust")))
    assert rig.session.results_page().together is None
