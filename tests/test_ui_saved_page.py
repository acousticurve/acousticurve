"""The page Saved results as it is drawn, with the keyboard alone."""

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QPointF, Qt
from test_ui_window import Open, Opened, opened, quiet_qml

__all__ = ("opened", "quiet_qml")


def chosen(window: Opened) -> str:
    return window.session.saved_page().chosen


def keys(window: Opened) -> Iterator[str]:
    return (row.key for row in window.session.saved_page().rows)


def test_tab_stops_once_at_the_list_and_arrows_choose(opened: Open) -> None:
    window = opened("saved-in-use")
    window.session.choose_entry("")
    window.refresh()
    window.tab_to(window.session.saved_page().rows[0].spoken)
    first, second, *_, last = keys(window)
    window.press(Qt.Key.Key_Down)
    assert chosen(window) == second
    assert window.focused() == window.session.saved_page().rows[1].spoken
    window.press(Qt.Key.Key_End)
    assert chosen(window) == last
    window.press(Qt.Key.Key_Down)
    assert chosen(window) == last, "it does not begin again at the top"
    window.press(Qt.Key.Key_Home)
    assert chosen(window) == first
    window.press(Qt.Key.Key_Tab)
    assert window.focused() == "Show it", "and not the next row"


def test_a_result_is_named_and_opened_with_the_keyboard_alone(opened: Open) -> None:
    window = opened("saved")
    window.tab_to("Name of this result")
    window.press(Qt.Key.Key_X)
    window.press(Qt.Key.Key_Return)
    window.until(
        lambda: any(
            row.name == "Window open, summerx"
            for row in window.session.saved_page().rows
        )
    )
    assert window.focused() == "Name of this result"
    window.tab_to("Open")
    window.press(Qt.Key.Key_Return)
    window.until(lambda: window.session.page == "cooling")
    window.refresh()
    assert any("Window open, summerx" in name for name in window.names())
    window.tab_to("Open the newest")
    window.press(Qt.Key.Key_Return)
    window.until(lambda: window.session.opened_line() is None)


def test_curves_are_used_after_a_question(opened: Open) -> None:
    window = opened("saved-use")
    assert any("or they are lost" in name for name in window.names())
    window.tab_to("Switch to them now")
    window.press(Qt.Key.Key_Return)
    window.until(lambda: "In use" in window.session.saved_page().rows[2].marks)
    window.refresh()
    window.tab_to("Go back to your own config")
    window.press(Qt.Key.Key_Return)
    window.tab_to("Switch to it now")
    window.press(Qt.Key.Key_Return)
    window.until(lambda: not window.session.saved_page().go_back.label)


@pytest.mark.parametrize("scale", [1.0, 2.25])
def test_the_selected_one_of_a_hundred_is_in_sight(opened: Open, scale: float) -> None:
    window = opened("many-saved")
    window.view.resize(900, 640)
    window.bridge.shown.insert("text_scale", scale)
    window.refresh()
    window.session.choose_entry("")
    window.refresh()
    window.tab_to(window.session.saved_page().rows[0].spoken)
    for key in (Qt.Key.Key_PageDown, Qt.Key.Key_PageDown, Qt.Key.Key_Up):
        window.press(key)
    row = window.session.saved_page().rows[19]
    assert chosen(window) == row.key
    item = window.find(row.spoken)
    top = item.mapToScene(QPointF(0, 0)).y()
    assert 0 <= top < 560, "its title is above the footer"
