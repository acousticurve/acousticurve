"""Windows tells when a microphone is plugged in, through a library that only works
there. Here it is a stand-in."""

import logging
import sys
import threading
import time
from collections.abc import Callable
from types import ModuleType

import pytest

from acousticurve.audio import hotplug
from acousticurve.audio.hotplug import DeviceWatch


class Monitor:
    def __init__(self) -> None:
        self.changed: Callable[[], None] = lambda: None
        self.threads: list[threading.Thread] = []
        self.error: Exception | None = None
        self.waits: threading.Event | None = None
        self.quiet_ms = 0
        self.stopped = False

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

    library = ModuleType("audio_hotplug")
    vars(library)["create_monitor"] = create
    monkeypatch.setitem(sys.modules, "audio_hotplug", library)
    return monitor


def test_tells_of_every_change_until_it_ends(monitor: Monitor) -> None:
    changes: list[int] = []
    watch = DeviceWatch(lambda: changes.append(1))
    assert watch.works()
    assert monitor.quiet_ms >= 500, "a USB device reports several times"
    monitor.changed()
    monitor.changed()
    assert len(changes) == 2
    watch.end()
    assert monitor.stopped


def test_windows_own_interface_starts_on_a_thread_of_its_own(monitor: Monitor) -> None:
    """It sets up the thread that loads it, which must be neither Qt's nor one that
    stays: Windows waits for such a thread to answer."""
    assert DeviceWatch(lambda: None).works()
    (thread,) = monitor.threads
    assert thread is not threading.current_thread()
    assert not thread.is_alive()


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
    watch = DeviceWatch(lambda: None)
    assert not watch.works()
    watch.end()
    (line,) = caplog.records
    assert "Refresh" in line.getMessage()


def test_an_end_that_hangs_does_not_hold_up_the_window(
    monitor: Monitor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hotplug, "_ENDS_S", 0.1)
    monitor.waits = threading.Event()
    watch = DeviceWatch(lambda: None)
    began = time.monotonic()
    watch.end()
    assert time.monotonic() - began < 3
    monitor.waits.set()
