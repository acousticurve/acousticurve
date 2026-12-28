import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from acousticurve.fancontrol.model import FanLink
from acousticurve.measure.model import (
    Progress,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
)
from acousticurve.ui.demo import demo_services
from acousticurve.ui.services import LiveMicrophone
from acousticurve.ui.session import Session


def until(session: Session, condition: Callable[[], bool], seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "it never happened"
        session.pump()
        time.sleep(0.01)


def test_the_demo_runs_from_set_up_to_results(tmp_path: Path) -> None:
    services = demo_services(tmp_path, pace=0)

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

    session = Session(replace(services, run_sound_test=quick_test))
    try:
        session.start()
        until(session, lambda: session.fancontrol == "connected", 5)
        assert [c.fan.name for c in session.fans if not c.fan.maybe_pump] == [
            "Front intake",
            "CPU cooler",
            "Exhaust",
        ]
        assert any(c.hint for c in session.fans)
        assert len(session.unused) == 1
        until(session, lambda: session.device is not None, 5)
        session.start_microphone()
        until(session, lambda: session.live is not None, 10)
        assert session.live is not None
        # The exhaust's hum, at the speed the user's own curve gives it.
        assert any(abs(t.freq_hz - 112.5) < 3 for t in session.live.snapshot.tones)

        session.start_test()
        until(session, lambda: not session.testing, 120)
        assert session.test_message is None
        assert [v.sentence for v in session.views] == [
            "No humming speeds found",
            "No humming speeds found",
            "Exhaust hums at 45-55 %",
        ]
        assert [bool(v.worth_trying) for v in session.views] == [True, False, False]
        session.save_result()
        until(session, lambda: session.saved_message is not None, 5)
        assert list(tmp_path.glob("*.json"))
    finally:
        session.close()


def test_stopping_the_demo_gives_the_fans_back(tmp_path: Path) -> None:
    services = demo_services(tmp_path, pace=0)
    link = services.connect()
    before = link.read().percent
    microphone = services.open_microphone(services.list_microphones()[0], _ignore)
    cancelled = threading.Event()

    def stop_soon(progress: Progress) -> None:
        if progress.done == 3:
            cancelled.set()

    with pytest.raises(SoundTestError, match="back to normal"):
        services.run_sound_test(
            link,
            microphone,
            SoundTestPlan(("demo/exhaust",)),
            stop_soon,
            cancelled,
        )
    microphone.stop()
    assert link.read().percent == before


def _ignore(samples: object, clipped: bool) -> None:
    pass
