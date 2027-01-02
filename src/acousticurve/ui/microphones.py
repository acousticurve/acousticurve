"""The microphone: which one, whether it hears, and what the window says about it."""

import logging
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from queue import SimpleQueue
from time import monotonic
from typing import Literal

import numpy as np

from ..audio.calibration import Calibration, estimated_dba_offset, load_calibration
from ..audio.devices import InputDevice
from ..dsp.arrays import Floats
from ..measure.model import MicrophoneCalibration, MicrophoneKind, SoundTestPlan
from .checking import LiveCheck
from .live import (
    LevelMeter,
    LiveFrame,
    LiveView,
    level_fraction,
    make_frame,
    pause_after,
)
from .pages import (
    NO_CURVE,
    CheckChart,
    LivePage,
    Message,
    MicrophonePage,
    MicrophoneRow,
    Need,
    Next,
)
from .services import LiveMicrophone, Services
from .state import advice, device_labels, guess_kind, is_virtual, listed, short_name
from .worker import Action, Worker

_LISTEN_AGAIN_S = 0.1
"""While there is nothing to show yet."""
_SHOWN_NAMES = 2
_BEFORE_S = 2.0
"""Of sound before a test speeds the fans up, to compare with."""

_PLUG_IN = (
    "Plug in a webcam or a headset. If it does not appear in a few seconds, press "
    "Refresh."
)
_ONLY_VIRTUAL = (
    "Only virtual microphones were found, which are created by "
    "other programs. They can filter out the hum you are looking "
    f"for. {_PLUG_IN}"
)
_VIRTUAL = (
    "This is a virtual microphone, created by another program. "
    "It may filter out the hum. Choose a real microphone if you "
    "can."
)
_OFF = (
    "Start listening, then tap the desk. Other programs may not "
    "be able to use the microphone while AcoustiCurve is "
    "listening."
)
_TAP = "Tap the desk. The level bar should jump."
_HEARS = "The microphone works. The level jumped when you tapped the desk."
_SHARED = (
    "The microphone works, but Windows may be filtering it, so a "
    "steady hum may measure too low."
)
_SILENT = "No signal. Is the microphone muted?"
_CLIPPED = "Too loud. Lower the microphone's input volume."
_HAS_TO_HEAR = "Waiting for a signal from the microphone."
_MAY_DIFFER = "A microphone may have been connected. Press Refresh to look for it."

type MicrophoneState = Literal["off", "busy", "on"]

_logger = logging.getLogger(__name__)


def _nothing(_: str | None) -> None:
    """One that is gone may not stop either, which is of no use to people."""


