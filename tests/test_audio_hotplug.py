"""Windows tells when a microphone is plugged in, through a library that only works
there. Here it is a stand-in."""

import atexit
import logging
import os
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Callable
from types import ModuleType

import pytest

from acousticurve.audio import hotplug
from acousticurve.audio.hotplug import DeviceWatch


class Endpoints:
    """Windows' list of devices, as pycaw gives it."""

    def __init__(self, ids: list[str]) -> None:
        self._ids = ids

    def EnumAudioEndpoints(self, flow: int, states: int) -> Endpoints:  # noqa: N802
        assert (flow, states) == (1, 1), "only microphones, and only active ones"
        return self

    def GetCount(self) -> int:  # noqa: N802
        return len(self._ids)

    def Item(self, index: int) -> Endpoint:  # noqa: N802
        return Endpoint(self._ids[index])


class Endpoint:
    def __init__(self, identifier: str) -> None:
        self._identifier = identifier

    def GetId(self) -> str:  # noqa: N802
        if self._identifier == "broken":
            raise OSError("Element not found")
        return self._identifier


class Com:
    """Every thread has to begin and end it, and may keep nothing of it afterwards."""

    def __init__(self) -> None:
        self.ids = ["webcam"]
        self.refuses = False
        self.begun: dict[int, int] = {}
        self.kept: list[weakref.ref[Endpoints]] = []

    def begin(self, how: int) -> None:
        assert how == 0, "one that answers no messages"
        if self.refuses:
            raise OSError("Cannot change thread mode")
        thread = threading.get_ident()
        self.begun[thread] = self.begun.get(thread, 0) + 1

    def end(self) -> None:
        assert all(kept() is None for kept in self.kept), "Windows would crash"
        self.begun[threading.get_ident()] -= 1

    def create(self, kind: str, interface: type[Endpoints], where: int) -> Endpoints:
        assert self.begun.get(threading.get_ident()), "this thread has not begun"
        assert (kind, interface, where) == ("enumerator", Endpoints, 1)
        made = Endpoints(self.ids)
        self.kept.append(weakref.ref(made))
        return made

    @property
    def is_over(self) -> bool:
        return not any(self.begun.values())


class Monitor:
    def __init__(self) -> None:
        self.com = Com()
        self.changed: Callable[[], None] = lambda: None
        self.threads: list[threading.Thread] = []
        self.error: Exception | None = None
        self.waits: threading.Event | None = None
        self.quiet_ms = 0
        self.stopped = False

    def end_com(self) -> None:
        """The real one runs at the end of the program."""

    def start(self, on_change: Callable[[], None]) -> None:
        self.threads.append(threading.current_thread())
        if self.error is not None:
            raise self.error
        self.changed = on_change

    def stop(self) -> None:
        if self.waits is not None:
            self.waits.wait(5)
        self.stopped = True


@pytest.fixture
def monitor(monkeypatch: pytest.MonkeyPatch) -> Monitor:
    monitor = Monitor()

    def create(*, debounce_ms: int, logger: logging.Logger) -> Monitor:
        monitor.quiet_ms = debounce_ms
        logger.error("The app has its own line for this.")
        return monitor

    modules: dict[str, dict[str, object]] = {
        "comtypes": {
            "_shutdown": monitor.end_com,
            "COINIT_MULTITHREADED": 0,
            "CLSCTX_INPROC_SERVER": 1,
            "CoInitializeEx": monitor.com.begin,
            "CoUninitialize": monitor.com.end,
            "CoCreateInstance": monitor.com.create,
        },
        "pycaw": {},
        "pycaw.api": {},
        "pycaw.api.mmdeviceapi": {"IMMDeviceEnumerator": Endpoints},
        "pycaw.constants": {"CLSID_MMDeviceEnumerator": "enumerator"},
        "audio_hotplug": {"create_monitor": create},
    }
    for name, holds in modules.items():
        module = ModuleType(name)
        vars(module).update(holds)
        monkeypatch.setitem(sys.modules, name, module)
    return monitor


def nothing(changed: bool | None) -> None:
    """For those who only start and end it."""


