"""All that the window does, without drawing any of it.

Every method and attribute here belongs to the window's own thread. Slow work goes to a
worker, and what follows from it waits for the next pump().
"""

import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from queue import SimpleQueue
from typing import Literal

from ..audio.calibration import Calibration, estimated_dba_offset, load_calibration
from ..audio.devices import InputDevice
from ..dsp.arrays import Floats
from ..fancontrol.model import Fan, FanLink, Readings, Temperature, UnusedHeader
from ..measure.model import (
    MicrophoneKind,
    Progress,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
)
from ..settings import Settings, load_settings, save_settings
from ..units import TemperatureUnit, format_temperature, shows_fahrenheit
from .live import LiveFrame, LiveView, make_frame
from .results import FanView, fan_view
from .services import LiveMicrophone, Services
from .state import (
    NO_FANCONTROL,
    FanChoice,
    choose_fans,
    guess_kind,
    microphone_notices,
    why_not_start,
)
from .worker import Action, Worker

type Screen = Literal["setup", "live", "test", "results"]
type MicrophoneState = Literal["off", "busy", "on"]
type FanControlState = Literal["connecting", "connected", "missing"]

_LIVE_EVERY_S = 0.1
_READ_EVERY_S = 1.0
_PATIENCE_S = 5.0
"""For a microphone or FanControl that hangs while the window closes."""


@dataclass(frozen=True)
class _Found:
    """What FanControl says once, on connecting."""

    link: FanLink
    fans: list[Fan]
    unused: list[UnusedHeader]
    temperatures: list[Temperature]
    fahrenheit: bool


