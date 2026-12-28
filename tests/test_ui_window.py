import logging
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import override

import pytest
from draw_pages import PICTURES, wait
from example_pages import ExamplePages
from PySide6.QtCore import QPoint, QPointF, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QAccessible, QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest

from acousticurve.ui import window as window_module
from acousticurve.ui.bridge import Bridge
from acousticurve.ui.desktop import Desktop
from acousticurve.ui.pages import FansStatus, Page
from acousticurve.ui.window import Window, WindowError, check_qml, show_pages


@pytest.fixture(autouse=True)
def quiet_qml(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    """Qt reports a mistake in a QML file as a warning, and draws on."""
    caplog.set_level(logging.WARNING)
    yield
    assert [r.getMessage() for r in caplog.get_records("call")] == []


class Opened:
    """The window with example pages, and somebody at its keyboard and mouse."""

    def __init__(self, application: QGuiApplication, pages: ExamplePages) -> None:
        QAccessible.setActive(True)
        self.pages = pages
        self.bridge = Bridge(pages)
        self.window = Window(application, self.bridge, Desktop(Path()))
        self.view = self.window.view
        self.view.requestActivate()
        assert QTest.qWaitForWindowActive(self.view)

    def refresh(self) -> None:
        self.bridge.tick()
        wait(30)

    def press(self, key: Qt.Key) -> None:
        QTest.keyClick(self.view, key)
        wait(20)

    def tab_to(self, name: str) -> None:
        for _ in range(60):
            if self.focused() == name:
                return
            self.press(Qt.Key.Key_Tab)
        raise AssertionError(f"Tab does not lead to {name!r}")

    def click(self, name: str) -> None:
        item = self.find(name)
        middle = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        QTest.mouseClick(
            self.view,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(round(middle.x()), round(middle.y())),
        )
        wait(20)

    def focused(self) -> str:
        item = self.view.activeFocusItem()
        return "" if item is None else spoken(item)

    def find(self, name: str) -> QQuickItem:
        return next(item for item in self.items() if spoken(item) == name)

    def names(self) -> list[str]:
        return [name for item in self.items() if (name := spoken(item))]

    def items(self) -> Iterator[QQuickItem]:
        waiting = [self.view.contentItem()]
        while waiting:
            item = waiting.pop()
            if item.isVisible():
                yield item
                waiting += item.childItems()


def spoken(item: QQuickItem) -> str:
    """What a screen reader says for it."""
    interface = QAccessible.queryAccessibleInterface(item)
    return "" if interface is None else interface.text(QAccessible.Text.Name)


@pytest.fixture
def opened(
    application: QGuiApplication,
) -> Iterator[Callable[[Page, str], Opened]]:
    windows: list[Opened] = []

    def show(page: Page, state: str = "") -> Opened:
        windows.append(Opened(application, ExamplePages(page, state)))
        return windows[-1]

    yield show
    for one in windows:
        one.window.close()


type Open = Callable[[Page, str], Opened]


@pytest.mark.usefixtures("application")
def test_every_file_of_the_window_can_be_loaded() -> None:
    assert "files ready" in check_qml()


@pytest.mark.parametrize(("page", "state"), PICTURES)
def test_every_page_draws_and_every_stop_of_tab_has_a_name(
    opened: Open, page: Page, state: str
) -> None:
    window = opened(page, state)
    first = window.view.activeFocusItem()
    for _ in range(60):
        window.press(Qt.Key.Key_Tab)
        item = window.view.activeFocusItem()
        assert item is not None
        assert spoken(item), f"{item} has no name"
        if item is first:
            return
        first = first or item


def test_from_start_to_a_stopped_test_with_the_keyboard_alone(opened: Open) -> None:
    window = opened("start", "")
    for button in ("Set up the microphone", "Choose the fans"):
        window.tab_to(button)
        window.press(Qt.Key.Key_Return)
    window.tab_to("Rear exhaust")
    window.press(Qt.Key.Key_Space)
    for button in ("Continue to the sound test", "Start the sound test"):
        window.tab_to(button)
        window.press(Qt.Key.Key_Enter)
    assert window.pages.testing
    window.tab_to("Stop the test")
    window.press(Qt.Key.Key_Return)
    assert window.pages.calls == [
        ("show_next",),
        ("show_next",),
        ("tick", "rear", False),
        ("show_next",),
        ("start_test",),
        ("stop_test",),
    ]


def test_a_stray_key_after_starting_a_test_does_not_stop_it(opened: Open) -> None:
    window = opened("test", "")
    window.tab_to("Start the sound test")
    for key in (Qt.Key.Key_Return, Qt.Key.Key_Return, Qt.Key.Key_Space):
        window.press(key)
    assert window.pages.testing
    assert window.focused() == "Listening to Rear exhaust at 50 %"


def test_a_new_page_begins_at_its_title(opened: Open) -> None:
    window = opened("start", "")
    window.click("Set up the microphone")
    assert window.focused() == "Which microphone will listen?"
    window.press(Qt.Key.Key_Tab)
    assert window.focused() == "HD Webcam"


def test_the_keyboard_can_scroll_a_long_page(opened: Open) -> None:
    window = opened("fan", "")
    title = window.find("Rear exhaust hums at 45 to 55 %")
    top = title.mapToScene(QPointF()).y()
    window.press(Qt.Key.Key_PageDown)
    assert title.mapToScene(QPointF()).y() < top
    window.press(Qt.Key.Key_Home)
    assert title.mapToScene(QPointF()).y() == top


def test_escape_goes_back_but_not_during_a_test(opened: Open) -> None:
    window = opened("fans", "")
    window.press(Qt.Key.Key_Escape)
    assert window.pages.page == "microphone"
    testing = opened("test", "running")
    testing.press(Qt.Key.Key_Escape)
    assert testing.pages.calls == []


def test_arrows_choose_a_microphone(opened: Open) -> None:
    window = opened("microphone", "")
    window.tab_to("HD Webcam")
    window.press(Qt.Key.Key_Down)
    assert window.pages.calls == [("choose_device", 1)]


def test_new_readings_leave_the_keyboard_where_it_is(opened: Open) -> None:
    window = opened("fans", "")
    window.tab_to("Front intake")
    window.pages.state = "warm"
    window.refresh()
    assert window.focused() == "Front intake"


def test_the_window_is_drawn_until_the_fans_are_back(opened: Open) -> None:
    window = opened("test", "running")
    ends: list[bool] = []
    window.bridge.ended.connect(lambda: ends.append(True))
    window.view.close()
    window.refresh()
    assert window.view.isVisible()
    assert "Giving your fans back. The window closes in a moment." in window.names()
    assert ends == []
    window.pages.can_close = True
    window.refresh()
    assert ends == [True]


def test_what_is_left_of_a_stopped_test_is_the_main_button(opened: Open) -> None:
    window = opened("results", "partial")
    window.click("Test the 2 remaining fans")
    assert window.pages.calls == [("resume_test",)]


def test_a_row_shows_its_fan(opened: Open) -> None:
    window = opened("results", "")
    window.click("How to avoid it: Rear exhaust hums at 45 to 55 %")
    assert window.pages.calls == [("show_fan", 1)]


def test_nothing_is_left_outside_the_folder_of_the_app(opened: Open) -> None:
    cache = QStandardPaths.StandardLocation.CacheLocation
    folder = Path(QStandardPaths.writableLocation(cache))
    before = set(folder.rglob("*"))
    opened("start", "")
    assert set(folder.rglob("*")) == before


def test_the_colours_change_at_once(opened: Open) -> None:
    window = opened("settings", "")
    assert window.bridge.shown.value("dark") is True
    window.bridge.choose_colours("light")
    assert window.bridge.shown.value("dark") is False


@pytest.mark.usefixtures("application")
@pytest.mark.parametrize("fault", ["start", "pump", "status"])
def test_a_fault_in_the_session_still_gives_the_fans_back(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, fault: str
) -> None:
    class Faulty(ExamplePages):
        broken = ""

        def check(self, name: str) -> None:
            if self.broken == name:
                raise RuntimeError("broken")

        @override
        def start(self) -> None:
            super().start()
            self.check("start")

        @override
        def pump(self) -> None:
            self.check("pump")
            self.broken = fault

        @override
        def status(self) -> FansStatus:
            self.check("status")
            return super().status()

    pages = Faulty("test", "running")
    pages.broken = "start" if fault == "start" else ""
    with pytest.raises(RuntimeError, match="broken"):
        show_pages(pages, tmp_path)
    assert pages.calls == [("start",), ("close",)]
    caplog.clear()


@pytest.mark.usefixtures("application")
def test_a_fault_in_the_drawing_still_gives_the_fans_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "Main.qml").write_text("import QtQuick\nWindow { colour: 1 }\n")
    monkeypatch.setattr(window_module, "_QML", tmp_path)
    pages = ExamplePages()
    with pytest.raises(WindowError):
        show_pages(pages, tmp_path)
    assert pages.calls == [("close",)]
    caplog.clear()


