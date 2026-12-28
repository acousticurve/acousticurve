"""The demo in each of its states, and on a PC with many fans and long names."""

import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import get_args

from acousticurve.audio.devices import InputDevice
from acousticurve.fancontrol.model import Fan, Finding, Temperature
from acousticurve.ui.demo import (
    DemoPc,
    DemoSession,
    DemoState,
    demo_services,
    example_result,
)
from acousticurve.ui.services import SavedResult
from acousticurve.ui.session import Session

DEMO: tuple[DemoState, ...] = get_args(DemoState.__value__)
MANY = ("many-microphones", "many-fans", "many-running", "many-results")
STATES: tuple[str, ...] = (*DEMO, *MANY)
LONG_NAME = "Gehäuselüfter <b>hinten</b> & oben, 机箱风扇, вентилятор корпуса"


def session_in(state: str, folder: Path, turn: Callable[[], object] = bool) -> Session:
    """turn: what else to do between two looks at the session."""
    known = next((s for s in DEMO if s == state), None)
    if known is None:
        return _with_many(state, folder, turn)
    session = DemoSession(folder, known)
    session.start()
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
    link = services.connect()
    unseen = Finding("card-fans", "test", "The card's fans are not shown.", ("GPU",))
    vars(link)["findings"] = lambda: [unseen]
    session = Session(replace(services, connect=lambda: link), pc.clock)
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
        until(session, lambda: session.test_page().title.startswith("Listening"), turn)
        pc.pace = 1
    return session
