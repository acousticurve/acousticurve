import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import numpy as np
import pytest

from acousticurve.analysis import FanResult, StepResult
from acousticurve.audio.capture import MicrophoneError
from acousticurve.audio.devices import InputDevice
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.pulsing import Pulse
from acousticurve.fancontrol.model import (
    Fan,
    FanControlError,
    FanLink,
    Readings,
    Temperature,
    UnusedHeader,
)
from acousticurve.measure.model import (
    Progress,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
)
from acousticurve.profile.store import Profile
from acousticurve.settings import Settings, load_settings
from acousticurve.ui.services import LiveMicrophone, OnBlock, Services
from acousticurve.ui.session import Session
from acousticurve.ui.state import SHARED_MODE

RATE = 8000
DESK = InputDevice(1, "Blue Yeti", 1, RATE)
UMIK = InputDevice(2, "Umik-1  Gain: 18dB", 1, RATE)
CALIBRATION = '"Sens Factor =-18.0dB, SERNO: 0"\n10 6\n20000 6\n'


class FakeMicrophone:
    mode = "exclusive"
    rate = RATE

    def __init__(self, device: InputDevice, on_block: OnBlock) -> None:
        self.name = device.name
        self.on_block = on_block
        self.error: str | None = None
        self.stopped = False

    def record(self, seconds: float) -> tuple[Floats, int]:
        return np.zeros(int(seconds * RATE)), RATE

    def stop(self) -> None:
        self.stopped = True


class FakeLink:
    def __init__(self) -> None:
        self.ends = 0
        self.broken = False

    def fans(self) -> list[Fan]:
        return [Fan("a", "Exhaust", True, False), Fan("p", "Pump", True, True)]

    def unused_headers(self) -> list[UnusedHeader]:
        return [UnusedHeader("u", "System Fan #2")]

    def temperatures(self) -> list[Temperature]:
        return [Temperature("t", "CPU", 85)]

    def uses_fahrenheit(self) -> bool:
        return True

    def read(self) -> Readings:
        if self.broken:
            raise FanControlError("FanControl went away.")
        return Readings({"a": 800.0}, {"a": 50.0}, {"t": 45.0})

    def begin(self, fans: Sequence[str], percent: float) -> None: ...

    def set_percent(self, fan: str, percent: float) -> None: ...

    def end(self) -> None:
        self.ends += 1


