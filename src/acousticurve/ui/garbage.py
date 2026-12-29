"""Python's garbage collector, on the window's thread only.

Usually it runs in whatever thread makes an object at the wrong moment. If it then
destroys a Qt object, that thread holds a lock of Qt and waits for Python, while the
window's thread holds Python and may wait for that lock. The whole app then stands still
and nobody gives the fans back.
"""

import gc

from PySide6.QtCore import QObject, QTimer

EVERY_MS = 1000
_OLDER_EVERY = 10
_ALL_EVERY = 100


class GarbageCollector(QObject):
    """Takes over from Python's own for as long as the app runs."""

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._times = 0
        gc.disable()
        # What the start has made stays to the end. Not looking through it again keeps
        # each time short.
        gc.collect()
        gc.freeze()
        timer = QTimer(self)
        timer.timeout.connect(self._collect)
        timer.start(EVERY_MS)

    def _collect(self) -> None:
        self._times += 1
        if self._times % _ALL_EVERY == 0:
            gc.collect()
        else:
            gc.collect(1 if self._times % _OLDER_EVERY == 0 else 0)
