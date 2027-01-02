import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace
from typing import override

import pytest
from demo_looks import LOOKS
from demo_states import LONG_NAME, STATES, session_in, until
from draw_pages import wait
from PySide6.QtCore import (
    QCoreApplication,
    QMetaObject,
    QObject,
    QPoint,
    QPointF,
    QStandardPaths,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import QAccessible, QGuiApplication, QImage
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest

from acousticurve.ui import desktop as desktop_module
from acousticurve.ui import window as window_module
from acousticurve.ui.bridge import Bridge
from acousticurve.ui.demo import DemoSession, DemoState
from acousticurve.ui.desktop import Desktop
from acousticurve.ui.pages import FansStatus, Page
from acousticurve.ui.session import Session
from acousticurve.ui.window import Window, WindowError, check_qml, show_pages


@pytest.fixture(autouse=True)
def quiet_qml(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    """Qt reports a mistake in a QML file as a warning, and draws on."""
    caplog.set_level(logging.WARNING)
    yield
    said = [r for r in caplog.get_records("call") if r.name == window_module.__name__]
    assert [r.getMessage() for r in said] == []


pytestmark = pytest.mark.usefixtures("clockwork")


class Opened:
    """The window, and somebody at its keyboard and mouse."""

    def __init__(self, application: QGuiApplication, session: Session) -> None:
        QAccessible.setActive(True)
        self.session = session
        self.bridge = Bridge(session)
        self.window = Window(application, self.bridge, Desktop(Path()))
        self.view = self.window.view
        self.view.requestActivate()
        assert QTest.qWaitForWindowActive(self.view)

    def until(self, condition: Callable[[], bool]) -> None:
        until(self.session, condition, self.refresh)

    def refresh(self) -> None:
        self.bridge.tick()
        QCoreApplication.processEvents()

    def press(self, key: Qt.Key) -> None:
        QTest.keyClick(self.view, key)
        QCoreApplication.processEvents()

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
        QCoreApplication.processEvents()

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
    application: QGuiApplication, tmp_path: Path
) -> Iterator[Callable[[str], Opened]]:
    windows: list[Opened] = []

    def show(state: str) -> Opened:
        folder = tmp_path / str(len(windows))
        folder.mkdir()
        windows.append(Opened(application, session_in(state, folder)))
        return windows[-1]

    yield show
    for one in windows:
        one.window.close()
        one.session.close()


type Open = Callable[[str], Opened]


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The addresses that the window opens, instead of a browser."""
    addresses: list[str] = []

    def browser(address: QUrl) -> None:
        addresses.append(address.toString())

    services = SimpleNamespace(openUrl=browser)
    monkeypatch.setattr(desktop_module, "QDesktopServices", services)
    return addresses


@pytest.mark.usefixtures("application")
def test_every_file_of_the_window_can_be_loaded() -> None:
    assert "files ready" in check_qml()


def test_nothing_moves_all_the_time_during_a_test() -> None:
    """An animation without end has the graphics card draw at the screen's own rate for
    hours, while the test listens. The veil is only there for the seconds in which the
    fans come back.
    """
    pages = Path(window_module.__file__).with_name("qml")
    endless = [p.name for p in pages.glob("*.qml") if "Infinite" in p.read_text()]
    assert endless == ["ClosingVeil.qml"]


@pytest.mark.parametrize("state", STATES)
def test_every_page_draws_and_every_stop_of_tab_has_a_name(
    opened: Open, state: str
) -> None:
    """And each state of the demo is what the design says."""
    window = opened(state)
    for known, (look, expected) in LOOKS.items():
        if known == state:
            assert look(window.session) == expected
    seen: list[QQuickItem] = []
    for _ in range(60):
        window.press(Qt.Key.Key_Tab)
        item = window.view.activeFocusItem()
        assert item is not None
        assert spoken(item), f"{item} has no name"
        if item in seen:
            return
        seen.append(item)


def test_from_start_to_a_stopped_test_with_the_keyboard_alone(opened: Open) -> None:
    window = opened("start")
    session = window.session

    def press(button: str) -> None:
        window.tab_to(button)
        window.press(Qt.Key.Key_Return)

    press("Select the fans")
    window.until(lambda: session.page == "fans")
    window.tab_to("Rear exhaust")
    window.press(Qt.Key.Key_Space)
    ticks = {f.name: f.ticked for f in session.fans_page().fans}
    assert [name for name, ticked in ticks.items() if ticked] == [
        "CPU cooler",
        "Front intake",
        "Top exhaust",
    ]
    press("Set up the microphone")
    window.until(lambda: session.page == "microphone")
    if session.microphone_page().state == "off":
        press("Start listening")
    window.until(lambda: session.microphone_page().next.enabled)
    press("Continue to the sound test")
    press("Start the sound test")
    assert session.testing
    press("Stop the test")
    window.until(lambda: not session.testing)
    assert session.status().lamp == "own"


def test_a_test_that_heard_nothing_leads_to_the_microphone(opened: Open) -> None:
    window = opened("ended-microphone")
    window.refresh()
    page = window.session.results_page()
    (message,) = page.messages
    assert window.focused() == page.title
    names = window.names()
    assert message.text in names
    assert page.sound is not None and page.sound.text in names
    assert "Background noise and the fans at full speed, by frequency" in " ".join(
        names
    )
    window.tab_to("Start again")
    window.click("Go to the Microphone page")
    assert window.session.page == "microphone"


@pytest.mark.parametrize(
    ("state", "order"),
    [
        ("ended", ["warm", "fans", "heard"]),
        ("ended-microphone", ["heard", "fans"]),
        ("stopped", ["fans", "heard"]),
        ("results", ["fans", "heard"]),
    ],
)
def test_what_matters_most_comes_first(
    opened: Open, state: str, order: list[str]
) -> None:
    window = opened(state)
    row = window.session.results_page().rows[0]
    parts = {
        "How hot your PC was": "warm",
        "Frequency spectrum": "heard",
        row.title: "fans",
    }
    places = {
        parts[name]: item.mapToScene(QPointF()).y()
        for item in window.items()
        if (name := spoken(item)) in parts
    }
    assert sorted(places, key=lambda part: places[part]) == order


@pytest.mark.parametrize("state", ["results", "ended", "fan-hums"])
def test_nothing_shows_through_the_footer(opened: Open, state: str) -> None:
    """Without a graphics card, Qt drew shapes there that were scrolled out of sight."""
    window = opened(state)
    scrolling = max(
        (i for i in window.items() if i.property("contentY") is not None),
        key=QQuickItem.width,
    )

    def footer() -> QImage:
        wait(20)
        whole = window.view.grabWindow()
        assert whole.pixel(228, 300) == whole.pixel(228, whole.height() - 5)
        top = round(scrolling.height()) + 2
        return whole.copy(226, top, whole.width() - 246, whole.height() - top)

    (content,) = scrolling.childItems()[:1]
    content.setVisible(False)
    alone = footer()
    content.setVisible(True)
    last = scrolling.property("contentHeight") - scrolling.height()
    for place in range(0, round(last), 40):
        scrolling.setProperty("contentY", place)
        assert footer() == alone, place


# One state for each set of buttons and notes that a footer can have.
FOOTERS = (
    "fans",
    "before-warm",
    "place",
    "results",
    "ended",
    "ended-microphone",
    "unfinished",
    "cooling",
    "cooling-everyday",
    "cooling-stopped",
    "cooling-results",
    "cooling-check-failed",
    "curves",
    "many-fans",
)


@pytest.mark.parametrize("state", FOOTERS)
def test_everything_in_a_footer_has_its_own_place(opened: Open, state: str) -> None:
    window = opened(state)
    window.view.resize(900, 640)
    for text_scale in (1.0, 1.5, 2.25):
        window.bridge.shown.insert("text_scale", text_scale)
        wait(100)
        check_footer(window)


def check_footer(window: Opened) -> None:
    page = next(i for i in window.items() if i.property("viewHeight") is not None)
    foot = page.childItems()[-1]
    inside = foot.mapRectToScene(foot.boundingRect())
    assert inside.height() < 640 * 0.6  # the page above it can still be read
    parts = footer_parts(foot)
    assert any(part.property("look") in ("primary", "stop") for part in parts)
    places = [part.mapRectToScene(part.boundingRect()) for part in parts]
    for part, place in zip(parts, places, strict=True):
        assert inside.contains(place), part.property("text")
    for one, other in combinations(range(len(parts)), 2):
        both = places[one].intersected(places[other])
        assert both.isEmpty(), (
            parts[one].property("text"),
            parts[other].property("text"),
        )


@pytest.mark.parametrize(
    ("state", "button"),
    [
        ("curves-same-fans", "Save as a new config"),
        ("cooling-same-fans", "Check the new speeds"),
        ("saved-same-fans", "Use these curves"),
    ],
)
def test_people_say_with_the_keyboard_that_the_fans_are_the_same(
    opened: Open, state: str, button: str
) -> None:
    window = opened(state)
    window.refresh()
    assert not window.find(button).isEnabled()
    (question,) = [name for name in window.names() if "Rear exhaust shows no" in name]
    assert "cannot compare it with this test" in question
    window.tab_to("No, I changed them")
    window.tab_to("Yes, the same fans")
    window.press(Qt.Key.Key_Return)
    window.refresh()
    assert window.find(button).isEnabled()
    assert "Yes, the same fans" not in window.names()


def test_people_take_back_with_the_keyboard_that_a_fan_is_the_same(
    opened: Open,
) -> None:
    window = opened("curves-said-same")
    window.refresh()
    assert window.find("Save as a new config").isEnabled()
    assert "You said today that Rear exhaust is still the same fan." in window.names()
    window.tab_to("I changed it")
    window.press(Qt.Key.Key_Return)
    window.refresh()
    assert "Save as a new config" not in window.names()
    assert "Check the new speeds" in window.names()


@pytest.mark.parametrize(
    ("answer", "allowed"), [("Yes, check once a day", True), ("No", False)]
)
def test_people_say_once_whether_it_may_look_for_new_versions(
    opened: Open, answer: str, allowed: bool
) -> None:
    window = opened("start")
    window.refresh()
    (question,) = [name for name in window.names() if "check for new versions?" in name]
    assert "GitHub" in question and "never sent" in question
    window.press(Qt.Key.Key_Tab)
    assert window.view.activeFocusItem() is not None
    window.tab_to(answer)
    window.press(Qt.Key.Key_Return)
    window.refresh()
    assert window.session.update_panel().allowed == allowed
    assert not window.session.update_panel().asks
    assert answer not in window.names()
    title = window.view.activeFocusItem()
    assert title is not None and spoken(title).startswith("Find out which fan speeds")


def test_the_question_is_never_in_the_way_of_the_first_test(opened: Open) -> None:
    """Nothing waits for an answer, and it comes after everything else on the page."""
    window = opened("start")
    window.refresh()
    below = window.find("Overheat protection")
    yes = window.find("Yes, check once a day")
    assert yes.mapToScene(QPointF()).y() > below.mapToScene(QPointF()).y()
    assert window.session.start_page().next.enabled
    window.click("Select the fans")
    assert window.session.page == "fans"
    assert "Yes, check once a day" not in window.names()


def test_a_newer_version_is_on_start_and_beside_every_page(
    opened: Open, web: list[str]
) -> None:
    window = opened("start-update")
    window.refresh()
    assert window.names().count("Version 9.9.9 is available") == 2
    window.tab_to("See what's new")
    window.press(Qt.Key.Key_Return)
    page = "https://github.com/acousticurve/acousticurve/releases/tag/v9.9.9"
    assert web == [page]
    window.session.show("live")
    window.refresh()
    assert window.names().count("Version 9.9.9 is available") == 1


@pytest.mark.usefixtures("application")
def test_only_our_own_pages_are_opened_as_a_release(web: list[str]) -> None:
    """The address is kept in a file, where any program could change it."""
    desktop = Desktop(Path())
    desktop.show_release("https://example.com/acousticurve")
    desktop.show_release("file:///C:/Windows/System32/calc.exe")
    assert web == []


@pytest.mark.parametrize("size", [(1100, 760), (900, 640), (900, 600), (900, 560)])
def test_who_controls_the_fans_stays_in_sight_beside_a_newer_version(
    opened: Open, size: tuple[int, int]
) -> None:
    window = opened("start-update")
    window.view.resize(*size)
    wait(100)
    window.refresh()
    assert window.view.height() == size[1]
    status = next(i for i in window.items() if spoken(i).startswith("Your fans"))
    bottom = status.mapRectToScene(status.boundingRect()).bottom()
    assert bottom <= size[1]


def test_settings_switch_the_daily_look_and_look_at_once(opened: Open) -> None:
    window = opened("settings")
    window.refresh()
    assert "Not checked yet." in window.names()
    window.tab_to("Check for new versions once a day")
    window.press(Qt.Key.Key_Space)
    window.refresh()
    assert window.session.update_panel().allowed
    window.press(Qt.Key.Key_Space)
    window.refresh()
    assert not window.session.update_panel().allowed
    window.tab_to("Check now")
    window.press(Qt.Key.Key_Return)
    window.until(lambda: window.session.update_panel().can_check)
    window.refresh()
    assert window.focused() == "Check now", "also after it was greyed out"
    assert any("You have the newest version." in name for name in window.names())


@pytest.mark.parametrize("text_scale", [1.0, 1.5, 2.25])
@pytest.mark.parametrize("state", ["start", "start-update", "settings-update"])
def test_what_is_said_of_new_versions_is_inside_the_page(
    opened: Open, state: str, text_scale: float
) -> None:
    window = opened(state)
    window.view.resize(900, 640)
    window.bridge.shown.insert("text_scale", text_scale)
    wait(100)
    words = ("Yes, check once a day", "See what's new", "Check now", "9.9.9")
    found = [i for i in window.items() if any(w in spoken(i) for w in words)]
    assert found
    for item in found:
        place = item.mapRectToScene(item.boundingRect())
        assert place.left() >= 0 and place.right() <= 900, spoken(item)


def test_the_position_is_checked_with_the_keyboard_alone(opened: Open) -> None:
    window = opened("microphone")
    window.refresh()
    window.tab_to("Check position")
    window.press(Qt.Key.Key_Return)
    window.until(lambda: window.session.testing)
    window.refresh()
    assert window.focused() not in ("Stop the check", ""), "a stray key would end it"
    assert "Continue to the sound test" not in window.names()
    assert "Back" not in window.names()
    window.until(lambda: not window.session.testing)
    window.refresh()
    wait(100)
    assert window.focused() == "Check the position (optional)"
    assert any(name.startswith("Good position.") for name in window.names())
    window.tab_to("Check again")


@pytest.mark.parametrize("answer", ["Yes, start the test", "No, check it again"])
def test_people_say_with_the_keyboard_whether_the_microphone_was_moved(
    opened: Open, answer: str
) -> None:
    window = opened("position-good")
    window.session.show("test")
    window.until(lambda: window.session.test_page().next.enabled)
    window.refresh()
    window.tab_to("Start the sound test")
    window.press(Qt.Key.Key_Return)
    window.refresh()
    asked = window.view.activeFocusItem()
    assert asked is not None
    assert spoken(asked).startswith("Are the microphone's position and input volume")
    place = asked.mapRectToScene(asked.boundingRect())
    assert place.top() >= 0 and place.bottom() <= window.view.height()
    window.press(Qt.Key.Key_Return)
    window.press(Qt.Key.Key_Space)
    assert not window.session.testing, "a stray key is no answer"
    window.tab_to(answer)
    window.press(Qt.Key.Key_Return)
    window.until(lambda: window.session.testing)
    window.refresh()
    assert "Stop the test" in window.names()
    titles: list[str] = []

    def measures() -> bool:
        titles.append(window.session.test_page().title)
        return titles[-1].startswith("Measuring")

    window.until(measures)
    assert ("Position the microphone" in titles) == answer.startswith("No")
    assert window.focused() not in ("Stop the test", "")


@pytest.mark.parametrize("size", [(1100, 760), (900, 640)])
@pytest.mark.parametrize("text_scale", [1.0, 1.5, 2.25])
def test_the_question_before_the_test_comes_into_sight(
    opened: Open, size: tuple[int, int], text_scale: float
) -> None:
    window = opened("position-good")
    window.view.resize(*size)
    window.session.show("test")
    window.until(lambda: window.session.test_page().next.enabled)
    window.refresh()
    window.bridge.shown.insert("text_scale", text_scale)
    wait(100)
    for _ in range(2):  # the second time, it is where it was before
        window.tab_to("Start the sound test")
        window.press(Qt.Key.Key_Return)
        window.refresh()
        wait(200)
        asked = window.view.activeFocusItem()
        assert asked is not None
        assert spoken(asked).startswith("Are the microphone's position")
        place = asked.mapRectToScene(asked.boundingRect())
        button = window.find("Start the sound test")
        bottom = button.mapRectToScene(button.boundingRect()).top()
        whole = place.top() >= 0 and place.bottom() <= bottom
        assert whole or 0 <= place.top() <= 0.1 * size[1], (place, bottom)
        window.session.show("fans")
        window.refresh()
        window.session.show("test")
        window.refresh()
        wait(100)


@pytest.mark.parametrize("state", ["position-place", "place"])
def test_why_the_fans_still_run_is_said_once_and_above_the_hints(
    opened: Open, state: str
) -> None:
    window = opened(state)
    window.view.resize(1100, 760)
    window.refresh()
    (why,) = [name for name in window.names() if "full speed" in name]
    assert "on purpose while you move the microphone" in why
    check = window.session.microphone_page().check
    assert check is not None
    place = window.session.test_page().place or check.place
    assert place is not None
    told, hint = (
        window.find(name).mapToScene(QPointF()).y() for name in (why, place.advice)
    )
    assert told < hint


def test_a_check_is_stopped_with_the_keyboard(opened: Open) -> None:
    window = opened("position-place")
    window.refresh()
    window.tab_to("Check this position")
    window.tab_to("Stop the check")
    window.press(Qt.Key.Key_Return)
    window.until(lambda: not window.session.testing)
    window.refresh()
    assert any(name.startswith("Not a good position") for name in window.names())


@pytest.mark.parametrize("size", [(1100, 760), (900, 640)])
@pytest.mark.parametrize("meanwhile", ["microphone", "live"])
@pytest.mark.parametrize("text_scale", [1.0, 2.25])
def test_what_was_found_comes_into_sight(
    opened: Open, meanwhile: Page, size: tuple[int, int], text_scale: float
) -> None:
    window = opened("microphone")
    window.view.resize(*size)
    window.session.show("start")
    window.refresh()
    window.bridge.shown.insert("text_scale", text_scale)
    window.session.show("microphone")
    window.refresh()
    wait(100)
    window.session.check_position()
    window.session.show(meanwhile)
    window.refresh()
    window.until(lambda: not window.session.testing)
    window.refresh()
    wait(200)
    found = next(i for i in window.items() if spoken(i).startswith("Good position."))
    place = found.mapRectToScene(found.boundingRect())
    button = window.find("Continue to the sound test")
    bottom = button.mapRectToScene(button.boundingRect()).top()
    assert place.top() >= 0 and place.bottom() <= bottom
    assert window.focused() == "Check the position (optional)"


def test_how_warm_the_pc_is_stands_in_sight_beside_the_button(opened: Open) -> None:
    window = opened("before-warm")
    window.view.resize(1100, 760)
    window.session.show("microphone")
    window.refresh()
    wait(100)
    note = next(i for i in window.items() if "You can start once" in spoken(i))
    assert "84 °C" in spoken(note)
    foot = window.find("Continue to the sound test")
    bottom = foot.mapRectToScene(foot.boundingRect()).top()
    assert note.mapRectToScene(note.boundingRect()).bottom() <= bottom
    assert not window.find("Check position").isEnabled()


def test_without_fans_the_page_leads_to_them_with_the_keyboard(opened: Open) -> None:
    window = opened("microphone")
    window.session.answer_water("ask")
    window.refresh()
    window.tab_to("Go to the Fans page")
    window.press(Qt.Key.Key_Return)
    window.refresh()
    assert window.session.page == "fans"
    assert window.focused() == "Which fans do you want to test?"


def test_the_button_says_before_the_press_what_a_check_does(opened: Open) -> None:
    window = opened("microphone")
    window.view.resize(1100, 760)
    wait(100)
    button = window.find("Check position")
    assert button.mapRectToScene(button.boundingRect()).bottom() <= 760 - 64
    interface = QAccessible.queryAccessibleInterface(button)
    assert interface is not None
    description = interface.text(QAccessible.Text.Description)
    assert "run at full speed, then stop" in description
    assert "restored afterwards" in description


@pytest.mark.parametrize(
    "focus", ["Refresh", "Stop listening", "Check position", "Microphone type"]
)
def test_a_new_microphone_takes_neither_the_focus_nor_the_place(
    opened: Open, focus: str
) -> None:
    window = opened("microphone")
    window.view.resize(900, 640)
    window.session.show("start")
    window.refresh()
    window.session.show("microphone")
    window.refresh()
    wait(100)
    window.tab_to(focus)
    wait(300)
    before = window.find("Check the position (optional)")
    place = before.mapRectToScene(before.boundingRect())
    told = window.session._microphones
    first = told.running
    assert first is not None
    told._devices_changed(True)
    names: set[str] = set()

    def again() -> bool:
        names.update(window.names())
        return told.running not in (None, first)

    window.until(again)
    window.refresh()
    wait(100)
    assert window.focused() == focus
    after = window.find("Check the position (optional)")
    moved = after.mapRectToScene(after.boundingRect()).top() - place.top()
    assert abs(moved) < 1
    assert "Starting the microphone..." not in names
    assert "Start listening" not in names


def test_the_hint_to_refresh_is_on_the_page(opened: Open) -> None:
    window = opened("microphone")
    hint = "A microphone may have been connected. Press Refresh to look for it."
    window.refresh()
    assert hint not in window.names()
    window.session._microphones._devices_changed(None)
    window.refresh()
    assert hint in window.names()
    window.click("Refresh")
    window.until(lambda: hint not in window.names())


def test_the_placement_guide_is_on_the_microphone_page(
    opened: Open, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[Path] = []
    monkeypatch.setattr(desktop_module, "_open", shown.append)
    window = opened("microphone")
    window.tab_to("Placement guide")
    window.press(Qt.Key.Key_Return)
    assert [path.name for path in shown] == ["microphone.md"] and shown[0].is_file()


@pytest.mark.parametrize("text_scale", [1.0, 2.25])
def test_both_answers_about_the_fans_are_inside_the_page(
    opened: Open, text_scale: float
) -> None:
    window = opened("curves-same-fans")
    window.view.resize(900, 640)
    window.bridge.shown.insert("text_scale", text_scale)
    wait(100)
    for name in ("No, I changed them", "Yes, the same fans"):
        item = window.find(name)
        assert item.mapRectToScene(item.boundingRect()).right() < 900 - 24


def footer_parts(item: QQuickItem) -> list[QQuickItem]:
    """Its buttons and texts."""
    if not item.isVisible():
        return []
    if item.property("text"):
        return [item]
    return [part for child in item.childItems() for part in footer_parts(child)]


def chart_of(window: Opened) -> QQuickItem:
    return next(i for i in window.items() if spoken(i).startswith("Temperatures"))


@pytest.mark.parametrize(
    "state",
    [
        "position-full-speed",
        "position-cooling",
        "position-running",
        "same-place-running",
        "room",
        "checked",
    ],
)
@pytest.mark.usefixtures("windows_font")
def test_all_that_the_check_has_heard_fits_without_scrolling(
    opened: Open, state: str
) -> None:
    """Up to the moment with the longest text beside the phases, or to the end."""
    window = opened(state)
    window.view.resize(1100, 760)
    looked_at: set[str] = set()
    while not looked_at & {"", "Less than a minute left"}:
        window.refresh()
        window.view.grabWindow()  # a whole frame, so the layout is finished
        check = window.session.check_now()
        assert check is not None and len(check.lines) == 4
        looked_at.add(check.time_left.removesuffix(" for this check"))
        scrolling = next(
            i for i in window.items() if i.property("contentY") is not None
        )
        bottom = scrolling.mapRectToScene(scrolling.boundingRect()).bottom()
        for line in check.lines:
            item = window.find(f"{line.name}: {line.text}")
            assert item.mapRectToScene(item.boundingRect()).bottom() <= bottom


POSITIONS = (
    "position-first",
    "position-ready",
    "position-air",
    "position-moved",
    "test-position",
)


@pytest.mark.parametrize("state", POSITIONS)
@pytest.mark.usefixtures("windows_font")
def test_all_that_helps_to_position_it_fits_without_scrolling(
    opened: Open, state: str
) -> None:
    window = opened(state)
    window.view.resize(1100, 760)
    window.refresh()
    window.view.grabWindow()
    check = window.session.check_now()
    assert check is not None
    scrolling = next(i for i in window.items() if i.property("contentY") is not None)
    bottom = scrolling.mapRectToScene(scrolling.boundingRect()).bottom()
    lines = [f"{line.name}: {line.text}" for line in check.lines]
    for name in ("Check this position", *lines):
        item = window.find(name)
        assert item.mapRectToScene(item.boundingRect()).bottom() <= bottom


def test_people_go_on_with_the_keyboard_once_it_is_in_its_place(opened: Open) -> None:
    window = opened("position-first")
    window.refresh()
    window.tab_to("Check this position")
    window.press(Qt.Key.Key_Return)
    window.until(
        lambda: getattr(window.session.check_now(), "position", window) is None
    )
    window.refresh()
    assert "Check this position" not in window.names()
    assert window.focused() not in ("Stop the check", "")


@pytest.mark.usefixtures("windows_font")
def test_the_chart_and_four_fans_fit_without_scrolling(opened: Open) -> None:
    """Once the microphone's position is checked."""
    window = opened("running")
    window.view.resize(1100, 760)
    window.refresh()
    window.view.grabWindow()  # a whole frame, so the layout is finished
    scrolling = next(i for i in window.items() if i.property("contentY") is not None)
    bottom = scrolling.mapRectToScene(scrolling.boundingRect()).bottom()
    strips = [f.strip.spoken for f in window.session.test_page().fans]
    assert len(strips) == 4
    chart = chart_of(window)
    assert chart.height() >= 180
    for item in (chart, *(window.find(strip) for strip in strips)):
        assert item.mapRectToScene(item.boundingRect()).bottom() <= bottom
    drawn = {i.property("text") for i in window.items()}
    assert {"CPU", "Selected fans stopped", "Fans speed up above this"} <= drawn


def test_the_chart_of_a_finished_test_is_on_results(opened: Open) -> None:
    window = opened("results")
    assert "Temperatures during the test" in window.names()
    chart = window.session.temperatures()
    assert chart is not None and chart.spoken in window.names()
    nothing = opened("stopped-early")
    assert not any(name.startswith("Temperatures") for name in nothing.names())


def test_the_rail_leads_back_to_a_running_test(opened: Open) -> None:
    window = opened("running")
    assert "Sound test, running, open now" in window.names()
    window.click("Live spectrum")
    assert window.session.page == "live"
    window.click("Sound test, running")
    assert window.session.page == "test"
    assert window.session.testing


@pytest.mark.parametrize(
    ("state", "button"),
    [("place", "Continue anyway"), ("place-good", "Check this position")],
)
def test_a_place_can_be_chosen_with_the_keyboard(
    opened: Open, state: str, button: str
) -> None:
    window = opened(state)
    window.refresh()
    place = window.session.test_page().place
    assert place is not None and place.advice in window.names()
    assert ("Continue anyway" in window.names()) == (state == "place")
    window.tab_to(button)
    window.press(Qt.Key.Key_Return)
    window.until(lambda: window.session.test_page().place is None)
    assert window.session.test_page().title == "Checking this position"
    assert window.focused() == "Checking this position", "not on Stop"


def test_a_stray_key_after_starting_a_test_does_not_stop_it(opened: Open) -> None:
    window = opened("before")
    window.tab_to("Start the sound test")
    for key in (Qt.Key.Key_Return, Qt.Key.Key_Return, Qt.Key.Key_Space):
        window.press(key)
    assert window.session.testing
    assert not window.session.test_page().stopping
    assert window.focused() == window.session.test_page().title


def test_a_new_page_begins_at_its_title(opened: Open) -> None:
    window = opened("start")
    window.click("Select the fans")
    assert window.focused() == "Which fans do you want to test?"
    window.click("Set up the microphone")
    assert window.focused() == "Which microphone do you want to use?"
    window.press(Qt.Key.Key_Tab)
    assert window.focused() == "HD Webcam"


def test_the_keyboard_can_scroll_a_long_page(opened: Open) -> None:
    window = opened("fan-hums")
    title = window.find("Rear exhaust hums at 45 to 55%")
    top = title.mapToScene(QPointF()).y()
    window.press(Qt.Key.Key_PageDown)
    assert title.mapToScene(QPointF()).y() < top
    window.press(Qt.Key.Key_Home)
    assert title.mapToScene(QPointF()).y() == top


def test_escape_goes_back_but_not_during_a_test(opened: Open) -> None:
    window = opened("fans")
    window.press(Qt.Key.Key_Escape)
    assert window.session.page == "start"
    testing = opened("running")
    testing.press(Qt.Key.Key_Escape)
    assert testing.session.page == "test"
    assert not testing.session.test_page().stopping


def test_arrows_choose_a_microphone(opened: Open) -> None:
    window = opened("microphone-off")
    window.tab_to("HD Webcam")
    window.press(Qt.Key.Key_Down)
    assert [m.chosen for m in window.session.microphone_page().real] == [
        False,
        True,
        False,
    ]


def test_a_microphone_that_is_pulled_out_leaves_the_list_quietly(
    opened: Open, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = opened("microphone-off")
    microphones = window.session._microphones
    monkeypatch.setattr(microphones, "_devices", microphones._devices[:1])
    window.refresh()
    assert len(window.session.microphone_page().real) == 1


def test_new_readings_leave_the_keyboard_where_it_is(opened: Open) -> None:
    window = opened("fans")
    window.tab_to("Front intake")
    window.session.tick("demo/cpu", True)
    window.refresh()
    assert window.focused() == "Front intake"


def test_the_window_is_drawn_until_the_fans_are_back(opened: Open) -> None:
    window = opened("running")
    ends: list[bool] = []
    window.bridge.ended.connect(lambda: ends.append(True))
    window.view.close()
    wait(30)
    assert window.view.isVisible()
    assert (
        "Restoring your fan settings. The window closes in about 15 seconds."
        in window.names()
    )
    assert ends == []
    window.until(lambda: ends != [])
    assert window.session.status().lamp == "own"


def test_the_window_stays_open_when_the_fans_do_not_come_back(opened: Open) -> None:
    window = opened("not-back")
    ends: list[bool] = []
    window.bridge.ended.connect(lambda: ends.append(True))
    window.refresh()
    left = window.session.fans_left
    assert left is not None
    assert (
        f"Your fan settings are not restored yet. {left.fact} {left.text}"
        in window.names()
    )
    assert "Restoring your fan settings" not in window.names()
    assert window.focused() == "Close AcoustiCurve"
    assert window.view.isVisible() and ends == []
    window.press(Qt.Key.Key_Return)
    assert ends == [True]


def test_closing_the_window_a_second_time_closes_it(opened: Open) -> None:
    window = opened("not-back")
    ends: list[bool] = []
    window.bridge.ended.connect(lambda: ends.append(True))
    window.refresh()
    assert ends == []
    window.view.close()
    wait(30)
    assert ends == [True]


def test_what_is_left_of_a_stopped_test_is_the_main_button(opened: Open) -> None:
    window = opened("unfinished")
    page = window.session.results_page()
    assert page.next is not None and page.next.note in window.names()
    window.click(page.next.label)
    assert window.session.page == "microphone"  # which has to listen first


def test_a_row_shows_its_fan(opened: Open) -> None:
    window = opened("results")
    window.click("How to avoid it: Rear exhaust hums at 45 to 55%")
    assert window.session.page == "fan"
    assert window.focused() == "Rear exhaust hums at 45 to 55%"


def test_loudness_is_on_results_and_on_the_page_of_a_fan(opened: Open) -> None:
    window = opened("results")
    window.refresh()
    page = window.session.results_page()
    assert page.loudest and page.loudest in window.names()
    said = " ".join(window.names())
    assert all(f"{r.text} {r.loudness}" in said for r in page.rows)
    window.click("How to avoid it: Rear exhaust hums at 45 to 55%")
    window.refresh()
    assert window.session.fan_page().loudness in window.names()


def test_an_old_fancontrol_can_be_replaced_and_tried_again(
    opened: Open, web: list[str]
) -> None:
    window = opened("old-fancontrol")
    window.click("Get FanControl")
    assert web == ["https://github.com/Rem0o/FanControl.Releases"]
    window.click("Try again")
    assert window.session.status().lamp == "looking"


def test_a_missing_cpu_temperature_can_be_looked_for_again(opened: Open) -> None:
    window = opened("no-cpu")
    window.click("Try again")
    assert window.session.status().lamp == "looking"


def test_the_fans_page_speaks_of_the_pump(opened: Open) -> None:
    window = opened("fans")
    note = window.session.fans_page().pump_note
    assert note is not None and "pump" in note.text
    assert f"{note.fact} {note.text}" in window.names()
    assert "Possible pumps" in window.names()
    window.click("No")
    window.refresh()
    assert not [name for name in window.names() if "possible pump" in name.lower()]
    assert "Your PC has no water cooling." in window.names()
    window.click("Change answer")
    window.refresh()
    window.click("Yes")
    window.refresh()
    assert "Possible pumps" in window.names()


def test_settings_opens_the_folder_and_the_licences(
    opened: Open, web: list[str]
) -> None:
    window = opened("settings")
    for button in ("Show folder", "Licences"):
        window.tab_to(button)
        window.press(Qt.Key.Key_Return)
    assert [address.partition(":")[0] for address in web] == ["file", "file"]


def save_in(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rather than in the real folder of whoever runs the tests."""

    def folder_of(_: object) -> str:
        return str(folder)

    places = SimpleNamespace(
        StandardLocation=QStandardPaths.StandardLocation, writableLocation=folder_of
    )
    monkeypatch.setattr(desktop_module, "QStandardPaths", places)


def preview(window: Opened) -> QQuickItem:
    return next(i for i in window.items() if spoken(i).startswith("Picture: "))


def test_a_result_is_shared_with_the_keyboard_alone(
    opened: Open, application: QGuiApplication
) -> None:
    window = opened("results")
    window.tab_to("Share")
    window.press(Qt.Key.Key_Return)
    assert window.focused() == "Copy picture"
    stops: list[str] = []
    while "Copy picture" not in stops:
        window.press(Qt.Key.Key_Tab)
        stops.append(window.focused())
    assert stops == [
        "Save picture",
        "Copy as text",
        "Save a report",
        "Close",
        "Show fan names",
        "Picture theme",
        "Copy picture",
    ], "and never the page behind it"
    window.press(Qt.Key.Key_Return)
    wait(200)
    assert "Copied. Paste it into Discord, Reddit or an email." in window.names()
    image = application.clipboard().image()
    assert (image.width(), image.height()) == (1080, 1080)
    assert not image.hasAlphaChannel()
    window.tab_to("Copy as text")
    window.press(Qt.Key.Key_Return)
    named, numbered = window.session.share_panel().cards
    assert application.clipboard().text() == named.text
    window.tab_to("Show fan names")
    window.press(Qt.Key.Key_Space)
    assert spoken(preview(window)) == f"Picture: {numbered.text}"
    assert not any(name.startswith("Copied.") for name in window.names())
    window.tab_to("Copy as text")
    window.press(Qt.Key.Key_Return)
    assert application.clipboard().text() == numbered.text
    window.press(Qt.Key.Key_Escape)
    assert not window.session.share_panel().is_open
    assert window.session.page == "results"
    assert window.focused() == "Share"


@pytest.mark.parametrize("scaling", ["1.25", "1.5", "1.75", "2.5"])
def test_the_picture_has_one_size_on_every_screen(scaling: str) -> None:
    test = f"{__file__}::{test_a_result_is_shared_with_the_keyboard_alone.__name__}"
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:xdist", "-o", "addopts="]
    ran = subprocess.run(
        [*command, "-p", "no:cacheprovider", test],
        env=os.environ | {"QT_SCALE_FACTOR": scaling},
        cwd=Path(__file__).parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 0, ran.stdout


def test_the_picture_begins_with_the_colours_of_the_window(
    opened: Open, application: QGuiApplication
) -> None:
    window = opened("results")

    def copied() -> str:
        window.click("Copy picture")
        wait(200)
        return application.clipboard().image().pixelColor(20, 20).name()

    for colours, canvas in (("dark", "#12181a"), ("light", "#f5f8f8")):
        window.bridge.choose_colours(colours)
        window.click("Share")
        assert copied() == canvas
        window.click("Close")
    window.click("Share")
    window.tab_to("Picture theme")
    window.press(Qt.Key.Key_Up)
    assert copied() == "#12181a"
    assert window.bridge.shown.value("dark") is False


@pytest.mark.parametrize("there", [True, False])
def test_the_picture_is_saved_where_people_say(
    opened: Open,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    web: list[str],
    there: bool,
) -> None:
    pictures = tmp_path / "Pictures"
    if there:
        pictures.mkdir()
    save_in(pictures, monkeypatch)
    window = opened("results")
    window.click("Share")
    window.click("Save picture")
    (dialog,) = [
        one
        for item in window.items()
        if isinstance(one := item.property("item"), QObject)
        and not isinstance(one, QQuickItem)
    ]
    assert QMetaObject.invokeMethod(dialog, "accept")
    wait(300)
    names = window.names()
    if not there:
        said = "It was not saved. Could not write to Pictures."
        assert any(name.startswith(said) for name in names)
        assert "Open folder" not in names
        return
    assert "Saved. AcoustiCurve result.png is in Pictures." in names
    assert QImage(str(pictures / "AcoustiCurve result.png")).width() == 1080
    again = Desktop(Path()).place_for_picture().fileName()
    assert again == "AcoustiCurve result (2).png"
    monkeypatch.setattr(sys, "platform", "linux")  # no Explorer on somebody's screen
    window.click("Open folder")
    assert [Path(QUrl(one).toLocalFile()) for one in web] == [pictures]


@pytest.mark.parametrize("size", [(900, 640), (1600, 1000)])
@pytest.mark.parametrize("text_scale", [1.0, 2.25])
def test_the_panel_fits_and_all_of_it_can_be_reached(
    opened: Open, size: tuple[int, int], text_scale: float
) -> None:
    window = opened("share-several")
    window.view.resize(*size)
    window.bridge.shown.insert("text_scale", text_scale)
    wait(50)
    for name in (
        "Show fan names",
        "Copy picture",
        "Copy as text",
        "Save a report",
        "Close",
    ):
        window.tab_to(name)
        item = window.find(name)
        area = item.mapRectToScene(item.boundingRect())
        assert area.left() >= 0 and area.top() >= 0, name
        assert area.right() <= size[0] and area.bottom() <= size[1], name


def test_there_is_nothing_to_share_before_something_was_measured(opened: Open) -> None:
    window = opened("stopped-early")
    assert "Share" not in window.names()
    window.session.open_share()
    assert not window.session.share_panel().is_open


@pytest.mark.parametrize("state", ["results", "stopped-early", "settings"])
def test_a_report_can_be_saved_with_the_keyboard_alone(
    opened: Open,
    web: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    state: str,
) -> None:
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    save_in(downloads, monkeypatch)
    window = opened(state)
    if state == "results":
        window.tab_to("Share")
        window.press(Qt.Key.Key_Return)
    window.tab_to("Save a report")
    window.press(Qt.Key.Key_Return)
    assert window.focused() == "Choose where to save it"
    window.press(Qt.Key.Key_Tab)
    window.press(Qt.Key.Key_Tab)
    assert window.focused() == "Choose where to save it", "the page is behind it"
    window.press(Qt.Key.Key_Return)
    loaded = [item.property("item") for item in window.items()]
    (dialog,) = [
        one
        for one in loaded
        if isinstance(one, QObject) and not isinstance(one, QQuickItem)
    ]
    assert QMetaObject.invokeMethod(dialog, "accept")
    # Windows does this by itself once its own dialog is gone.
    window.view.requestActivate()
    assert QTest.qWaitForWindowActive(window.view)
    window.until(lambda: window.session.report_panel().state == "saved")
    name = window.session.report_panel().name
    assert [p.name for p in downloads.iterdir()] == [name]
    another = Desktop(Path()).in_downloads(name).fileName()
    assert another == name.replace(".zip", " (2).zip")
    assert window.focused() == "Open folder"
    monkeypatch.setattr(sys, "platform", "linux")  # no Explorer on somebody's screen
    window.press(Qt.Key.Key_Return)
    assert len(web) == 1 and web[0].startswith("file:")
    window.press(Qt.Key.Key_Escape)
    assert window.session.report_panel().state == "closed"
    assert window.focused() == ("Share" if state == "results" else "Save a report")


def test_a_card_that_fancontrol_does_not_read_is_explained(
    opened: Open, web: list[str]
) -> None:
    window = opened("many-fans")
    window.tab_to("What this means")
    window.press(Qt.Key.Key_Return)
    (page,) = web
    assert Path(QUrl(page).toLocalFile()).name == "fancontrol-settings.md"
    assert Path(QUrl(page).toLocalFile()).exists()
    assert "What this means" not in opened("fans").names()


def test_parts_of_an_unknown_kind_have_a_heading(opened: Open) -> None:
    assert opened("many-fans").names().count("Others") == 1
    assert "Others" not in opened("fans").names()


def test_names_are_shown_as_they_are(opened: Open) -> None:
    """Not as HTML, which Qt sees in anything between < and >."""
    assert f"{LONG_NAME} 1" in opened("many-fans").names()


def test_nothing_is_left_outside_the_folder_of_the_app(opened: Open) -> None:
    cache = QStandardPaths.StandardLocation.CacheLocation
    folder = Path(QStandardPaths.writableLocation(cache))
    before = set(folder.rglob("*"))
    opened("start")
    assert set(folder.rglob("*")) == before


def test_the_colours_change_at_once(opened: Open) -> None:
    window = opened("settings")
    window.bridge.choose_colours("dark")
    assert window.bridge.shown.value("dark") is True
    window.bridge.choose_colours("light")
    assert window.bridge.shown.value("dark") is False


class Faulty(DemoSession):
    """Breaks once, in the named call, and counts how often it is closed."""

    def __init__(self, folder: Path, state: DemoState, fault: str) -> None:
        super().__init__(folder, state)
        self.fault = fault
        self.taken_at_fault: dict[str, float] = {}
        self.closed = 0

    def fail(self, name: str) -> None:
        if self.fault == name and (name == "start" or self._pc.taken):
            self.fault = ""
            self.taken_at_fault = self._pc.taken
            raise RuntimeError("broken")

    @property
    def taken(self) -> dict[str, float]:
        return self._pc.taken

    @override
    def start(self) -> None:
        super().start()
        self.fail("start")

    @override
    def pump(self) -> None:
        super().pump()
        self.fail("pump")

    @override
    def status(self) -> FansStatus:
        self.fail("status")
        return super().status()

    @override
    def close(self) -> None:
        super().close()
        self.closed += 1


@pytest.mark.usefixtures("application")
@pytest.mark.parametrize("fault", ["start", "pump", "status"])
def test_a_fault_in_the_session_still_gives_the_fans_back(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, fault: str
) -> None:
    session = Faulty(tmp_path, "running", fault)
    with pytest.raises(RuntimeError, match="broken"):
        show_pages(session, tmp_path)
    assert (session.taken_at_fault != {}) == (fault != "start")
    assert session.taken == {}
    assert session.closed == 1
    caplog.clear()


@pytest.mark.usefixtures("application")
def test_a_fault_gives_the_fans_back_before_the_window_goes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    session = Faulty(tmp_path, "running", "pump")
    taken: list[dict[str, float]] = []
    close = Window.close

    def note(window: Window) -> None:
        taken.append(session.taken)
        close(window)

    monkeypatch.setattr(Window, "close", note)
    with pytest.raises(RuntimeError, match="broken"):
        show_pages(session, tmp_path)
    assert session.taken_at_fault != {} and taken == [{}]
    caplog.clear()


@pytest.mark.usefixtures("application")
def test_a_fault_in_the_drawing_still_closes_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "Main.qml").write_text("import QtQuick\nWindow { colour: 1 }\n")
    monkeypatch.setattr(window_module, "_QML", tmp_path)
    session = Faulty(tmp_path, "start", "")
    with pytest.raises(WindowError):
        show_pages(session, tmp_path)
    assert session.closed == 1
    caplog.clear()


def test_the_window_fits_a_small_screen(
    application: QGuiApplication, opened: Open
) -> None:
    room = application.primaryScreen().availableSize()
    view = opened("start").view
    assert view.width() <= room.width()
    assert view.height() <= room.height()
    assert view.minimumWidth() <= room.width()


@pytest.mark.usefixtures("application")
def test_it_works_in_a_folder_with_any_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "Zwölf Lüfter 风扇 #1, 100%20" / "qml"
    shutil.copytree(window_module._QML, folder)
    monkeypatch.setattr(window_module, "_QML", folder)
    assert "files ready" in check_qml()
    session = DemoSession(tmp_path)
    session.ask_to_close()
    assert show_pages(session, tmp_path) == 0


def test_a_window_that_cannot_be_drawn_gives_the_fans_back(
    application: QGuiApplication, tmp_path: Path
) -> None:
    session = Faulty(tmp_path, "running", "")

    def fail() -> None:
        if not session.arrived:
            QTimer.singleShot(100, fail)
            return
        session.taken_at_fault = session.taken
        window = application.topLevelWindows()[0]
        assert isinstance(window, QQuickWindow)
        kind = QQuickWindow.SceneGraphError.ContextNotAvailable
        window.sceneGraphError.emit(kind, "No graphics")

    fail()
    with pytest.raises(WindowError, match="No graphics"):
        show_pages(session, tmp_path)
    assert session.taken_at_fault != {}
    assert session.taken == {}


def test_the_window_closes_when_people_close_it(
    application: QGuiApplication, tmp_path: Path
) -> None:
    QTimer.singleShot(500, lambda: application.topLevelWindows()[0].close())
    session = Faulty(tmp_path, "start", "")
    assert show_pages(session, tmp_path) == 0
    assert session.closed == 1


def test_the_limits_can_be_changed_with_the_keyboard_alone(opened: Open) -> None:
    window = opened("cooling-check-failed")
    window.tab_to("Change the limits")
    window.press(Qt.Key.Key_Return)
    assert window.focused() == "Change your temperature limits"
    window.tab_to("SSD limit, 70 °C")
    window.press(Qt.Key.Key_Down)
    window.refresh()
    assert window.focused() == "SSD limit, 69 °C"
    for _ in range(3):
        window.press(Qt.Key.Key_Up)
    window.refresh()
    assert window.focused() == "SSD limit, 72 °C"
    assert {"CPU limit, 85 °C", "Check the new speeds"} <= {*window.names()}
    assert not any(name.startswith("Record normal use") for name in window.names())


def test_a_maximum_can_be_looked_up_and_entered_with_the_keyboard_alone(
    opened: Open, web: list[str]
) -> None:
    window = opened("cooling-maximum")
    window.tab_to(next(n for n in window.names() if n.startswith("Medium limits")))
    window.press(Qt.Key.Key_Left)
    assert window.focused().startswith("Low limits")
    chosen = [o.key for o in window.session.cooling_page().levels if o.chosen]
    assert chosen == ["low"]
    window.tab_to("Open AMD's page")
    window.press(Qt.Key.Key_Space)
    assert web == ["https://www.amd.com/en/products/specifications/graphics.html"]
    window.tab_to("Maximum temperature of your GPU in °C")
    for key in (Qt.Key.Key_1, Qt.Key.Key_1, Qt.Key.Key_0, Qt.Key.Key_Return):
        window.press(key)
    assert "Enter a number from 70 to 95." in window.names()
    for key in (Qt.Key.Key_Backspace, Qt.Key.Key_Backspace, Qt.Key.Key_Backspace):
        window.press(key)
    assert "Enter a number from 70 to 95." not in window.names()
    for key in (Qt.Key.Key_9, Qt.Key.Key_X, Qt.Key.Key_0, Qt.Key.Key_Return):
        window.press(key)

    def entered() -> float | None:
        return window.session.cooling_page().maximums[0].entered_c

    window.until(lambda: entered() == 90)
    window.click("Change")
    window.until(lambda: entered() is None)


def test_only_the_pages_of_the_manufacturers_open(web: list[str]) -> None:
    desktop = Desktop(Path())
    desktop.show_maximums("https://example.com/")
    assert web == []


def test_the_limits_can_be_changed_after_a_test(opened: Open) -> None:
    window = opened("cooling-results")
    window.tab_to("Change the limits")
    window.press(Qt.Key.Key_Space)
    assert window.session.cooling_page().title == "Change your temperature limits"


def test_the_limits_can_be_changed_from_the_curves(opened: Open) -> None:
    window = opened("curves")
    assert any("as warm as their limits" in name for name in window.names())
    window.tab_to("Change the limits")
    window.press(Qt.Key.Key_Space)
    assert window.session.page == "cooling"
    assert window.session.cooling_page().title == "Change your temperature limits"


def test_a_stray_key_does_not_stop_a_cooling_test(opened: Open) -> None:
    window = opened("cooling")
    window.tab_to("Start the cooling test")
    for key in (Qt.Key.Key_Return, Qt.Key.Key_Return, Qt.Key.Key_Space):
        window.press(key)
    assert window.session.testing
    assert not window.session.cooling_page().stopping
    window.press(Qt.Key.Key_Escape)
    assert window.session.testing and window.session.page == "cooling"
    assert "Cooling test, running, open now" in window.names()


def test_closing_during_a_cooling_test_waits_for_the_fans(opened: Open) -> None:
    window = opened("cooling-running")
    ends: list[bool] = []
    window.bridge.ended.connect(lambda: ends.append(True))
    window.view.close()
    wait(30)
    assert window.view.isVisible() and ends == []
    window.until(lambda: ends != [])
    assert window.session.status().lamp == "own"


def test_nobody_is_told_to_stop_while_the_fans_are_lost(opened: Open) -> None:
    text = "You can stop at any time."
    lost = opened("cooling-lost")
    assert not any(name.startswith(text) for name in lost.names())
    running = opened("cooling-running")
    assert any(name.startswith(text) for name in running.names())


def test_a_request_can_be_looked_at_and_put_off_with_the_keyboard(
    opened: Open,
) -> None:
    window = opened("request")
    desk = window.session.desk
    assert desk.shown().news is None and "Close" not in window.names()
    assert desk.shown().line in " ".join(window.names())
    window.tab_to("Show request")
    window.press(Qt.Key.Key_Return)
    window.refresh()
    assert desk.shown().is_open
    assert window.focused() == "Not now", "a stray Enter must not start anything"
    window.press(Qt.Key.Key_Return)
    window.refresh()
    assert not desk.shown().is_open and desk.shown().request is not None
    assert not window.session.testing


@pytest.mark.parametrize(
    ("state", "button"),
    [
        ("request-sound", "Start the sound test"),
        ("request-cooling", "Start the cooling test"),
    ],
)
def test_only_the_button_of_the_request_starts_it(
    opened: Open, state: str, button: str
) -> None:
    window = opened(state)
    window.refresh()
    stops: set[str] = set()
    for _ in range(12):
        window.press(Qt.Key.Key_Tab)
        stops.add(window.focused())
    assert stops == {"Not now", "Decline", button}, "the page behind it is covered"
    window.press(Qt.Key.Key_Escape)
    window.refresh()
    assert not window.session.desk.shown().is_open and not window.session.testing
    window.tab_to("Show request")
    window.press(Qt.Key.Key_Return)
    window.refresh()
    window.tab_to(button)
    window.press(Qt.Key.Key_Return)
    assert window.session.testing


def test_a_request_can_be_declined_and_its_news_closed(opened: Open) -> None:
    window = opened("request-save")
    window.refresh()
    window.click("Decline")
    window.refresh()
    desk = window.session.desk
    assert desk.shown().request is None and window.session.saved_curves() is None
    if desk.shown().news is not None:
        window.click("Close")
        window.refresh()
        assert desk.shown().news is None


def test_everything_of_a_request_is_on_its_panel(opened: Open) -> None:
    window = opened("request-cooling")
    window.refresh()
    request = window.session.desk.shown().request
    assert request is not None
    names = " ".join(window.names())
    for fact in request.facts:
        assert fact.name in names and fact.text in names
    for step in request.steps:
        assert step.title in names
    for message in request.messages:
        assert message.text in names


@pytest.mark.parametrize(
    ("button", "part"),
    [
        ("Copy setup for Claude Code", "claude mcp add"),
        ("Copy setup for other assistants", '"mcpServers"'),
    ],
)
def test_assistants_are_let_in_from_settings(
    opened: Open, button: str, part: str
) -> None:
    window = opened("settings")
    session = window.session
    assert not session.assistants
    assert button not in window.names()
    window.tab_to("Let AI assistants connect (MCP)")
    window.press(Qt.Key.Key_Space)
    window.refresh()
    assert session.assistants
    window.tab_to(button)
    window.press(Qt.Key.Key_Return)
    assert part in QGuiApplication.clipboard().text()
    assert "Copied." in " ".join(window.names())
    window.tab_to("Let AI assistants connect (MCP)")
    window.press(Qt.Key.Key_Space)
    window.refresh()
    assert not session.assistants
