"""The fans get full speed first, then the user's config, whatever else is at work."""

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest
from fake_cooling import no_cooling
from fake_fancontrol import EXHAUST, FakeFanControl, FakeStartup
from fake_link import nobody_checks

from acousticurve.audio.devices import InputDevice
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.thresholds import Thresholds
from acousticurve.fancontrol import restore
from acousticurve.fancontrol.link import FanControlLink
from acousticurve.fancontrol.model import FanLink
from acousticurve.measure.model import (
    Microphone,
    Progress,
    SoundTestPlan,
    SoundTestResult,
)
from acousticurve.measure.soundtest import SoundTest
from acousticurve.sensors.recorder import Recorder
from acousticurve.ui.demo_library import DemoLibrary
from acousticurve.ui.services import OnBlock, Services
from acousticurve.ui.session import Session

RATE = 48000
MICROPHONE = InputDevice(1, "Microphone (HD Webcam)", 1, RATE)


class SlowHelper:
    """It notices only after a while that it is not needed any more."""

    def stop(self) -> None:
        time.sleep(2)


class StuckMicrophone:
    """Once the fans run, no recording ends, and neither does switching it off."""

    name, mode, rate, error = MICROPHONE.name, "exclusive", RATE, None

    def __init__(self, on_block: OnBlock, release: threading.Event) -> None:
        self.on_block = on_block
        self.recording = threading.Event()
        self._release = release

    def record(self, seconds: float) -> tuple[Floats, int]:
        if seconds != 1:  # of the countdown
            self.recording.set()
            self._release.wait(30)
        return np.zeros(int(seconds * RATE)), RATE

    def stop(self) -> None:
        self._release.wait(30)


class App:
    def __init__(self, folder: Path) -> None:
        self.fake = FakeFanControl.with_config(folder / "theirs")
        link = FanControlLink(
            self.fake, folder / "work", FakeStartup(), lambda state_file: SlowHelper()
        )
        self.release = threading.Event()
        self.microphones: list[StuckMicrophone] = []

        def open_microphone(device: InputDevice, on_block: OnBlock) -> StuckMicrophone:
            self.microphones.append(StuckMicrophone(on_block, self.release))
            return self.microphones[-1]

        def save(result: SoundTestResult, path: Path | None) -> Path:
            self.release.wait(30)
            return folder / "result.json"

        self.session = Session(
            Services(
                list_microphones=lambda: [MICROPHONE],
                refresh_microphones=lambda: [MICROPHONE],
                open_microphone=open_microphone,
                connect=lambda told: link,
                run_sound_test=_run,
                check_position=nobody_checks,
                save_profile=save,
                load_latest=lambda: None,
                save_report=lambda place, result, said: None,
                cooling=no_cooling(),
                library=DemoLibrary(),
                recorder=Recorder(folder / "sensors.sqlite3"),
                settings_path=folder / "settings.json",
            )
        )

    def begin_test(self) -> None:
        session = self.session
        session.start()
        self.until(lambda: session.microphone_page().state == "off")
        self.until(lambda: bool(session.fans_page().fans))
        session.answer_water("no")
        session.start_microphone()
        self.until(lambda: session.microphone_page().state == "on")
        noise = np.random.default_rng(1).normal(size=2 * RATE) * 0.01
        self.microphones[0].on_block(noise, False)
        self.until(lambda: session.test_page().next.enabled)
        session.start_test()
        self.until(self.microphones[0].recording.is_set)
        assert not self.fans_are_back()

    def fans_run(self) -> bool:
        """At full speed, and Windows may end the app now: its helper does the rest."""
        return self.fake.values([EXHAUST])[EXHAUST] == 100

    def fans_are_back(self) -> bool:
        return self.fake.current_config() == self.fake.config

    def until(self, condition: Callable[[], bool]) -> None:
        deadline = time.monotonic() + 20
        while not condition():
            assert time.monotonic() < deadline
            self.session.pump()
            time.sleep(0.01)


def _run(
    link: FanLink,
    microphone: Microphone,
    plan: SoundTestPlan,
    on_progress: Callable[[Progress], None],
    cancelled: threading.Event,
) -> SoundTestResult:
    test = SoundTest(link, microphone, plan, Thresholds(), _fast_clock)
    return test.run(on_progress, cancelled)


def _fast_clock() -> float:
    """The test waits long for fans without a speed signal."""
    return 20 * time.monotonic()


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[App]:
    monkeypatch.setattr(restore, "_STANDS_S", 1.0)
    app = App(tmp_path)
    yield app
    app.release.set()
    app.session.close()


def test_the_fans_are_back_before_the_window_draws_that_it_closes(app: App) -> None:
    """Task Manager asks the window to close, and soon ends the app and its helper."""
    app.begin_test()
    asked = time.monotonic()
    app.session.ask_to_close()
    assert app.fans_run()
    assert time.monotonic() - asked < 1.3
    app.until(app.fans_are_back)
    assert time.monotonic() - asked < 5


@pytest.mark.parametrize("way", ["stop", "fault"])
def test_the_fans_come_back_at_once(app: App, way: str) -> None:
    app.begin_test()
    closes = threading.Thread(target=app.session.close)
    asked = time.monotonic()
    if way == "stop":
        app.session.stop_test()
    else:  # what follows a fault in the window
        closes.start()
    while not app.fans_run():
        assert time.monotonic() - asked < 1
        time.sleep(0.01)
    while not app.fans_are_back():
        assert time.monotonic() - asked < 5
        time.sleep(0.01)
    app.release.set()
    if closes.ident is not None:
        closes.join()  # the fixture closes the session too, and two at once cannot be
