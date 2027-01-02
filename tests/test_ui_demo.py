import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import get_args

import pytest
from clockwork import Clockwork
from demo_looks import LOOKS
from demo_states import until

from acousticurve.fancontrol.model import FanLink, Told
from acousticurve.measure.model import (
    Progress,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
)
from acousticurve.ui.demo import DemoPc, DemoSession, DemoState, demo_services, main
from acousticurve.ui.live import LiveSnapshot, LiveView
from acousticurve.ui.services import LiveMicrophone
from acousticurve.ui.session import Session

pytestmark = pytest.mark.usefixtures("clockwork")


def test_the_demo_runs_from_set_up_to_results(tmp_path: Path) -> None:
    pc = DemoPc(pace=0)
    services = demo_services(tmp_path, pc=pc)

    def quick_test(
        link: FanLink,
        microphone: LiveMicrophone,
        plan: SoundTestPlan,
        on_progress: Callable[[Progress], None],
        cancelled: threading.Event,
    ) -> SoundTestResult:
        short = replace(
            plan,
            percents=tuple(float(p) for p in range(30, 81, 5)),
            room_s=4,
            record_s=4,
        )
        return services.run_sound_test(link, microphone, short, on_progress, cancelled)

    session = Session(replace(services, run_sound_test=quick_test), pc.clock)
    try:
        session.start()
        until(session, lambda: session.fans_page().fans != ())
        session.answer_water("no")
        until(session, lambda: session.microphone_page().state == "off")
        session.start_microphone()
        until(session, lambda: session.microphone_page().next.enabled)
        for fan in ("demo/top", "demo/pump", "demo/chassis"):
            session.tick(fan, False)
        until(session, lambda: session.test_page().next.enabled)
        session.start_test()
        until(session, lambda: not session.testing)
        assert session.page == "results"
        page = session.results_page()
        assert page.next is None and page.sound is not None
        hums, pulses, neither = (r.title for r in page.rows)
        assert hums == "Rear exhaust hums at 45 to 55%"
        # With some noise of the room, it is found at 40% too.
        assert pulses.startswith("Front intake pulses at ") and "50" in pulses
        assert neither == "CPU cooler does not hum"
        until(session, lambda: session.results_page().saved_file is not None)
        assert list(tmp_path.glob("Results*.json"))
    finally:
        session.close()


def test_the_demo_runs_from_the_cooling_test_to_new_curves(tmp_path: Path) -> None:
    session = DemoSession(tmp_path, "cooling")
    try:
        session.start()
        until(session, lambda: session.arrived)
        session.show_next()
        assert session.testing
        until(session, lambda: not session.testing)
        assert session.cooling_page().next.label == "Create curves"
        assert list(tmp_path.glob("Cooling*.json"))
        session.show_next()
        for state in ("ready", "saved", "in-use"):
            until(session, lambda state=state: session.curves_page().state == state)
            session.show_next()
    finally:
        session.close()


def test_a_tap_that_a_busy_pc_misses_is_made_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clockwork: Clockwork
) -> None:
    """The live view shows the last 0.3 s. Where its thread got no time for so long, the
    demo waited for ever."""
    heard: list[float] = []
    look = LiveView.snapshot

    def late(view: LiveView) -> LiveSnapshot | None:
        heard.append(clockwork.now_s)
        return look(view) if heard[-1] - heard[0] > 4.8 else None

    monkeypatch.setattr(LiveView, "snapshot", late)
    session = DemoSession(tmp_path, "microphone")
    try:
        session.start()
        until(session, lambda: session.arrived)
        assert session.microphone_page().message.mark == "good"
    finally:
        session.close()


@pytest.mark.parametrize("way", ["stop", "close"])
def test_leaving_the_guide_gives_the_fans_back_at_once(
    tmp_path: Path, clockwork: Clockwork, way: str
) -> None:
    pc = DemoPc(pace=0, far_db=31.0)
    session = Session(demo_services(tmp_path, pc=pc), pc.clock)
    try:
        session.start()
        until(session, lambda: session.microphone_page().state == "off")
        until(session, lambda: session.fans_page().fans != ())
        session.answer_water("no")
        session.start_microphone()
        until(session, lambda: session.test_page().next.enabled)
        session.start_test()
        until(session, lambda: session.test_page().place is not None)
        pc.pace = 1
        assert pc.taken and set(pc.taken.values()) == {100}
        asked = clockwork.now_s
        if way == "stop":
            session.stop_test()
            until(session, lambda: not session.testing)
            assert session.page == "results" and session.fans_left is None
        else:
            session.ask_to_close()
            until(session, lambda: session.can_close)
        assert pc.taken == {}
        assert clockwork.now_s - asked < 2
    finally:
        session.close()


def test_stopping_the_demo_gives_the_fans_back(
    tmp_path: Path, clockwork: Clockwork
) -> None:
    clockwork.finish()  # there is no window here that could turn it
    services = demo_services(tmp_path, pace=0)
    link = services.connect(Told())
    before = link.read().percent
    microphone = services.open_microphone(services.list_microphones()[0], _ignore)
    cancelled = threading.Event()

    def stop_soon(progress: Progress) -> None:
        if progress.stage == "room":
            cancelled.set()

    with pytest.raises(SoundTestError, match="You stopped the test"):
        services.run_sound_test(
            link,
            microphone,
            SoundTestPlan(("demo/rear",)),
            stop_soon,
            cancelled,
        )
    microphone.stop()
    assert link.read().percent == before


def _ignore(samples: object, clipped: bool) -> None:
    pass


def test_lost_fans_of_the_demo_do_not_hold_up_its_end(tmp_path: Path) -> None:
    session = DemoSession(tmp_path, "cooling-lost")
    session.start()
    until(session, lambda: session.arrived)
    before = time.monotonic()
    session.close()
    assert time.monotonic() - before < 30


def test_every_state_is_looked_at() -> None:
    states: tuple[DemoState, ...] = get_args(DemoState.__value__)
    assert set(LOOKS) == set(states)


def test_an_unknown_state_lists_the_known_ones(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["warm"]) == 2
    assert "too-warm" in capsys.readouterr().err