def test_the_window_fits_a_small_screen(application: QGuiApplication) -> None:
    room = application.primaryScreen().availableSize()
    window = Opened(application, ExamplePages()).window
    assert window.view.width() <= room.width()
    assert window.view.height() <= room.height()
    assert window.view.minimumWidth() <= room.width()
    window.close()


@pytest.mark.usefixtures("application")
def test_it_works_in_a_folder_with_any_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "Zwölf Lüfter 风扇 #1, 100 %20" / "qml"
    shutil.copytree(window_module._QML, folder)
    monkeypatch.setattr(window_module, "_QML", folder)
    assert "files ready" in check_qml()
    pages = ExamplePages()
    pages.closing = pages.can_close = True
    assert show_pages(pages, tmp_path) == 0


def test_a_window_that_cannot_be_drawn_gives_the_fans_back(
    application: QGuiApplication, tmp_path: Path
) -> None:
    pages = ExamplePages("test", "running")

    def fail() -> None:
        window = application.topLevelWindows()[0]
        assert isinstance(window, QQuickWindow)
        kind = QQuickWindow.SceneGraphError.ContextNotAvailable
        window.sceneGraphError.emit(kind, "No graphics")

    QTimer.singleShot(200, fail)
    with pytest.raises(WindowError, match="No graphics"):
        show_pages(pages, tmp_path)
    assert pages.calls == [("start",), ("close",)]


@pytest.mark.usefixtures("application")
def test_the_window_closes_when_people_close_it(tmp_path: Path) -> None:
    class Closing(ExamplePages):
        @override
        def pump(self) -> None:
            self.closing = self.can_close = True

    pages = Closing()
    assert show_pages(pages, tmp_path) == 0
    assert pages.calls == [("start",), ("close",)]
