"""Python's garbage collector and Qt.

It runs in whatever thread makes an object at the wrong moment. If it then destroys a Qt
object, that thread holds a lock of Qt and waits for Python, while the window's thread
holds Python and may wait for that lock: the whole app stands still, with the fans.
"""

import gc
import threading
from collections.abc import Callable

import pytest
from PySide6.QtCore import QCoreApplication, QObject
from PySide6.QtGui import QGuiApplication

from acousticurve.ui.garbage import EVERY_MS

pytestmark = pytest.mark.usefixtures("application")


class Dropped(QObject):
    """Garbage that only the collector finds, as it knows itself."""

    def __init__(self, ended: Callable[[int], None]) -> None:
        super().__init__()
        self.itself = self
        self.ended = ended

    def __del__(self) -> None:
        self.ended(threading.get_ident())


def make_garbage() -> None:
    """Enough for the collector to start many times over."""
    for _ in range(300_000):
        one: list[object] = []
        one.append(one)


def test_no_other_thread_destroys_what_belongs_to_qt() -> None:
    ended: list[int] = []
    for _ in range(50):
        Dropped(ended.append)
    busy = threading.Thread(target=make_garbage)
    busy.start()
    busy.join()
    assert ended == []


def test_the_windows_thread_destroys_it_soon(application: QGuiApplication) -> None:
    from PySide6.QtTest import QTest

    ended: list[int] = []
    Dropped(ended.append)
    QTest.qWait(3 * EVERY_MS)
    assert ended == [threading.get_ident()]


def test_the_usual_collector_is_off() -> None:
    assert QCoreApplication.instance() is not None
    assert not gc.isenabled()