def test_tells_of_every_change_until_it_ends(monitor: Monitor) -> None:
    changes: list[bool | None] = []
    watch = DeviceWatch(changes.append)
    assert watch.works()
    assert monitor.quiet_ms >= 500, "a USB device reports several times"
    monitor.com.ids = ["webcam", "umik"]
    monitor.changed()
    monitor.com.ids = ["webcam"]
    monitor.changed()
    assert changes == [True, True]
    watch.end()
    assert monitor.stopped


def test_tells_headphones_from_a_microphone(monitor: Monitor) -> None:
    """Windows reports both. The order of its list means nothing."""
    monitor.com.ids = ["webcam", "umik"]
    changes: list[bool | None] = []
    assert DeviceWatch(changes.append).works()
    monitor.com.ids = ["umik", "webcam"]
    monitor.changed()
    monitor.com.ids = ["umik", "headset"]
    monitor.changed()
    monitor.changed()
    assert changes == [False, True, False]
    assert monitor.com.is_over


def test_says_when_it_cannot_tell(
    monitor: Monitor, caplog: pytest.LogCaptureFixture
) -> None:
    """And then compares with the last that it knew."""
    changes: list[bool | None] = []
    assert DeviceWatch(changes.append).works()
    monitor.com.ids = ["broken"]
    monitor.changed()
    assert "Element not found" in caplog.text
    monitor.com.ids = ["webcam"]
    monitor.changed()
    assert changes == [None, False]
    assert monitor.com.is_over


def test_a_thread_that_windows_refuses_does_not_swallow_the_news(
    monitor: Monitor,
) -> None:
    changes: list[bool | None] = []
    assert DeviceWatch(changes.append).works()
    monitor.com.refuses = True
    monitor.changed()
    assert changes == [None]


def test_without_a_first_list_it_cannot_tell_either(monitor: Monitor) -> None:
    monitor.com.ids = ["broken"]
    changes: list[bool | None] = []
    assert not DeviceWatch(changes.append).works()
    monitor.com.ids = ["webcam"]
    monitor.changed()
    monitor.changed()
    assert changes == [None, False]


def test_windows_own_interface_starts_on_a_thread_of_its_own(monitor: Monitor) -> None:
    """It sets up the thread that loads it, which must be neither Qt's nor one that
    stays: Windows waits for such a thread to answer."""
    assert DeviceWatch(nothing).works()
    (thread,) = monitor.threads
    assert thread is not threading.current_thread()
    assert not thread.is_alive()


def test_it_does_not_end_what_qt_needs(
    monitor: Monitor, monkeypatch: pytest.MonkeyPatch
) -> None:
    left: list[object] = []
    monkeypatch.setattr(atexit, "unregister", left.append)
    assert DeviceWatch(nothing).works()
    assert left == [monitor.end_com]


_A_WINDOW = """
from PySide6.QtGui import QGuiApplication
application = QGuiApplication([])
from acousticurve.audio.hotplug import DeviceWatch
watch = DeviceWatch(lambda changed: None)
assert watch.works()
watch.end()
"""


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows' own interface")
def test_a_program_with_a_window_ends_without_a_crash() -> None:
    given = {**os.environ, "QT_QPA_PLATFORM": "windows"}
    done = subprocess.run(
        [sys.executable, "-c", _A_WINDOW], check=False, env=given, timeout=60
    )
    assert done.returncode == 0


@pytest.mark.parametrize("missing", [True, False])
def test_without_the_library_there_is_one_line_in_the_log(
    monitor: Monitor,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    missing: bool,
) -> None:
    if missing:
        monkeypatch.setitem(sys.modules, "audio_hotplug", None)
    monitor.error = OSError("Class not registered")
    watch = DeviceWatch(nothing)
    assert not watch.works()
    watch.end()
    (line,) = caplog.records
    assert "Refresh" in line.getMessage()


def test_an_end_that_hangs_does_not_hold_up_the_window(
    monitor: Monitor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hotplug, "_ENDS_S", 0.1)
    monitor.waits = threading.Event()
    watch = DeviceWatch(nothing)
    began = time.monotonic()
    watch.end()
    assert time.monotonic() - began < 3
    monitor.waits.set()
