from collections.abc import Callable
from typing import override

import pytest
from example_pages import ExamplePages

from acousticurve.ui.bridge import Bridge
from acousticurve.ui.pages import Page, Pages


pytestmark = pytest.mark.usefixtures("application")


def changes(bridge: Bridge) -> list[str]:
    keys: list[str] = []
    bridge.changed.connect(keys.append)
    return keys


def endings(bridge: Bridge) -> list[tuple[str, str]]:
    ends: list[tuple[str, str]] = []

    def ended(title: str, text: str) -> None:
        ends.append((title, text))

    bridge.test_ended.connect(ended)
    return ends


def test_example_pages_are_what_the_window_asks_for() -> None:
    pages: Pages = ExamplePages()
    assert pages.page == "start"


def test_a_page_arrives_as_maps_and_lists() -> None:
    bridge = Bridge(ExamplePages())
    shown = bridge.shown.value("start")
    assert shown["needs"][0]["name"] == "FanControl"
    assert shown["next"]["enabled"] is True
    assert bridge.shown.value("page") == "start"


def test_only_what_changed_is_sent_again() -> None:
    pages = ExamplePages()
    bridge = Bridge(pages)
    changed = changes(bridge)
    bridge.tick()
    assert changed == []
    pages.state = "warm"
    bridge.tick()
    assert changed == ["status", "start"]


def test_the_page_is_there_before_the_window_turns_to_it() -> None:
    bridge = Bridge(ExamplePages())
    changed = changes(bridge)
    bridge.show("fans")
    assert changed[-1] == "page"
    assert "fans" in changed


PRESSES: tuple[tuple[Page, Callable[[Bridge], None], tuple[object, ...]], ...] = (
    ("start", lambda b: b.connect_fancontrol(), ("connect",)),
    ("microphone", lambda b: b.choose_device(4), ("choose_device", 4)),
    ("microphone", lambda b: b.choose_kind("headset"), ("choose_kind", "headset")),
    ("fans", lambda b: b.tick_fan("pump", True), ("tick", "pump", True)),
    ("results", lambda b: b.show_fan(1), ("show_fan", 1)),
    ("results", lambda b: b.resume_test(), ("resume_test",)),
    ("settings", lambda b: b.choose_colours("light"), ("choose_colours", "light")),
    ("settings", lambda b: b.choose_unit("celsius"), ("choose_unit", "celsius")),
)


@pytest.mark.parametrize(("page", "press", "call"), PRESSES)
def test_what_people_press_reaches_the_session(
    page: Page, press: Callable[[Bridge], None], call: tuple[object, ...]
) -> None:
    pages = ExamplePages(page)
    press(Bridge(pages))
    assert pages.calls == [call]


def test_a_fault_ends_the_window_once_and_is_kept() -> None:
    class Faulty(ExamplePages):
        @override
        def pump(self) -> None:
            raise RuntimeError("broken")

    bridge = Bridge(Faulty())
    ends: list[bool] = []
    bridge.ended.connect(lambda: ends.append(True))
    bridge.tick()
    bridge.tick()
    assert ends == [True]
    assert isinstance(bridge.error, RuntimeError)


def test_the_window_stays_until_the_fans_are_back() -> None:
    pages = ExamplePages("test", "running")
    bridge = Bridge(pages)
    ends: list[bool] = []
    bridge.ended.connect(lambda: ends.append(True))
    bridge.ask_to_close()
    bridge.tick()
    assert bridge.shown.value("closing") is True
    assert ends == []
    pages.can_close = True
    bridge.tick()
    assert ends == [True]


def test_the_share_of_a_running_test_is_known_on_every_page() -> None:
    pages = ExamplePages("live", "running")
    bridge = Bridge(pages)
    assert bridge.test_share == pytest.approx((1 + 3 + 3 * 0.34) / 13)
    pages.testing = False
    bridge.tick()
    assert bridge.test_share is None


def test_says_how_a_test_ended() -> None:
    pages = ExamplePages("test", "running")
    bridge = Bridge(pages)
    ends = endings(bridge)
    bridge.tick()
    assert ends == []
    pages.testing, pages.state, pages.page = False, "", "results"
    bridge.tick()
    assert ends == [
        (
            "One of your 4 fans hums, and one pulses",
            "Keep Rear exhaust away from 45 to 55 %, and the hum is gone.",
        )
    ]


def test_says_why_a_test_ended_by_itself() -> None:
    pages = ExamplePages("live", "running")
    bridge = Bridge(pages)
    ends = endings(bridge)
    pages.testing, pages.state = False, "failed"
    bridge.tick()
    assert ends[0][0] == "The test ended, because the CPU got too warm."
