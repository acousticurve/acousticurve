import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fake_fancontrol import EXHAUST, Clock, FakeFanControl, FakeStartup

from acousticurve.fancontrol import restore, turn, watchdog
from acousticurve.fancontrol.model import FanControlError, FansStandStillError
from acousticurve.fancontrol.restore import (
    Session,
    give_back,
    save_session,
    state_path,
)
from acousticurve.fancontrol.turn import lock_path, our_turn

HOLDER = """
import sys, time
from pathlib import Path
from acousticurve.fancontrol.turn import our_turn
with our_turn(Path(sys.argv[1]), lambda: None, lambda: None):
    print("has it", flush=True)
    time.sleep(60)
"""


def nothing() -> None: ...


@contextmanager
def another_process_at_it(state: Path) -> Generator[subprocess.Popen[str]]:
    with subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(lock_path(state))],
        stdout=subprocess.PIPE,
        text=True,
    ) as other:
        try:
            assert other.stdout is not None
            assert other.stdout.readline() == "has it\n"
            yield other
        finally:
            other.kill()


class RunningTest:
    """A PC in the middle of a test."""

    def __init__(self, folder: Path) -> None:
        self.fake = FakeFanControl.with_config(folder / "theirs")
        self.state = state_path(folder / "work")
        self.startup = FakeStartup()
        self.session = self.begin("1")

    def begin(self, number: str) -> Session:
        test = self.state.parent / f"test-{number}" / f"acousticurve-test-{number}.json"
        test.parent.mkdir(parents=True)
        test.write_bytes(self.fake.config.read_bytes())
        (test.parent / "fan-0.sensor").write_bytes(b"000")
        fan = restore.TestedFan("Exhaust", EXHAUST, "/lpc/chip/0/fan/0", turned=True)
        session = Session(self.fake.config, test, (fan,))
        save_session(self.state, session)
        self.startup.add(number)
        self.fake.load_config(test)
        return session

    def give_back(self, on_trouble: Callable[[], None] | None = None) -> None:
        give_back(
            self.fake, self.state, self.session, self.startup, on_trouble=on_trouble
        )


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(restore, "sleep", clock.sleep)
    monkeypatch.setattr(restore, "monotonic", clock)
    monkeypatch.setattr(watchdog, "sleep", clock.sleep)
    monkeypatch.setattr(watchdog, "monotonic", clock)
    return clock


@pytest.fixture
def pc(tmp_path: Path, clock: Clock) -> RunningTest:
    return RunningTest(tmp_path)


def test_one_process_waits_for_the_other_until_that_ends(pc: RunningTest) -> None:
    told = threading.Event()
    with another_process_at_it(pc.state) as other:
        ours = threading.Thread(target=pc.give_back, args=(told.set,))
        ours.start()
        assert told.wait(10), "people hear that their fans are not back yet"
        time.sleep(0.6)
        assert len(pc.fake.loads) == 1 and pc.state.exists()
        other.kill()  # as Task Manager does, with no chance to clean up
        ours.join(10)
    assert pc.fake.loads[1:] == [pc.fake.config]
    assert not pc.state.exists()


def test_two_threads_of_the_app_take_turns_too(pc: RunningTest) -> None:
    ours = threading.Thread(target=pc.give_back)
    with our_turn(lock_path(pc.state), nothing, nothing):
        ours.start()
        time.sleep(0.6)
        assert len(pc.fake.loads) == 1
    ours.join(10)
    assert pc.fake.current_config() == pc.fake.config


def test_one_that_hangs_is_not_waited_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock()
    monkeypatch.setattr(turn, "sleep", clock.sleep)
    monkeypatch.setattr(turn, "monotonic", clock)
    path = tmp_path / "turn.lock"
    signs = iter(range(1000))
    with our_turn(path, nothing, nothing):

        def works_for_two_minutes() -> int:
            return next(signs) if clock.now < 120 else -1

        with our_turn(path, works_for_two_minutes, nothing):
            assert 179 <= clock.now <= 182


def test_a_pc_that_slept_is_no_sign_that_the_other_hangs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock()

    def sleep(seconds: float) -> None:
        clock.now += 3600 if clock.now < 3600 else seconds

    monkeypatch.setattr(turn, "sleep", sleep)
    monkeypatch.setattr(turn, "monotonic", clock)
    path = tmp_path / "turn.lock"
    with our_turn(path, nothing, nothing), our_turn(path, nothing, nothing):
        assert clock.now > 3600 + 55


