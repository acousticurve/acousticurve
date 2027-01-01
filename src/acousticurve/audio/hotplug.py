"""Hears from Windows when an audio device comes or goes."""

import atexit
import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from audio_hotplug import AudioDeviceMonitor

_QUIET_MS = 1000
"""After the last of several reports, as a USB device makes."""
_ENDS_S = 1.0

_logger = logging.getLogger(__name__)
_silent = logging.getLogger(f"{__name__}.library")
"""For the library, as this module has its own line for what goes wrong."""
_silent.setLevel(logging.CRITICAL + 1)


class DeviceWatch:
    """Tells of microphones, and also of outputs: which it was, nobody knows yet. Not
    of the volume, or of another choice in Windows' settings."""

    def __init__(self, changed: Callable[[], None]) -> None:
        """Returns at once. changed: is called on other threads."""
        self._changed = changed
        self._monitor: AudioDeviceMonitor | None = None
        self._works = False
        # Loading the library sets up COM for the thread that does it. Qt's has its own
        # way, and one that stays would have to answer Windows' messages.
        self._begins = threading.Thread(
            target=self._begin, name="device watch", daemon=True
        )
        self._begins.start()

    def works(self) -> bool:
        """Takes a moment after the start."""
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
            monitor.start(self._changed)
            self._works = True
        except Exception as error:  # Windows' own kinds are unknown until it is loaded
            _logger.warning(
                "New microphones only appear after a press on Refresh: %s",
                error,
                exc_info=True,
            )

    def _end(self) -> None:
        self._begins.join()
        if self._monitor is not None:
            self._monitor.stop()