class Microphones:
    """Belongs to the window's thread, like the session."""

    def __init__(self, services: Services, inbox: SimpleQueue[Action]) -> None:
        self._services = services
        self._inbox = inbox
        self._worker = Worker("microphone", inbox)
        self.state: MicrophoneState = "off"
        self.running: LiveMicrophone | None = None
        self.kind: MicrophoneKind | None = None
        self.volume_confirmed = False
        self.rested = False
        """It was heard and then let go, as nothing needs it any more."""
        self.watched = False
        """People look at the live spectrum."""
        self.check: LiveCheck | None = None
        """Hears along while the position is checked."""
        self._listed_once = False
        self._may_differ = False
        """Devices came or went since the list was made."""
        self._differs: bool | None = False
        """Whether a microphone was among them. None: nobody can tell."""
        self._looking = False
        """For them, while people can go on."""
        self._start_after = False
        self._still_says: Message | None = None
        """Set during a restart that nobody asked for. The page stays as it was."""
        self._asked: Callable[[], None] | None = None
        """What people pressed meanwhile, for when it is over."""
        self._end_watch: Callable[[], None] = lambda: None
        self._devices: list[InputDevice] = []
        self._device: InputDevice | None = None
        self._error: str | None = None
        self._calibration: Calibration | None = None
        self._calibration_name: str | None = None
        self._calibrations = 0
        """How many were loaded, as two files can have the same name."""

        self._view: LiveView | None = None
        self._live: LiveFrame | None = None
        self._meter = LevelMeter()
        self._closed = threading.Event()
        self._listener = threading.Thread(target=self._listen, daemon=True)

    def start(self) -> None:
        self._listener.start()
        self._end_watch = self._services.watch_microphones(
            lambda changed: self._inbox.put(lambda: self._devices_changed(changed))
        )
        self.state = "busy"
        self._worker.submit(
            self._services.list_microphones, self._listed, self._listing_failed
        )

    @property
    def has_failed(self) -> bool:
        return self._error is not None or self._is_gone

    @property
    def _is_gone(self) -> bool:
        """The chosen one is not connected. It stays chosen, for when it comes back."""
        return self._device is not None and self._device not in self._devices

    @property
    def sounds_like(self) -> tuple[object, ...] | None:
        """All that is known of what changes a recording. None while it is off."""
        if self.running is None or self._device is None:
            return None
        used = self._used_calibration()
        return (
            replace(self._device, index=0),  # changes with what else is plugged in
            self.running.mode,
            self.running.rate,
            self.kind,
            None if used is None else self._calibrations,
            self.volume_confirmed,
        )

    @property
    def device_name(self) -> str:
        return "" if self._device is None else self._device.name

    @property
    def hears(self) -> bool:
        return self._live is not None and not self._live.snapshot.silent

    # What people do

    def choose_kind(self, kind: MicrophoneKind) -> None:
        self.kind = kind
        if self._calibration is not None:
            self._new_view()

    def choose_device(self, index: int) -> None:
        if not 0 <= index < len(self._devices):
            return
        device = self._devices[index]
        if self._still_says is not None:
            self._asked = lambda: self._choose(device)
        elif self.state != "busy":
            self._choose(device)

    def refresh(self) -> None:
        if self.state != "busy":
            self._list_again(self._listed)

    def _list_again(self, listed: Callable[[list[InputDevice]], None]) -> None:
        """The microphone is closed for it, and then opened again."""
        self._may_differ = self._differs = False
        old = self._let_go()

        def refresh() -> list[InputDevice]:
            if old is not None:
                old.stop()
            return self._services.refresh_microphones()

        def refreshed(devices: list[InputDevice]) -> None:
            listed(devices)
            if (
                old is not None
                and self._device
                and self._device.name == old.name
                and not self._is_gone
            ):
                self.switch_on()
            else:
                self._restarted()

        self._worker.submit(refresh, refreshed, self._listing_failed)

    def switch_on(self) -> None:
        device = self._device
        if self.state == "busy" or device is None:
            return
        if self._looking or self._is_gone:
            # Its number is only known after a look, which starts the library again.
            if (other := self._let_go()) is not None:
                self._worker.submit(other.stop, _nothing, _nothing)
            self._start_after = True
            self._look()
            return
        old = self._let_go()

        def reopen() -> LiveMicrophone:
            if old is not None:
                old.stop()
            return self._services.open_microphone(device, self._hear)

        self._worker.submit(reopen, self._opened, self._failed)

    def switch_off(self) -> None:
        if self._still_says is not None:
            self._asked = self.switch_off
        if self.state != "on":
            return
        old = self._let_go()
        if old is not None:
            # One that is gone may not stop either, which is of no use to people.
            self._worker.submit(old.stop, self._stopped, self._stopped)

    def reset_peaks(self) -> None:
        if self._view is not None:
            self._view.reset_peaks()

    def use_calibration(self, path: Path) -> bool:
        try:
            self._calibration = load_calibration(path)
        except OSError, ValueError:
            return False
        self._calibration_name = path.name
        self._calibrations += 1
        self._new_view()
        return True

    # For the session

    def check_with(
        self, plan: SoundTestPlan, clock: Callable[[], float], *, alone: bool
    ) -> LiveCheck | None:
        """For a test that begins now. None while nothing is heard. alone: it is only
        the check."""
        view = self._view
        if self.running is None or view is None:
            return None
        before, rate = view.latest(_BEFORE_S), self.running.rate
        if not view.is_full:
            before = np.zeros(len(before))  # nothing to compare with
        return LiveCheck(plan, clock, before, rate, alone=alone)

    def check_chart(self, check: LiveCheck) -> CheckChart:
        return check.chart(self._live)

    def look_if_changed(self, *, at_the_list: bool) -> None:
        """Call it often, but not during a test. People see nothing of it but another
        list. A look interrupts a microphone that is open: that is only worth it for a
        microphone, and while people are at_the_list."""
        if not self._may_differ:
            return
        if self.state == "off" and self.running is None:
            self._look()
        elif at_the_list and self._differs and self.state == "on":
            self._still_says = self._message()
            self._list_again(self._listed_by_itself)

    def watch(self, *, testing: bool) -> None:
        """Notice a microphone that goes away. A running test has its own say on it."""
        if self.running is None:
            return
        try:
            error = self.running.error
        except Exception:
            _logger.exception("the microphone status could not be read")
            error = f"{short_name(self.running.name)} stopped. Was it unplugged?"
        if error is not None:
            if error != self._error:
                _logger.warning("Microphone: %s", error)
            if not testing:
                self.switch_off()
            self._error = error

    def rest(self) -> None:
        """Let other programs have it, now that no fan is left to test."""
        if self.state == "on" and self._error is None:
            self.switch_off()
            self.rested = True

    def for_test(self) -> MicrophoneCalibration | None:
        calibration = self._used_calibration()
        if calibration is None or self._device is None:
            return None
        offset = estimated_dba_offset(
            self._device.name, calibration, volume_confirmed=self.volume_confirmed
        )
        return MicrophoneCalibration(
            self._calibration_name or "", calibration.correction_db, offset
        )

    def why_not_ready(self, *, elsewhere: bool = True) -> str | None:
        """What to do before a test can use the microphone; None when it can.
        elsewhere: than on the Microphone page."""
        if self._still_says is not None:
            return _HAS_TO_HEAR
        if self.running is None:
            there = " on the Microphone page" if elsewhere else ""
            return f"Start listening{there} first."
        if self._live is not None and self._live.snapshot.silent:
            return _HAS_TO_HEAR
        return None

    def close(self, patience_s: float) -> None:
        self._end_watch()
        self._worker.finish(patience_s)
        self._closed.set()
        if self._listener.is_alive():
            self._listener.join()

    def let_go(self) -> None:
        """At the very end, when nothing else uses it."""
        if self.running is not None:
            try:
                self.running.stop()
            except Exception:
                _logger.exception("the microphone did not stop")
            self.running = None

    # What the window shows

    def page(self) -> MicrophonePage:
        labels = device_labels(self._devices)
        rows = [
            MicrophoneRow(i, label, guess_kind(d.name), d == self._device)
            for i, (d, label) in enumerate(zip(self._devices, labels, strict=True))
        ]
        real = [not is_virtual(d.name) for d in self._devices]
        note = ""
        if not self.hears:
            note = _HAS_TO_HEAR
            if self.running is None:
                note = "Start listening to check the microphone."
            if self._device is None or self._is_gone:
                note = "Choose a microphone first."
        meter = self._meter if self.hears else None
        live = self._live if self.hears else None
        return MicrophonePage(
            tuple(r for r, is_real in zip(rows, real, strict=True) if is_real),
            tuple(r for r, is_real in zip(rows, real, strict=True) if not is_real),
            self.kind,
            advice(self.kind),
            self.state if self._still_says is None else "on",
            self._message(),
            self._is_gone or (self._error is not None and self._device is not None),
            None if live is None else level_fraction(live.snapshot.level_db),
            None
            if meter is None or meter.highest_db is None
            else level_fraction(meter.highest_db),
            self._calibration_name,
            self.volume_confirmed,
            Next("Continue to the sound test", note, self.hears),
            hint=_MAY_DIFFER if self._differs is None and self.state == "on" else "",
        )

    def need(self) -> Need:
        name = "A microphone"
        if not self._listed_once and self._error is None:
            return Need(name, Message("unknown", "", "Looking for microphones..."))
        names = [
            label
            for device, label in zip(
                self._devices, device_labels(self._devices), strict=True
            )
            if not is_virtual(device.name)
        ]
        if not names:
            return Need(name, self._message())
        if len(names) > _SHOWN_NAMES:
            more = f"{len(names) - _SHOWN_NAMES} more"
            text = f"{', '.join(names[:_SHOWN_NAMES])} and {more}"
        else:
            text = listed(names)
        return Need(name, Message("good", "", text))

    def live_page(self) -> LivePage:
        message = None
        if self._error is not None:
            message = Message("problem", "", self._error)
        frame = self._live
        if frame is None:
            return LivePage(self.state, message, NO_CURVE, NO_CURVE, ())
        if message is None and frame.snapshot.silent:
            message = Message("problem", "", _SILENT)
        return LivePage(self.state, message, frame.now, frame.peaks, frame.marks())

    def _message(self) -> Message:
        if self._still_says is not None:
            return self._still_says
        if self._error is not None:
            return Message("problem", "", self._error)
        if self._device is None:
            if not self._listed_once:
                return Message("unknown", "", "Looking for microphones...")
            if self._devices:
                return Message("problem", "No real microphone found.", _ONLY_VIRTUAL)
            return Message("problem", "No microphone found.", _PLUG_IN)
        virtual = is_virtual(self._device.name)
        if self.state == "busy":
            return Message("unknown", "", "Starting the microphone...")
        if self._is_gone:
            return Message(
                "problem",
                "",
                f"{short_name(self._device.name)} is not connected. Plug it in again, "
                "or choose another microphone.",
            )
        if self.running is None:
            mark = "problem" if virtual else "unknown"
            return Message(mark, "", _VIRTUAL if virtual else _OFF)
        if self._live is not None and self._live.snapshot.silent:
            return Message("problem", "", _SILENT)
        if self._live is not None and self._live.snapshot.clipped:
            return Message("problem", "", _CLIPPED)
        if virtual:
            return Message("problem", "", _VIRTUAL)
        if not self._meter.tapped:
            return Message("unknown", "", _TAP)
        if self.running.mode == "shared":
            return Message("problem", "", _SHARED)
        return Message("good", "", _HEARS)

    # What follows from the workers

    def _listed(self, devices: list[InputDevice]) -> None:
        self.state = "off"
        self._error = None
        self._take(devices)
        if self._is_gone or self._device is None:
            real = [d for d in devices if not is_virtual(d.name)]
            self._use(next(iter(real), None))

    def _listed_by_itself(self, devices: list[InputDevice]) -> None:
        """Nobody asked for another choice."""
        self.state = "off"
        self._take(devices)

    def _take(self, devices: list[InputDevice]) -> None:
        """Find the chosen one in a new list, where it may have another number."""
        self._devices = devices
        self._listed_once = True
        old = self._device
        if old is not None and old not in devices:
            self._device = next((d for d in devices if d.name == old.name), old)

    def _devices_changed(self, microphones: bool | None) -> None:
        self._may_differ = True
        if microphones is not False and not self._differs:
            self._differs = microphones

    def _restarted(self) -> None:
        """Or not, if it went wrong."""
        if self.running is None:
            self._live = None
        self._still_says = None
        asked, self._asked = self._asked, None
        if asked is not None:
            asked()

    def _look(self) -> None:
        if self._looking:
            return
        self._looking, self._may_differ, self._differs = True, False, False

        def found(devices: list[InputDevice]) -> None:
            if self._device is None and self.state == "off":
                self._listed(devices)
            else:
                was_gone = self._is_gone
                self._take(devices)
                if was_gone and not self._is_gone:
                    self._error = None
            ended()

        def failed(why: str) -> None:
            _logger.warning("Microphones: %s", why)
            ended()

        def ended() -> None:
            self._looking = False
            if self._start_after:
                self._start_after = False
                self.state = "off"
                if not self._is_gone:
                    self.switch_on()

        self._worker.submit(self._services.refresh_microphones, found, failed)

    def _listing_failed(self, message: str) -> None:
        self._listed_once = True
        self._failed(message)

    def _choose(self, device: InputDevice) -> None:
        self._use(device)
        self._take(self._devices)  # it may have another number since the press
        if self.state == "on":
            self.switch_on()

    def _use(self, device: InputDevice | None) -> None:
        """A new device gives a new guess, whatever people said about the old one."""
        old, self._device = self._device, device
        self.rested = False
        if device is None:
            self.kind = None
        elif old is None or old.name != device.name:
            self.kind = guess_kind(device.name)

    def _let_go(self) -> LiveMicrophone | None:
        """Forget the microphone, for a worker to stop."""
        old, self.running = self.running, None
        self.state = "busy"
        self.rested = False
        self._error = None
        self._view = None
        if self._still_says is None:
            self._live = None
        return old

    def _opened(self, microphone: LiveMicrophone) -> None:
        self.running = microphone
        self.state = "on"
        _logger.info(
            "Microphone: %s, %s, %s, %d Hz",
            short_name(microphone.name),
            self.kind or "unknown",
            microphone.mode,
            microphone.rate,
        )
        self._new_view()
        self._restarted()

    def _stopped(self, _: str | None) -> None:
        self.state = "off"

    def _failed(self, message: str) -> None:
        _logger.warning("Microphone: %s", message)
        self.state = "off"
        self._error = message
        self._restarted()

    # Listening

    def _used_calibration(self) -> Calibration | None:
        return self._calibration if self.kind == "measurement" else None

    def _new_view(self) -> None:
        if self.running is None:
            return
        used = self._used_calibration()
        if self._still_says is None:
            self._live = None
            self._meter = LevelMeter()
        self._view = LiveView(
            self.running.rate, None if used is None else used.correction_db
        )

    def _hear(self, samples: Floats, clipped: bool) -> None:
        """On the audio library's thread."""
        view = self._view
        if view is not None:
            view.add(samples, clipped)

    def _listen(self) -> None:
        """On a thread of its own, so that drawing never waits for a spectrum."""
        earlier: LiveFrame | None = None
        pause_s = 0.0
        failed = False
        while not self._closed.wait(pause_s):
            began = monotonic()
            pause_s = _LISTEN_AGAIN_S
            try:
                earlier = self._look_at_sound(earlier, began)
            except Exception:
                # A test can go on without it. In the log once, not ten times a second.
                if not failed:
                    _logger.exception("the live spectrum had an error")
                earlier, failed = None, True
                continue
            if earlier is not None:
                failed = False
                pause_s = pause_after(monotonic() - began, watched=self.watched)

    def _look_at_sound(
        self, earlier: LiveFrame | None, began: float
    ) -> LiveFrame | None:
        """None while there is nothing to show yet."""
        view = self._view
        if view is None or (snapshot := view.snapshot()) is None:
            return None
        check = self.check
        recorded = () if check is None else check.recorded
        frame = make_frame(snapshot, earlier, began, recorded)
        self._show_live(view, frame)
        if check is not None:
            check.hear(view, frame)
        return frame

    def _show_live(self, view: LiveView, frame: LiveFrame) -> None:
        def show() -> None:
            if view is self._view:
                self._live = frame
                self._meter.add(frame.snapshot.level_db, frame.at)

        self._inbox.put(show)