def test_a_folder_that_takes_no_file_does_not_keep_the_fans(pc: RunningTest) -> None:
    lock_path(pc.state).mkdir()
    pc.give_back()
    assert pc.fake.current_config() == pc.fake.config


def test_whoever_gives_back_shows_that_it_is_at_work(
    pc: RunningTest, clock: Clock
) -> None:
    """Also while FanControl is gone, or the other one would think that it hangs."""
    pc.fake.answers = False
    beats: list[int | None] = []

    def look() -> None:
        beats.append(restore.last_beat(pc.state))

    clock.on_sleep = look
    with pytest.raises(FanControlError):
        pc.give_back()
    assert len(set(beats)) >= 100


def test_it_shows_that_too_while_nobody_can_tell_whether_the_fans_turn(
    pc: RunningTest, clock: Clock
) -> None:
    """FanControl has the user's config again, but shows only old values: 0 RPM."""
    pc.fake.set_value("/lpc/chip/0/fan/0", 0.0)
    beats: list[int | None] = []
    told: list[float] = []

    def look() -> None:
        pc.fake.frozen = pc.fake.current_config() == pc.fake.config
        if pc.fake.frozen and pc.state.exists():
            beats.append(restore.last_beat(pc.state))

    clock.on_sleep = look
    with pytest.raises(FansStandStillError):
        pc.give_back(lambda: told.append(clock.now))
    assert len(set(beats)) >= 100
    assert told and told[0] < 30, "people hear of it long before this gives up"


def test_the_tests_config_asks_for_full_speed_while_fancontrol_is_gone(
    pc: RunningTest, clock: Clock
) -> None:
    """Whoever starts it now gets the test's config, before any helper can change it."""

    def none_there() -> FakeFanControl:
        raise FanControlError("FanControl is not running.")

    assert watchdog._restore(pc.state, none_there, pc.startup) == 1
    assert pc.session.test_config.with_name("fan-0.sensor").read_bytes() == b"100"


def test_no_file_goes_while_the_tests_config_is_loaded(
    pc: RunningTest, clock: Clock
) -> None:
    """Whatever loads it once more, after the fans were already back."""
    looks = 0

    def once_more() -> None:
        nonlocal looks
        looks += pc.fake.current_config() == pc.fake.config
        if looks == 9:
            pc.fake.load_config(pc.session.test_config)

    clock.on_sleep = once_more
    pc.give_back()
    assert pc.fake.loads[-2:] == [pc.session.test_config, pc.fake.config]
    assert not pc.state.exists() and not pc.session.test_config.parent.exists()


def test_the_files_stay_when_fancontrol_ends_before_that_is_sure(
    pc: RunningTest, clock: Clock
) -> None:
    looks = 0

    def ends() -> None:
        nonlocal looks
        looks += 1
        pc.fake.answers = looks < 9

    clock.on_sleep = ends
    with pytest.raises(FanControlError, match="Start FanControl"):
        pc.give_back()
    assert pc.state.exists() and pc.session.test_config.exists()
    clock.on_sleep = nothing
    pc.fake.answers = True
    pc.give_back()
    assert not pc.state.exists()


def test_a_late_helper_leaves_the_next_test_alone(
    pc: RunningTest, clock: Clock
) -> None:
    """One that hung, and goes on after the app has given back and begun another."""
    old = pc.session
    pc.give_back()
    new = pc.begin("2")
    give_back(pc.fake, pc.state, old, pc.startup, nobody_looks=True)
    assert pc.fake.current_config() == new.test_config
    assert restore.load_session(pc.state) == new
    assert pc.startup.command == "2"


def test_a_helper_between_two_tries_leaves_the_next_test_alone(
    pc: RunningTest, clock: Clock
) -> None:
    def app_is_faster() -> None:
        if pc.fake.answers:
            return
        pc.fake.answers = True
        clock.on_sleep = nothing
        pc.give_back()
        pc.begin("2")

    pc.fake.answers = False

    def connect() -> FakeFanControl:
        if not pc.fake.answers:
            clock.on_sleep = app_is_faster
            raise FanControlError("FanControl is not answering.")
        return pc.fake

    assert watchdog._restore(pc.state, connect, pc.startup) == 0
    assert pc.fake.current_config().name == "acousticurve-test-2.json"
    assert pc.startup.command == "2"
