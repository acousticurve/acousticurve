import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fake_fancontrol import EXHAUST, Clock, FakeFanControl, FakeStartup

from acousticurve.fancontrol import restore, watchdog
from acousticurve.fancontrol.model import FanControlError
from acousticurve.fancontrol.restore import Session, save_session, state_path

TESTS = Path(__file__).parent


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(watchdog, "monotonic", clock)
    monkeypatch.setattr(watchdog, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    return clock


@pytest.fixture
def fake(tmp_path: Path) -> FakeFanControl:
    """In the middle of a test."""
    fake = FakeFanControl.with_config(tmp_path / "theirs")
    test_config = tmp_path / "work" / "test-1" / "acousticurve-test-1.json"
    test_config.parent.mkdir(parents=True)
    test_config.write_bytes(fake.config.read_bytes())
    save_session(state_path(tmp_path / "work"), Session(fake.config, test_config))
    fake.load_config(test_config)
    return fake


@pytest.fixture
def startup() -> FakeStartup:
    """Holds what the test has put there."""
    startup = FakeStartup()
    startup.add("restore")
    return startup


def test_restores_once_when_the_app_is_gone(
    tmp_path: Path, fake: FakeFanControl, clock: Clock, startup: FakeStartup
) -> None:
    state = state_path(tmp_path / "work")
    assert watchdog.watch(state, lambda: clock.now >= 5, fake, startup) == 0
    assert fake.loads[1:] == [fake.config]
    assert clock.now < 10
    assert startup.command is None
    assert watchdog.watch(state, lambda: True, fake, startup) == 0
    assert len(fake.loads) == 2


def test_restores_when_the_app_hangs(
    tmp_path: Path, fake: FakeFanControl, clock: Clock, startup: FakeStartup
) -> None:
    state = state_path(tmp_path / "work")

    def work_for_two_minutes() -> None:
        if clock.now < 120 and state.exists():
            restore.beat(state)

    clock.on_sleep = work_for_two_minutes
    assert watchdog.watch(state, lambda: False, fake, startup) == 0
    assert fake.current_config() == fake.config
    assert 175 <= clock.now <= 185


def test_leaves_quietly_after_a_normal_end(
    tmp_path: Path, fake: FakeFanControl, clock: Clock, startup: FakeStartup
) -> None:
    state = state_path(tmp_path / "work")
    session = restore.load_session(state)
    assert session is not None
    restore.give_back(fake, state, session, startup)
    assert watchdog.watch(state, lambda: True, fake, startup) == 0
    assert fake.loads[1:] == [fake.config]


def test_waits_for_fancontrol_to_come_back(
    tmp_path: Path, fake: FakeFanControl, clock: Clock, startup: FakeStartup
) -> None:
    fake.answers = False

    def come_back() -> None:
        fake.answers = clock.now > 100

    clock.on_sleep = come_back
    assert (
        watchdog.watch(state_path(tmp_path / "work"), lambda: True, fake, startup) == 0
    )
    assert fake.current_config() == fake.config


def test_gives_up_in_the_end_and_leaves_it_to_the_next_start(
    tmp_path: Path, fake: FakeFanControl, clock: Clock, startup: FakeStartup
) -> None:
    fake.answers = False
    state = state_path(tmp_path / "work")
    assert watchdog.watch(state, lambda: True, fake, startup) == 1
    assert state.exists() and startup.command is not None


def test_main_needs_fancontrol(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def none_there() -> FakeFanControl:
        raise FanControlError("FanControl is not running.")

    monkeypatch.setattr(watchdog, "connect_rpc", none_there)
    assert watchdog.main([str(tmp_path / "state.json")]) == 1


def test_command(monkeypatch: pytest.MonkeyPatch) -> None:
    state = Path("state.json")
    python = [sys.executable, "-m", "acousticurve", "--watchdog", "state.json"]
    assert watchdog.command(state) == python
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert watchdog.command(state) == [sys.executable, "--watchdog", "state.json"]


def test_a_watchdog_that_cannot_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(state_file: Path) -> list[str]:
        return [sys.executable, "-c", "raise SystemExit(1)"]

    monkeypatch.setattr(watchdog, "command", broken)
    with pytest.raises(FanControlError, match="safety helper"):
        watchdog.start(tmp_path / "state.json")


# The real processes, with only FanControl itself pretended.
_WATCHDOG = """
import sys
from pathlib import Path
from fake_fancontrol import FakeFanControl, FakeStartup
from acousticurve.fancontrol import watchdog
watchdog.RunKey = FakeStartup
watchdog.connect_rpc = lambda: FakeFanControl(Path(sys.argv[2]))
raise SystemExit(watchdog.main([sys.argv[1]]))
"""
_APP = """
import sys, time
from pathlib import Path
from fake_fancontrol import EXHAUST, FakeFanControl, FakeStartup
from acousticurve.fancontrol import watchdog
from acousticurve.fancontrol.link import FanControlLink
theirs, work, code, then = sys.argv[1:]
watchdog.command = lambda state: [sys.executable, "-c", code, str(state), theirs]
link = FanControlLink(FakeFanControl(Path(theirs)), Path(work), FakeStartup())
link.begin([EXHAUST], 25)
if then == "end":
    link.end()
print("ready", flush=True)
time.sleep(60)
"""


def run_app(tmp_path: Path, then: str) -> subprocess.Popen[str]:
    arguments = [str(tmp_path / "theirs"), str(tmp_path / "work"), _WATCHDOG, then]
    return subprocess.Popen(
        [sys.executable, "-c", _APP, *arguments],
        stdout=subprocess.PIPE,
        text=True,
        env=os.environ | {"PYTHONPATH": str(TESTS)},
    )


@pytest.mark.parametrize("then", ["crash", "end"])
def test_a_killed_app(tmp_path: Path, then: str) -> None:
    fake = FakeFanControl.with_config(tmp_path / "theirs")
    with run_app(tmp_path, then) as app:
        assert app.stdout is not None
        assert app.stdout.readline() == "ready\n"
        in_test = fake.current_config() != fake.config
        assert in_test == (then == "crash")
        app.kill()
    deadline = time.monotonic() + 20
    while list((tmp_path / "work").iterdir()) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert list((tmp_path / "work").iterdir()) == []
    assert fake.loads[1:] == [fake.config]
    log = (tmp_path / "acousticurve-helper.log").read_text(encoding="utf-8")
    assert "The safety helper is ready" in log
    assert ("AcoustiCurve is gone" in log) == (then == "crash")
    assert ("mine.json is loaded again" in log) == (then == "crash")
    assert EXHAUST in fake.config.read_text(encoding="utf-8-sig")
