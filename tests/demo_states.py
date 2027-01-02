"""The demo in each of its states, and on a PC with many fans and long names."""

import time
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from threading import Event
from typing import get_args
from unittest.mock import patch

from clockwork import Clockwork

from acousticurve.audio.devices import InputDevice
from acousticurve.fancontrol.model import Fan, Finding, Temperature, Told
from acousticurve.measure import soundtest
from acousticurve.ui.demo import (
    DemoPc,
    DemoSession,
    DemoState,
    demo_services,
    example_result,
    usual_result,
)
from acousticurve.ui.demo_cooling import example_cooling
from acousticurve.ui.services import SavedCooling, SavedResult
from acousticurve.ui.session import Session

DEMO: tuple[DemoState, ...] = get_args(DemoState.__value__)
MANY = ("many-microphones", "many-fans", "many-running", "many-results")
MANY_COOLED = (
    "many-cooling",
    "many-cooling-running",
    "many-cooling-results",
    "many-curves",
)
"""In Fahrenheit too, which makes the longest texts."""
STATES: tuple[str, ...] = (*DEMO, *MANY, *MANY_COOLED, "many-saved")
LONG_NAME = "Gehäuselüfter <b>hinten</b> & oben, 机箱风扇, вентилятор корпуса"
RIGHT_TO_LEFT = ("مروحة الهيكل الأمامية", "מאוורר אחורי 2")


def session_in(state: str, folder: Path, turn: Callable[[], object] = bool) -> Session:
    """turn: what else to do between two looks at the session."""
    known = next((s for s in DEMO if s == state), None)
    if state in MANY_COOLED:
        return _with_many_cooled(state, folder, turn)
    if state == "many-saved":
        return _with_many_saved(folder, turn)
    if known is None:
        return _with_many(state, folder, turn)
    session = DemoSession(folder, known)
    session.start()
    # Two states are what follows when nobody moves the microphone for ten minutes.
    with patch.object(soundtest, "_GUIDE_MOST_S", 30.0):
        until(session, lambda: session.arrived, turn)
    return session


def until(
    session: Session,
    condition: Callable[[], bool],
    turn: Callable[[], object] = bool,
) -> None:
    deadline = time.monotonic() + 60
    while not condition():
        assert time.monotonic() < deadline, "it never happened"
        session.pump()
        turn()
        if Clockwork.in_use is None:
            time.sleep(0.01)  # for the threads of the demo


def _with_many(state: str, folder: Path, turn: Callable[[], object]) -> Session:
    usual = DemoPc()
    result = example_result()
    tested = [
        replace(
            result.profile.fans[i % 4],
            name=f"{LONG_NAME} {i}",
            followed=i != 8,
        )
        for i in range(12)
    ]
    pc = DemoPc(
        fans=[
            replace(
                usual.fans[0], fan=Fan(f"demo/{i}", f"{LONG_NAME} {i}", True, i > 9)
            )
            for i in range(11)
        ]
        + [
            replace(
                usual.fans[0], fan=Fan("/gpu-nvidia/0/control/1", "GPU", True, False)
            )
        ],
        temperatures=[
            *usual.temperatures,
            (
                Temperature("demo/water", "Wassertemperatur im Ausgleichsbehälter", 60),
                31,
            ),
            (Temperature("demo/board", "VRM MOS", 90), 48),
        ],
        microphones=[
            InputDevice(1, "Микрофон (Устройство High Definition Audio)", 1, 48000),
            InputDevice(2, "麦克风阵列 (英特尔® 智音技术)", 2, 48000),
            *usual.microphones,
        ],
        latest=SavedResult(
            replace(result, profile=replace(result.profile, fans=tested)),
            folder / "Results 28 December.json",
        ),
    )
    services = demo_services(folder, pc=pc)
    link = services.connect(Told())
    unseen = Finding("card-fans", "test", "The card's fans are not shown.", ("GPU",))
    vars(link)["findings"] = lambda: [unseen]
    session = Session(replace(services, connect=lambda told: link), pc.clock)
    session.start()
    until(session, lambda: session.status().detail != "", turn)
    until(session, lambda: session.microphone_page().state == "off", turn)
    if state != "many-fans":
        session.answer_water("no")
    if state == "many-fans":
        session.show("fans")
    elif state == "many-results":
        until(session, lambda: session.results_page().rows != (), turn)
        session.show("results")
    else:
        session.show("microphone")
        session.start_microphone()
        until(session, lambda: session.microphone_page().next.enabled, turn)
    if state == "many-running":
        pc.pace = 0
        session.start_test()
        until(session, lambda: session.test_page().title.startswith("Measuring"), turn)
        pc.pace = 1
    return session