class Rig:
    """Everything outside the window, under the test's control."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.devices = [DESK]
        self.link = FakeLink()
        self.opened: list[FakeMicrophone] = []
        self.connect_error: Exception | None = None
        self.open_error: Exception | None = None
        self.test_error: Exception | None = None
        self.save_error: Exception | None = None
        self.release = threading.Event()
        self.plan: SoundTestPlan | None = None
        self.cancelled = False
        self.steps: list[StepResult] = []
        self.session = Session(
            Services(
                list_microphones=lambda: self.devices,
                refresh_microphones=self.refresh,
                open_microphone=self.open,
                connect=self.connect,
                run_sound_test=self.run,
                save_profile=self.save,
                settings_path=folder / "settings.json",
            )
        )

    def refresh(self) -> list[InputDevice]:
        assert all(m.stopped for m in self.opened), "a stream was open"
        return self.devices

    def open(self, device: InputDevice, on_block: OnBlock) -> LiveMicrophone:
        if self.open_error is not None:
            raise self.open_error
        self.opened.append(FakeMicrophone(device, on_block))
        return self.opened[-1]

    def connect(self) -> FanLink:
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
        self.plan = plan
        on_progress(Progress("step", "Exhaust at 45 %", 3, 10))
        while not self.release.wait(0.005):
            if cancelled.is_set():
                self.cancelled = True
                raise SoundTestError("Test stopped.")
        if self.test_error is not None:
            raise self.test_error
        fan = FanResult("Exhaust", "a", self.steps, [], [], [], [], [])
        profile = Profile(microphone.name, plan.microphone_kind, "shared", None, [fan])
        return SoundTestResult(profile, {})

    def save(self, result: SoundTestResult) -> Path:
        if self.save_error is not None:
            raise self.save_error
        return self.folder / "result.json"

    def until(self, condition: Callable[[], bool]) -> None:
        deadline = time.monotonic() + 5
        while not condition():
            assert time.monotonic() < deadline, "it never happened"
            self.session.pump()
            time.sleep(0.002)

    def ready(self) -> None:
        self.session.start()
        self.until(lambda: self.session.fancontrol == "connected")
        self.until(lambda: self.session.microphone_state == "off")
        self.listen()

    def listen(self) -> None:
        self.session.start_microphone()
        self.until(lambda: self.session.microphone_state != "busy")

    def begin_test(self) -> None:
        self.ready()
        self.session.start_test()
        self.until(lambda: self.session.progress is not None)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    rig = Rig(tmp_path)
    yield rig
    rig.session.close()


def test_starting_opens_no_microphone(rig: Rig) -> None:
    rig.session.start()
    rig.until(lambda: rig.session.device == DESK)
    assert rig.session.kind == "desk"
    assert rig.opened == []


def test_lists_what_fancontrol_reports(rig: Rig) -> None:
    rig.session.start()
    rig.until(lambda: rig.session.readings is not None)
    assert [(c.fan.name, c.ticked) for c in rig.session.fans] == [
        ("Exhaust", True),
        ("Pump", False),
    ]
    assert [h.name for h in rig.session.unused] == ["System Fan #2"]
    assert rig.session.temperature_rows() == [("CPU", "113 °F", "185 °F")]
    rig.session.choose_unit("celsius")
    assert rig.session.temperature_rows() == [("CPU", "45 °C", "85 °C")]
    assert load_settings(rig.folder / "settings.json").temperature_unit == "celsius"


def test_without_fancontrol_one_can_try_again(rig: Rig) -> None:
    rig.connect_error = FanControlError()
    rig.session.start()
    rig.until(lambda: rig.session.fancontrol == "missing")
    assert rig.session.fancontrol_message == (
        "FanControl isn't running. Start it, then press Try again."
    )
    rig.connect_error = None
    rig.session.connect()
    assert rig.session.fancontrol == "connecting"
    rig.until(lambda: rig.session.fancontrol == "connected")


def test_losing_fancontrol_keeps_the_ticks(rig: Rig) -> None:
    rig.session.start()
    rig.until(lambda: rig.session.readings is not None)
    rig.session.tick("a", False)
    rig.link.broken = True
    rig.until(lambda: rig.session.fancontrol == "missing")
    assert rig.session.fancontrol_message == "FanControl went away."
    rig.link.broken = False
    rig.session.connect()
    rig.until(lambda: rig.session.fancontrol == "connected")
    assert [c.ticked for c in rig.session.fans] == [False, False]


def test_an_answer_is_not_overruled_by_a_guess(rig: Rig) -> None:
    rig.devices = [DESK, UMIK]
    rig.session.start()
    rig.until(lambda: rig.session.device is not None)
    rig.session.choose_device(1)
    assert rig.session.kind == "measurement"
    rig.session.choose_kind("webcam")
    rig.session.choose_device(0)
    assert rig.session.kind == "webcam"


def test_shows_what_the_microphone_hears(rig: Rig) -> None:
    rig.ready()
    rig.opened[0].on_block(np.full(2 * RATE, 0.01), False)
    rig.until(lambda: rig.session.live is not None)
    rig.session.stop_microphone()
    assert rig.session.live is None
    rig.until(lambda: rig.opened[0].stopped)


def test_choosing_another_device_moves_a_running_microphone(rig: Rig) -> None:
    rig.devices = [DESK, UMIK]
    rig.ready()
    rig.session.choose_device(1)
    rig.until(lambda: len(rig.opened) == 2 and rig.session.listening)
    assert [m.stopped for m in rig.opened] == [True, False]


def test_stopping_keeps_the_choice_between_two_of_one_name(rig: Rig) -> None:
    rig.devices = [DESK, InputDevice(5, DESK.name, 1, RATE)]
    rig.ready()
    rig.session.choose_device(1)
    rig.until(lambda: len(rig.opened) == 2 and rig.session.listening)
    rig.session.stop_microphone()
    rig.until(lambda: rig.session.microphone_state == "off")
    assert rig.session.device == rig.devices[1]


def test_refresh_closes_the_microphone_and_opens_it_again(rig: Rig) -> None:
    rig.ready()
    moved = InputDevice(7, DESK.name, 1, RATE)
    rig.devices = [UMIK, moved]
    rig.session.refresh_microphones()
    rig.until(lambda: len(rig.opened) == 2 and rig.session.listening)
    assert rig.session.device == moved


def test_refresh_without_the_old_microphone_opens_none(rig: Rig) -> None:
    rig.ready()
    rig.devices = [UMIK]
    rig.session.refresh_microphones()
    rig.until(lambda: rig.session.device == UMIK)
    assert rig.session.microphone_state == "off"
    assert len(rig.opened) == 1


def test_says_why_a_microphone_does_not_open(rig: Rig) -> None:
    rig.open_error = MicrophoneError("Could not open it.")
    rig.ready()
    assert rig.session.microphone_state == "off"
    assert rig.session.microphone_messages() == ["Could not open it."]
    rig.open_error = None
    rig.listen()
    assert rig.session.microphone_messages() == []


def test_unplugging_is_noticed(rig: Rig) -> None:
    rig.ready()
    rig.opened[0].error = "Unplugged?"
    rig.until(lambda: not rig.session.listening)
    assert rig.session.microphone_messages() == ["Unplugged?"]


def test_dba_takes_a_umik_its_file_and_the_tick(rig: Rig) -> None:
    file = rig.folder / "umik.txt"
    file.write_text(CALIBRATION)
    rig.devices = [UMIK, DESK]
    rig.ready()
    session = rig.session
    session.load_calibration(file)
    assert session.dba_offset is None
    session.confirm_volume(True)
    assert session.dba_offset == pytest.approx(94 + 18 + 3.01 + 18)
    session.choose_kind("webcam")
    assert session.dba_offset is None
    assert load_settings(rig.folder / "settings.json").calibration_file == str(file)


def test_the_calibration_changes_the_live_level(rig: Rig) -> None:
    rig.devices = [UMIK]
    rig.ready()
    sound = np.random.default_rng(1).normal(size=2 * RATE) * 0.01

    def level() -> float:
        rig.opened[0].on_block(sound, False)
        rig.until(lambda: rig.session.live is not None)
        assert rig.session.live is not None
        return rig.session.live.snapshot.level_db

    before = level()
    file = rig.folder / "umik.txt"
    file.write_text(CALIBRATION)
    rig.session.load_calibration(file)
    assert before - level() == pytest.approx(6)


def test_a_wrong_calibration_file_is_refused(rig: Rig) -> None:
    rig.session.load_calibration(rig.folder / "none.txt")
    assert rig.session.problem is not None
    assert "none.txt" in rig.session.problem
    assert rig.session.settings == Settings()


def test_a_test_from_start_to_saved(rig: Rig) -> None:
    rig.begin_test()
    session = rig.session
    assert session.testing
    assert session.progress is not None
    assert session.progress.message == "Exhaust at 45 %"
    assert rig.plan == SoundTestPlan(("a",), "desk")
    rig.release.set()
    rig.until(lambda: session.result is not None)
    assert not session.testing
    assert session.screen == "results"
    assert [v.name for v in session.views] == ["Exhaust"]
    assert session.result_messages() == [SHARED_MODE]
    session.save_result()
    rig.until(lambda: session.saved_message is not None)
    assert session.saved_message == f"Saved to {rig.folder / 'result.json'}"


def test_a_result_that_cannot_be_saved_can_be_tried_again(rig: Rig) -> None:
    rig.begin_test()
    rig.release.set()
    rig.until(lambda: rig.session.result is not None)
    rig.save_error = PermissionError("no access")
    rig.session.save_result()
    rig.until(lambda: rig.session.saved_message is not None)
    assert rig.session.saved_message == "Could not save: no access"
    assert rig.session.can_save


def test_stopping_a_test(rig: Rig) -> None:
    rig.begin_test()
    rig.session.stop_test()
    assert rig.session.stopping
    rig.until(lambda: not rig.session.testing)
    assert rig.cancelled
    assert rig.session.test_message == "Test stopped."
    assert rig.session.result is None
    assert rig.link.ends == 0


def test_a_failure_nobody_foresaw_still_gives_the_fans_back(rig: Rig) -> None:
    rig.begin_test()
    rig.test_error = ZeroDivisionError("oops")
    rig.release.set()
    rig.until(lambda: not rig.session.testing)
    assert rig.link.ends == 1
    assert rig.session.test_message is not None
    assert "oops" in rig.session.test_message


def test_nothing_changes_under_a_running_test(rig: Rig) -> None:
    rig.devices = [DESK, UMIK]
    rig.begin_test()
    session = rig.session
    session.show("setup")
    assert session.screen == "test"
    session.choose_device(1)
    session.stop_microphone()
    session.refresh_microphones()
    session.connect()
    session.start_test()
    assert session.device == DESK
    assert session.listening
    assert not rig.opened[0].stopped
    session.show("live")
    assert session.screen == "live"


def test_a_test_does_not_start_until_all_is_ready(rig: Rig) -> None:
    rig.session.start()
    rig.until(lambda: rig.session.fancontrol == "connected")
    rig.session.start_test()
    assert not rig.session.testing
    assert rig.session.why_not_start() is not None


def test_results_can_be_shown_only_when_there_are_some(rig: Rig) -> None:
    rig.session.show("results")
    assert rig.session.screen == "setup"


def test_closing_waits_for_the_fans(rig: Rig) -> None:
    rig.begin_test()
    rig.session.ask_to_close()
    assert rig.session.closing
    assert not rig.session.can_close
    rig.until(lambda: rig.session.can_close)
    assert rig.cancelled


def test_a_window_that_is_gone_still_waits_for_the_fans(rig: Rig) -> None:
    rig.begin_test()
    rig.session.close()
    assert rig.cancelled
    assert rig.opened[0].stopped


def test_closing_without_a_test_is_immediate(rig: Rig) -> None:
    rig.ready()
    rig.session.ask_to_close()
    assert rig.session.can_close


def test_results_suggest_the_unused_headers(rig: Rig) -> None:
    pulse = [Pulse(150, 2, 12)]
    rig.steps = [
        StepResult(p, p * 15, -60, 1, False, True, [], pulse) for p in (40, 45, 50)
    ]
    rig.begin_test()
    rig.release.set()
    rig.until(lambda: rig.session.result is not None)
    (suggestion,) = rig.session.views[0].worth_trying
    assert "System Fan #2" in suggestion
