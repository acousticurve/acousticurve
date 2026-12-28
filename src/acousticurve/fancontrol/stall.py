"""Notice when FanControl still answers but has stopped working.

It reads every sensor and moves every fan in one loop, and a graphics driver that hangs
can hold that loop for a minute or more. The guards stand still with it.
"""

import threading
from time import monotonic

from .model import FanControlError
from .rpc import Rpc

LOOK_EVERY_S = 1.0
_LONGEST_STILL_S = 10.0


class StallWatch:
    """Looks once a second on its own thread, as a test may not read for a while."""

    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc
        self._seen = ""
        self._since = monotonic()
        self._stalled = False
        self._looking = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join()

    def check(self) -> None:
        """Raise if it stalled at any time: the fans were not where they should be."""
        if self._stalled:
            raise FanControlError(
                "FanControl has stopped updating your temperatures and fans, so the "
                "test stopped. A graphics driver that hangs can cause this. Try again "
                "in a few minutes."
            )

    def look(self) -> None:
        """Compare all sensors: a few temperatures can well stay the same."""
        with self._looking:
            try:
                values = repr(self._rpc.sensors())
            except FanControlError:
                values = self._seen
            if values != self._seen:
                self._seen, self._since = values, monotonic()
            elif monotonic() - self._since >= _LONGEST_STILL_S:
                self._stalled = True

    def _run(self) -> None:
        while not self._stop.wait(LOOK_EVERY_S):
            self.look()