def _with_many_saved(folder: Path, turn: Callable[[], object]) -> Session:
    """A hundred, with the longest names that people can give."""
    session = DemoSession(folder, "saved-in-use")
    session.start()
    until(session, lambda: session.arrived, turn)
    library = session.demo_library
    newest = library.entries()[0]
    test = library.coolings[
        next(e.key for e in library.entries() if e.kind == "cooling")
    ]
    for day in range(92):
        saved = replace(
            test,
            result=replace(test.result),
            path=folder / f"Cooling {day}.json",
        )
        name = f"{LONG_NAME} {day}"[:60] if day % 3 else ""
        made = newest.made - timedelta(days=1 + day)
        library.add_cooling(saved, made, name=name)
    session.show("settings")
    session.show("saved")
    until(session, lambda: len(session.saved_page().rows) == 100, turn)
    until(session, lambda: all(r.limits for r in session.saved_page().rows[3:9]), turn)
    session.choose_entry(session.saved_page().rows[4].key)
    return session


def _with_many_cooled(state: str, folder: Path, turn: Callable[[], object]) -> Session:
    usual = DemoPc()
    result = usual_result()
    names = [*RIGHT_TO_LEFT, *(f"{LONG_NAME} {i}" for i in range(2, 6))]
    fans = {f"demo/{i}": name for i, name in enumerate(names)}
    tested = [
        replace(result.profile.fans[i % 4], identifier=fan, name=name)
        for i, (fan, name) in enumerate(fans.items())
    ]
    pc = DemoPc(
        pace=0.05,
        fans=[
            replace(usual.fans[0], fan=Fan(fan, name, True, False))
            for fan, name in fans.items()
        ],
        temperatures=[
            (replace(t, limit_c=t.limit_c + 5), degrees)
            for t, degrees in usual.temperatures
        ],
        latest=SavedResult(
            replace(result, profile=replace(result.profile, fans=tested)),
            folder / "Results 28 December.json",
        ),
    )
    heats = {
        "demo/cpu-temp": (27.0, {"demo/0": 12.0, "demo/2": 5.0}),
        "demo/gpu-temp": (30.0, {"demo/1": 8.0, "demo/2": 2.5}),
        "demo/memory/1": (8.0, {"demo/0": 3.0, "demo/1": 4.0, "demo/3": 3.0}),
    }
    pc.cooling.heat.heats = heats
    if state in ("many-cooling-results", "many-curves"):
        sensors = {t.identifier: (t.name, usual) for t, usual in pc.temperatures}
        pc.cooling.latest = SavedCooling(
            example_cooling(fans, sensors, heats),
            folder / "Cooling 29 December.json",
            date.today(),
        )
    session = Session(demo_services(folder, pc=pc), pc.clock)
    session.choose_unit("fahrenheit")
    session.start()
    until(session, lambda: session.status().detail != "", turn)
    until(session, lambda: session.results_page().rows != (), turn)
    session.answer_water("no")
    for fan in fans:
        session.tick(fan, True)
    session.show("cooling")
    if state == "many-cooling-running":
        there = Event()
        # It looks for the GPU first, and takes no press until then.
        until(session, lambda: session.cooling_page().next.enabled, turn)

        def arrived() -> None:
            pc.pace = 0.05
            there.set()

        pc.pace = 0
        pc.cooling.until = lambda now: now.fan == "demo/2"
        pc.cooling.then = arrived
        session.show_next()
        until(session, there.is_set, turn)
        until(session, lambda: session.cooling_page().time_left != "", turn)
    elif state != "many-cooling":
        until(session, lambda: session.cooling_page().state == "after", turn)
    if state == "many-curves":
        session.show("curves")
        until(session, lambda: session.curves_page().fans != (), turn)
    return session
