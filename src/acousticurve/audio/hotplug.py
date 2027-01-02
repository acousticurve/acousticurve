"""Hears from Windows when a microphone, or another audio device, comes or goes."""

import atexit
import logging
import threading
from collections.abc import Callable
from traceback import clear_frames
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from audio_hotplug import AudioDeviceMonitor

_QUIET_MS = 1000
"""After the last of several reports, as a USB device makes."""
_ENDS_S = 1.0
_CAPTURE = 1
_ACTIVE = 1
"""Windows' numbers for microphones, and for what is plugged in and not disabled."""

_logger = logging.getLogger(__name__)
_silent = logging.getLogger(f"{__name__}.library")
"""For the library, as this module has its own line for what goes wrong."""
_silent.setLevel(logging.CRITICAL + 1)


class DeviceWatch:
    """Tells of microphones, and also of outputs. Not of the volume, or of another
    choice in Windows' settings."""

    def __init__(self, changed: Callable[[bool | None], None]) -> None:
        """Returns at once. changed: is called on other threads, with whether other
        microphones are there than before. None: Windows does not tell."""
        self._changed = changed
        self._there: frozenset[str] | None = None
        self._compares = threading.Lock()
        self._monitor: AudioDeviceMonitor | None = None
        self._works = False
        # Loading the library sets up COM for the thread that does it. Qt's has its own
        # way, and one that stays would have to answer Windows' messages.
        self._begins = threading.Thread(
            target=self._begin, name="device watch", daemon=True
        )
        self._begins.start()

    def works(self) -> bool:
        """Whether it can also tell microphones from outputs. Takes a moment after the
        start."""
        self._begins.join()
        return self._works

    def end(self) -> None:
        """Windows should not call an app that is gone. But nobody waits long."""
        ends = threading.Thread(target=self._end, daemon=True)
        ends.start()
        ends.join(_ENDS_S)

    def _begin(self) -> None:
        try:
            import comtypes
            from audio_hotplug import create_monitor

            # It would end COM on the program's first thread, where Qt still needs it:
            # the program then crashes while it ends. Windows cleans up by itself.
            atexit.unregister(comtypes._shutdown)
            monitor = create_monitor(debounce_ms=_QUIET_MS, logger=_silent)
            if monitor is None:
                raise OSError("not on this system")
            self._monitor = monitor
            # Before the first report, and on a thread that COM knows nothing of yet.
            first = threading.Thread(target=self._differ, daemon=True)
            first.start()
            first.join()
            monitor.start(lambda: self._changed(self._differ()))
            self._works = self._there is not None
        except Exception as error:  # Windows' own kinds are unknown until it is loaded
            _logger.warning(
                "New microphones only appear after a press on Refresh: %s",
                error,
                exc_info=True,
            )

    def _differ(self) -> bool | None:
        """Compared with the last time that Windows told."""
        with self._compares:
            before, now = self._there, _microphones()
            if now is None:
                return None
            self._there = now
            return None if before is None else now != before

    def _end(self) -> None:
        self._begins.join()
        if self._monitor is not None:
            self._monitor.stop()


def _microphones() -> frozenset[str] | None:
    """Those that can be used now, by Windows' own identifiers. Asks without PortAudio,
    which would have to close the one that is open. Not on a thread that stays."""
    import comtypes

    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        try:
            return _identifiers()
        except Exception as error:
            # The log may keep it, and with it what has to be gone before COM ends.
            clear_frames(error.__traceback__)
            raise
        finally:
            comtypes.CoUninitialize()
    except Exception as error:  # Windows' own kinds are unknown until it is loaded
        _logger.warning(
            "Windows does not list its microphones: %s", error, exc_info=True
        )
        return None


def _identifiers() -> frozenset[str]:
    import comtypes
    from pycaw.api.mmdeviceapi import IMMDeviceEnumerator
    from pycaw.constants import CLSID_MMDeviceEnumerator

    found = comtypes.CoCreateInstance(
        CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER
    ).EnumAudioEndpoints(_CAPTURE, _ACTIVE)
    # A list, as a generator would hold on to what was found if one of them fails.
    return frozenset([found.Item(i).GetId() for i in range(found.GetCount())])
