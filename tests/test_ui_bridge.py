from collections.abc import Callable, Iterator
from pathlib import Path
from typing import override

import numpy as np
import pytest
from assistants import ask, let_in
from demo_states import session_in, until
from PySide6.QtCore import QTimer
from PySide6.QtGui import QPolygonF

from acousticurve.ui.bridge import Bridge, plain_value
from acousticurve.ui.demo import DemoSession
from acousticurve.ui.pages import NO_CURVE, Curve
from acousticurve.ui.session import Session

pytestmark = pytest.mark.usefixtures("application", "clockwork")

type Reach = Callable[[str], tuple[Session, Bridge]]


@pytest.fixture
def reach(tmp_path: Path) -> Iterator[Reach]:
    sessions: list[Session] = []

    def go(state: str) -> tuple[Session, Bridge]:
        sessions.append(session_in(state, tmp_path))
        return sessions[-1], Bridge(sessions[-1])

    yield go
    for session in sessions:
        session.close()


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


def test_a_page_arrives_as_maps_and_lists(reach: Reach) -> None:
    _, bridge = reach("start")
    shown = bridge.shown.value("start")
    assert shown["needs"][0]["name"] == "FanControl"
    assert shown["next"]["enabled"] is True
    assert bridge.shown.value("page") == "start"


def test_only_what_changed_is_sent_again(reach: Reach) -> None:
    session, bridge = reach("fans")
    changed = changes(bridge)
    bridge.tick()
    assert changed == []
    session.tick("demo/top", True)
    bridge.tick()
    assert changed == ["fans"]


def test_new_temperatures_leave_the_rest_of_the_page_alone(reach: Reach) -> None:
    session, bridge = reach("running")
    bridge.tick()
    changed = changes(bridge)
    alone: list[bool] = []

    def tick() -> None:
        changed.clear()
        bridge.tick()
        if "temperatures" in changed:
            alone.append("test" not in changed)

    until(session, lambda: len(alone) == 3, tick)
    assert True in alone, "the test can take its next step at the same moment"
    lines = bridge.shown.value("temperatures")["lines"]
    assert [line["name"] for line in lines] == ["CPU", "GPU", "RAM"]


def test_the_page_is_there_before_the_window_turns_to_it(reach: Reach) -> None:
    _, bridge = reach("start")
    changed = changes(bridge)
    bridge.show("fans")
    assert changed[-1] == "page"
    assert "fans" in changed


def _kind(session: Session) -> object:
    return session.microphone_page().kind


PRESSES: tuple[
    tuple[str, Callable[[Bridge], None], Callable[[Session], object], object], ...
] = (
    ("old-fancontrol", Bridge.connect_fancontrol, lambda s: s.status().lamp, "looking"),
    ("microphone-off", lambda b: b.choose_device(1), _kind, "headset"),
    ("microphone-off", lambda b: b.choose_kind("desk"), _kind, "desk"),
    (
        "fans",
        lambda b: b.tick_fan("demo/pump", True),
        lambda s: s.fans_page().maybe_pumps[0].ticked,
        True,
    ),
    ("fans", lambda b: b.answer_water("no"), lambda s: s.fans_page().water, "no"),
    (
        "cooling-gpu-ask",
        lambda b: b.answer_gpu("no"),
        lambda s: (s.cooling_page().gpu, s.cooling_page().next.enabled),
        ("no", True),
    ),
    ("results", lambda b: b.show_fan(1), lambda s: s.page, "fan"),
    ("unfinished", Bridge.resume_test, lambda s: s.page, "microphone"),
    (
        "recording-off",
        lambda b: b.record_sensors(True),
        lambda s: s.recording_page().on,
        True,
    ),
    (
        "recording",
        lambda b: b.choose_period("averages"),
        lambda s: s.recording_page().period,
        "averages",
    ),
    (
        "recording-exported",
        lambda b: b.choose_point(True),
        lambda s: s.recording_page().point,
        True,
    ),
    (
        "recording",
        lambda b: b.ask_to_delete(True),
        lambda s: s.recording_page().asks_delete,
        True,
    ),
    ("settings", lambda b: b.choose_colours("light"), lambda s: s.colours, "light"),
    (
        "settings",
        lambda b: b.choose_unit("celsius"),
        lambda s: s.temperature_unit,
        "celsius",
    ),
)


@pytest.mark.parametrize(("state", "press", "look", "expected"), PRESSES)
def test_what_people_press_reaches_the_session(
    reach: Reach,
    state: str,
    press: Callable[[Bridge], None],
    look: Callable[[Session], object],
    expected: object,
) -> None:
    session, bridge = reach(state)
    assert look(session) != expected
    press(bridge)
    assert look(session) == expected


def test_a_fault_ends_the_window_once_and_is_kept(tmp_path: Path) -> None:
    class Faulty(DemoSession):
        @override
        def pump(self) -> None:
            raise RuntimeError("broken")

    bridge = Bridge(Faulty(tmp_path))
    ends: list[bool] = []
    bridge.ended.connect(lambda: ends.append(True))
    bridge.tick()
    bridge.tick()
    assert ends == [True]
    assert isinstance(bridge.error, RuntimeError)


def test_a_fault_at_the_start_leaves_no_timer_running(tmp_path: Path) -> None:
    """Python may delete the bridge from another thread, where a running timer of Qt
    outlives it and ends the program."""

    class Faulty(DemoSession):
        @override
        def start(self) -> None:
            raise RuntimeError("broken")

    bridge = Bridge(Faulty(tmp_path))
    bridge.run()
    assert isinstance(bridge.error, RuntimeError)
    assert [t.isActive() for t in bridge.findChildren(QTimer)] == [False]


