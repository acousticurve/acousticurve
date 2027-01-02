"""The parts of audio-hotplug 0.4 that AcoustiCurve uses. It has its own types, but is
only installed on Windows."""

from collections.abc import Callable
from logging import Logger

class AudioDeviceMonitor:
    def start(self, on_change: Callable[[], None]) -> None: ...
    def stop(self) -> None: ...

def create_monitor(
    *, debounce_ms: int = 200, logger: Logger | None = None
) -> AudioDeviceMonitor | None: ...