class Session:
    def __init__(self, services: Services) -> None:
        self._services = services
        self._inbox: SimpleQueue[Action] = SimpleQueue()
        self._fan_worker = Worker("fancontrol", self._inbox)
        self._sound_worker = Worker("microphone", self._inbox)
        self.settings = Settings()
        self.screen: Screen = "setup"
        self.problem: str | None = None
        self.closing = False

        self.devices: list[InputDevice] = []
        self.device: InputDevice | None = None
        self.kind: MicrophoneKind | None = None
        self.microphone_state: MicrophoneState = "off"
        self.calibration: Calibration | None = None
        self.volume_confirmed = False
        self._answered = False
        self._microphone: LiveMicrophone | None = None
        self._microphone_error: str | None = None

        self.live: LiveFrame | None = None
        self._view: LiveView | None = None
        self._listener: threading.Thread | None = None
        self._closed = threading.Event()

        self.fancontrol: FanControlState = "connecting"
        self.fancontrol_message = ""
        self.fans: list[FanChoice] = []
        self.unused: list[UnusedHeader] = []
        self.readings: Readings | None = None
        self._found: _Found | None = None
        self._ticks: dict[str, bool] = {}
        self._reading = False
        self._next_reading = 0.0

        self.testing = False
        self.stopping = False
        self.progress: Progress | None = None
        self.test_message: str | None = None
        self.result: SoundTestResult | None = None
        self.result_offset: float | None = None
        self.views: list[FanView] = []
        self.can_save = False
        self.saved_message: str | None = None
        self._cancelled = threading.Event()

    def start(self) -> None:
        self.settings = load_settings(self._services.settings_path)
        if self.settings.calibration_file is not None:
            self._read_calibration(Path(self.settings.calibration_file))
        self._listener = threading.Thread(target=self._listen, daemon=True)
        self._listener.start()
        self.microphone_state = "busy"
        self._sound_worker.submit(
            self._services.list_microphones, self._listed, self._microphone_failed
        )
        self.connect()

    def pump(self) -> None:
        """Take in what the workers finished. Call it for every drawn frame."""
        while not self._inbox.empty():
            self._inbox.get()()
        self._watch_microphone()
        self._ask_for_readings()

    # Moving around

    def show(self, screen: Screen) -> None:
        if self.can_show(screen):
            self.screen = screen

    def can_show(self, screen: Screen) -> bool:
        if screen == "setup":
            return not self.testing
        return screen != "results" or self.result is not None

    # The microphone

    @property
    def listening(self) -> bool:
        return self.microphone_state == "on"

    @property
    def dba_offset(self) -> float | None:
        """What turns a level into dB(A), where that can be known."""
        if self.device is None:
            return None
        return estimated_dba_offset(
            self.device.name,
            self._used_calibration(),
            volume_confirmed=self.volume_confirmed,
        )

    def microphone_messages(self) -> list[str]:
        if self._microphone_error is not None:
            return [self._microphone_error]
        if self._microphone is None:
            return []
        snapshot = None if self.live is None else self.live.snapshot
        return microphone_notices(self._microphone.mode, snapshot)

    def choose_kind(self, kind: MicrophoneKind) -> None:
        if self.testing:
            return
        self.kind = kind
        self._answered = True
        if self.calibration is not None:
            self._new_view()

    def choose_device(self, index: int) -> None:
        if self.testing or self.microphone_state == "busy":
            return
        self._use_device(self.devices[index])
        if self.listening:
            self.start_microphone()

    def refresh_microphones(self) -> None:
        if self.testing or self.microphone_state == "busy":
            return
        old = self._let_go()
        name = None if old is None else old.name

        def refresh() -> list[InputDevice]:
            if old is not None:
                old.stop()
            return self._services.refresh_microphones()

        def refreshed(devices: list[InputDevice]) -> None:
            self._listed(devices)
            if self.device is not None and self.device.name == name:
                self.start_microphone()

        self._sound_worker.submit(refresh, refreshed, self._microphone_failed)

    def start_microphone(self) -> None:
        device = self.device
        if self.testing or self.microphone_state == "busy" or device is None:
            return
        old = self._let_go()

        def reopen() -> LiveMicrophone:
            if old is not None:
                old.stop()
            return self._services.open_microphone(device, self._hear)

        self._sound_worker.submit(reopen, self._opened, self._microphone_failed)

    def stop_microphone(self) -> None:
        if self.testing or self.microphone_state != "on":
            return
        old = self._let_go()
        if old is not None:
            # One that is gone may not stop either, which is of no use to people.
            self._sound_worker.submit(old.stop, self._stopped, self._stopped)

    def reset_peaks(self) -> None:
        if self._view is not None:
            self._view.reset_peaks()

    def load_calibration(self, path: Path) -> None:
        if self._read_calibration(path):
            self._remember(replace(self.settings, calibration_file=str(path)))
            self._new_view()

    def confirm_volume(self, confirmed: bool) -> None:
        self.volume_confirmed = confirmed

    def _listed(self, devices: list[InputDevice]) -> None:
        self.devices = devices
        self.microphone_state = "off"
        old = self.device
        same = [d for d in devices if old is not None and d.name == old.name]
        if old not in devices:
            self._use_device(next(iter(same or devices), None))

    def _stopped(self, _: str | None) -> None:
        self.microphone_state = "off"

    def _use_device(self, device: InputDevice | None) -> None:
        self.device = device
        if not self._answered:
            self.kind = None if device is None else guess_kind(device.name)

    def _let_go(self) -> LiveMicrophone | None:
        """Forget the microphone, for a worker to stop."""
        old, self._microphone = self._microphone, None
        self.microphone_state = "busy"
        self._microphone_error = None
        self._view = None
        self.live = None
        return old

    def _opened(self, microphone: LiveMicrophone) -> None:
        self._microphone = microphone
        self.microphone_state = "on"
        self._new_view()

    def _microphone_failed(self, message: str) -> None:
        self.microphone_state = "off"
        self._microphone_error = message

    def _watch_microphone(self) -> None:
        if self._microphone is None or (error := self._microphone.error) is None:
            return
        self._microphone_error = error
        if not self.testing:  # a running test has its own say about it
            self.stop_microphone()
            self._microphone_error = error

    def _used_calibration(self) -> Calibration | None:
        return self.calibration if self.kind == "measurement" else None

    def _read_calibration(self, path: Path) -> bool:
        try:
            self.calibration = load_calibration(path)
        except OSError, ValueError:
            self.problem = f"Could not read {path.name} as a calibration file."
            return False
        self.problem = None
        return True

    def _new_view(self) -> None:
        if self._microphone is None:
            return
        used = self._used_calibration()
        self.live = None
        self._view = LiveView(
            self._microphone.rate, None if used is None else used.correction_db
        )

    def _hear(self, samples: Floats, clipped: bool) -> None:
        """On the audio library's thread."""
        view = self._view
        if view is not None:
            view.add(samples, clipped)

    def _listen(self) -> None:
        """On a thread of its own, so that drawing never waits for a spectrum."""
        earlier: LiveFrame | None = None
        while not self._closed.wait(_LIVE_EVERY_S):
            view = self._view
            if view is None or (snapshot := view.snapshot()) is None:
                earlier = None
                continue
            earlier = make_frame(snapshot, earlier)
            self._show_live(view, earlier)

    def _show_live(self, view: LiveView, frame: LiveFrame) -> None:
        def show() -> None:
            if view is self._view:
                self.live = frame

        self._inbox.put(show)

    # FanControl

    def connect(self) -> None:
        if self.testing:
            return
        self.fancontrol = "connecting"

        def connect() -> _Found:
            link = self._services.connect()
            return _Found(
                link,
                link.fans(),
                link.unused_headers(),
                link.temperatures(),
                link.uses_fahrenheit(),
            )

        self._fan_worker.submit(connect, self._connected, self._lost)

    def tick(self, identifier: str, ticked: bool) -> None:
        if self.testing:
            return
        self._ticks[identifier] = ticked
        self.fans = choose_fans([c.fan for c in self.fans], self._ticks)

    def choose_unit(self, unit: TemperatureUnit) -> None:
        self._remember(replace(self.settings, temperature_unit=unit))

    def temperature_rows(self) -> list[tuple[str, str, str]]:
        """Name, reading, and where the fans go to full speed."""
        if self._found is None:
            return []
        fahrenheit = shows_fahrenheit(
            self.settings.temperature_unit, fancontrol=self._found.fahrenheit
        )
        now = self.readings
        return [
            (
                t.name,
                format_temperature(
                    None if now is None else now.temperatures.get(t.identifier),
                    fahrenheit=fahrenheit,
                ),
                format_temperature(t.limit_c, fahrenheit=fahrenheit),
            )
            for t in self._found.temperatures
        ]

    def _connected(self, found: _Found) -> None:
        self._found = found
        self.fans = choose_fans(found.fans, self._ticks)
        self.unused = found.unused
        self.fancontrol = "connected"
        self.fancontrol_message = ""
        self._next_reading = 0.0

    def _lost(self, message: str) -> None:
        self.fancontrol = "missing"
        self.fancontrol_message = message or NO_FANCONTROL
        self._found = None
        self.fans = []
        self.unused = []
        self.readings = None

    def _ask_for_readings(self) -> None:
        # During a test the connection is the test's alone.
        if self._found is None or self.testing or self._reading or self.closing:
            return
        if time.monotonic() < self._next_reading:
            return
        found = self._found
        self._reading = True

        def show(readings: Readings) -> None:
            self._reading = False
            self._next_reading = time.monotonic() + _READ_EVERY_S
            if found is self._found:
                self.readings = readings

        def lost(message: str) -> None:
            self._reading = False
            if found is self._found:
                self._lost(message)

        self._fan_worker.submit(found.link.read, show, lost)

    # The sound test

    def result_messages(self) -> list[str]:
        if self.result is None:
            return []
        return microphone_notices(self.result.profile.mode, None)

    def why_not_start(self) -> str | None:
        return why_not_start(
            connected=self.fancontrol == "connected",
            listening=self.listening,
            fans=self.fans,
        )

    def plan(self) -> SoundTestPlan:
        chosen = tuple(c.fan.identifier for c in self.fans if c.ticked)
        return SoundTestPlan(chosen, self.kind or "unknown")

    def start_test(self) -> None:
        microphone, found = self._microphone, self._found
        if self.testing or self.closing or self.why_not_start() is not None:
            return
        if microphone is None or found is None:
            return
        self.screen = "test"
        self.testing = True
        self.stopping = False
        self.progress = None
        self.test_message = None
        self._cancelled.clear()
        plan, offset = self.plan(), self.dba_offset

        def progressed(progress: Progress) -> None:
            self._inbox.put(lambda: self._progressed(progress))

        def run() -> SoundTestResult:
            try:
                return self._services.run_sound_test(
                    found.link, microphone, plan, progressed, self._cancelled.is_set
                )
            except SoundTestError:
                raise  # it has given the fans back
            except Exception:
                found.link.end()
                raise

        self._fan_worker.submit(
            run, lambda r: self._finished(r, offset), self._test_failed
        )

    def stop_test(self) -> None:
        if self.testing:
            self.stopping = True
            self._cancelled.set()

    def save_result(self) -> None:
        result = self.result
        if result is None or not self.can_save:
            return
        self.can_save = False
        self.saved_message = None

        def saved(path: Path) -> None:
            self.saved_message = f"Saved to {path}"

        def failed(message: str) -> None:
            self.can_save = True
            self.saved_message = f"Could not save: {message}"

        self._sound_worker.submit(
            lambda: self._services.save_profile(result), saved, failed
        )

    def _progressed(self, progress: Progress) -> None:
        self.progress = progress

    def _finished(self, result: SoundTestResult, offset: float | None) -> None:
        self.testing = self.stopping = False
        self.result = result
        # Without the correction in its levels, a result cannot be dB(A).
        self.result_offset = None if result.profile.calibration is None else offset
        self.views = [
            fan_view(fan, self.unused, self.result_offset)
            for fan in result.profile.fans
        ]
        self.can_save = True
        self.saved_message = None
        self.screen = "results"

    def _test_failed(self, message: str) -> None:
        self.testing = self.stopping = False
        self.test_message = message

    # The end

    def ask_to_close(self) -> None:
        """Go on drawing until can_close, so that people see what is waited for."""
        self.closing = True
        self.stop_test()

    @property
    def can_close(self) -> bool:
        return self.closing and not self.testing

    def close(self) -> None:
        """Stop everything. Waits for a test to give the fans back, however long."""
        self.closing = True
        self._cancelled.set()
        self._fan_worker.finish(None if self.testing else _PATIENCE_S)
        self._sound_worker.finish(_PATIENCE_S)
        self._closed.set()
        if self._listener is not None:
            self._listener.join()
        while not self._inbox.empty():
            self._inbox.get()()
        if self._microphone is not None:
            self._microphone.stop()
            self._microphone = None

    def _remember(self, settings: Settings) -> None:
        self.settings = settings
        try:
            save_settings(settings, self._services.settings_path)
        except OSError as error:
            self.problem = f"Could not save your settings: {error}"