def test_the_window_stays_until_the_fans_are_back(reach: Reach) -> None:
    session, bridge = reach("running")
    ends: list[bool] = []
    bridge.ended.connect(lambda: ends.append(session.testing))
    bridge.ask_to_close()
    assert bridge.shown.value("closing") is True
    assert ends == []
    until(session, lambda: ends != [], bridge.tick)
    assert ends == [False]


def test_the_share_of_a_running_test_is_known_on_every_page(reach: Reach) -> None:
    session, bridge = reach("running")
    bridge.show("live")
    # One fan of four and half of the second.
    assert bridge.test_share == pytest.approx(0.35, abs=0.1)
    bridge.stop_test()
    until(session, lambda: not session.testing, bridge.tick)
    bridge.tick()
    assert bridge.test_share is None


def test_calls_people_once_when_the_microphone_needs_a_better_place(
    tmp_path: Path,
) -> None:
    session = DemoSession(tmp_path, "place")
    bridge = Bridge(session)
    calls: list[tuple[str, str]] = []

    def call(title: str, text: str) -> None:
        calls.append((title, text))

    bridge.needs_people.connect(call)
    session.start()
    until(session, lambda: session.arrived, bridge.tick)
    for _ in range(3):
        bridge.tick()
    session.close()
    ((title, text),) = calls
    assert title == "The fans are too quiet at this position"
    assert text.startswith("The check is finished, but this position is not good")
    assert "At the last check, the fans were" in text
    assert text.endswith(
        "on purpose until you press a button, for 10 more minutes at most."
    )


def test_says_how_a_stopped_test_ended(reach: Reach) -> None:
    session, bridge = reach("running")
    ends = endings(bridge)
    bridge.tick()
    assert ends == []
    bridge.stop_test()
    until(session, lambda: ends != [], bridge.tick)
    assert ends == [("You stopped the test", "Your fan settings are restored.")]


def test_says_why_a_test_ended_by_itself(tmp_path: Path) -> None:
    """The demo gets there by making the CPU warm during the test."""
    session = DemoSession(tmp_path, "ended")
    bridge = Bridge(session)
    ends = endings(bridge)
    session.start()
    until(session, lambda: ends != [], bridge.tick)
    session.close()
    ((title, text),) = ends
    assert title == "The test stopped: the CPU got too hot"
    assert text.startswith("Your fan settings are restored. Close demanding")


def test_says_that_the_microphone_ended_a_test(tmp_path: Path) -> None:
    session = DemoSession(tmp_path, "ended-microphone")
    bridge = Bridge(session)
    ends = endings(bridge)
    session.start()
    until(session, lambda: ends != [], bridge.tick)
    session.close()
    ((title, text),) = ends
    assert title == "The test stopped: the microphone picked up almost no difference"
    assert text.startswith("Your fan settings are restored. ")


def test_calls_people_before_the_load_of_a_cooling_test_starts(tmp_path: Path) -> None:
    session = DemoSession(tmp_path, "cooling-soon")
    bridge = Bridge(session)
    calls: list[tuple[str, str]] = []

    def call(title: str, text: str) -> None:
        calls.append((title, text))

    bridge.needs_people.connect(call)
    session.start()
    until(session, lambda: session.arrived, bridge.tick)
    for _ in range(3):
        bridge.tick()
    session.close()
    ((title, text),) = calls
    assert title == "The load starts in a minute" and text.startswith("Save your work")


def test_says_how_a_cooling_test_ended(reach: Reach) -> None:
    session, bridge = reach("cooling-running")
    ends = endings(bridge)
    bridge.tick()
    assert 0.2 < bridge.shown.value("share") < 1
    session.stop_test()
    until(session, lambda: not session.testing, bridge.tick)
    bridge.tick()
    ((title, _),) = ends
    assert title == "You stopped the test" and session.page == "cooling"


def test_tells_of_a_request_at_most_once_a_minute(tmp_path: Path) -> None:
    session = session_in("before", tmp_path)
    clock = let_in(session)
    bridge = Bridge(session, clock)
    calls: list[tuple[str, str]] = []

    def call(title: str, text: str) -> None:
        calls.append((title, text))

    bridge.needs_people.connect(call)
    told: list[int] = []
    for _ in range(4):
        ask(session, "request-sound-test", fans=["demo/rear"])
        bridge.tick()
        bridge.tick()
        assert session.desk.shown().line
        ask(session, "withdraw-request")
        bridge.tick()
        clock.now += 25
        told.append(len(calls))
    session.close()
    assert told == [1, 1, 1, 2]
    assert calls[0][1].startswith('The assistant "Some client" asks')


def test_a_curve_arrives_as_one_line_and_what_is_below_it() -> None:
    curve = Curve(np.array([0.1, 0.5, 0.9]), np.array([0.7, 0.2, 0.6]))
    drawn = plain_value(curve)
    assert isinstance(drawn, dict)
    line, area = drawn["line"], drawn["area"]
    assert isinstance(line, QPolygonF) and isinstance(area, QPolygonF)
    points = [(p.x(), p.y()) for p in line.toList()]
    assert points == [(0.1, 0.7), (0.5, 0.2), (0.9, 0.6)]
    below = [(p.x(), p.y()) for p in area.toList()]
    assert below == [(0, 1), *points, (1, 1)]
    assert plain_value(NO_CURVE) == {"line": QPolygonF(), "area": QPolygonF()}


def test_the_same_curve_is_not_drawn_again() -> None:
    one, same = (Curve(np.array([0.1, 0.5]), np.array([0.7, 0.2])) for _ in range(2))
    assert one == same
    assert one != Curve(one.across, np.array([0.7, 0.3]))
