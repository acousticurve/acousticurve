import ctypes
import os
import subprocess
import sys
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

import linux_processes
import pytest
from fake_fancontrol import EXHAUST, Clock, FakeFanControl, FakeStartup

from acousticurve.fancontrol import processes, restore, watchdog
from acousticurve.fancontrol.model import FanControlError
from acousticurve.fancontrol.processes import Identity, Process
from acousticurve.fancontrol.restore import Session, save_session, state_path
from acousticurve.fancontrol.rpc import Rpc
from acousticurve.fancontrol.startup import Startup

APP = Path(__file__).with_name("watched_app.py")


@pytest.fixture(autouse=True)
def on_any_system(monkeypatch: pytest.MonkeyPatch) -> None:
    if sys.platform != "win32":
        for name in ("current", "identify", "open_process"):
            monkeypatch.setattr(processes, name, getattr(linux_processes, name))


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


def test_the_helper_has_a_program_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    python = [sys.executable, "-m", "acousticurve"]
    assert watchdog.program() == watchdog.helper_program() == python
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert watchdog.program() == [sys.executable]
    own = Path(sys.executable).with_name("AcoustiCurve safety helper.exe")
    assert watchdog.helper_program() == [str(own)]


def test_a_helper_that_cannot_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> list[str]:
        return [sys.executable, "-c", "raise SystemExit(1)"]

    monkeypatch.setattr(watchdog, "program", broken)
    monkeypatch.setattr(watchdog, "helper_program", broken)
    with pytest.raises(FanControlError, match="safety helper"):
        watchdog.start(tmp_path / "state.json")
    assert "did not start on its own" in caplog.text
    assert "started as a part of the app, but was never ready" in caplog.text


class EndedHelper:
    """Somebody ended it, and Windows may not even let go of it."""

    def __init__(self, stuck: bool = False) -> None:
        self._stuck = stuck

    def running(self) -> bool:
        if self._stuck:
            raise PermissionError(13, "Access is denied")
        return False

    def leave(self) -> None:
        if self._stuck:
            raise PermissionError(13, "Access is denied")

    def end(self) -> None: ...


def gives_back_without_a_helper(
    state: Path,
    fake: FakeFanControl,
    startup: FakeStartup,
    monkeypatch: pytest.MonkeyPatch,
    helper: EndedHelper,
) -> None:
    monkeypatch.setattr(watchdog, "connect_rpc", lambda: fake)
    monkeypatch.setattr(watchdog, "RunKey", lambda: startup)
    monkeypatch.setattr(watchdog, "_LOOK_S", 0.01)
    keeper = watchdog.Watchdog(state, helper)
    wait_until(lambda: fake.current_config() == fake.config)
    keeper.stop()
    assert not state.exists()


@pytest.mark.parametrize("stuck", [False, True])
def test_a_ready_file_that_is_locked_leaves_no_test_without_a_helper(
    stuck: bool,
    tmp_path: Path,
    fake: FakeFanControl,
    startup: FakeStartup,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Such as by a virus scanner. The new helper cannot say that it is ready."""
    state = state_path(tmp_path / "work")
    state.with_suffix(".ready").mkdir()  # no file, so it cannot be deleted as one
    gives_back_without_a_helper(state, fake, startup, monkeypatch, EndedHelper(stuck))
    with pytest.raises(FanControlError, match="safety helper"):
        watchdog.start(state)


def test_a_restore_that_meets_a_locked_file_goes_on(
    tmp_path: Path,
    fake: FakeFanControl,
    startup: FakeStartup,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = state_path(tmp_path / "work")
    real, failures = watchdog.give_back, [PermissionError(13, "Access is denied")]

    def give_back(
        rpc: Rpc,
        state_file: Path,
        session: Session,
        startup: Startup,
        *,
        nobody_looks: bool,
    ) -> None:
        if failures:
            raise failures.pop()
        real(rpc, state_file, session, startup, nobody_looks=nobody_looks)

    monkeypatch.setattr(watchdog, "give_back", give_back)
    assert watchdog.watch(state, lambda: True, fake, startup) == 0
    assert fake.current_config() == fake.config


def test_a_process_is_not_taken_for_a_later_one_with_its_id() -> None:
    this = processes.current()
    assert this.pid == os.getpid()
    process = processes.open_process(this)
    assert process.running() and not process.ends_within(0.01)
    process.close()
    with pytest.raises(ProcessLookupError):
        processes.open_process(Identity(this.pid, this.started - 1))


def test_an_ended_process() -> None:
    with subprocess.Popen(
        [sys.executable, "-c", "input()"], stdin=subprocess.PIPE
    ) as child:
        process = processes.open_process(processes.identify(child.pid))
        assert process.running()
        process.end()
        assert process.ends_within(10) and not process.running()
        process.close()


# The real processes, with only FanControl itself pretended.


def wait_until(true: Callable[[], bool]) -> None:
    since = time.monotonic()
    while not true():
        assert time.monotonic() - since < 30
        time.sleep(0.02)


class App:
    def __init__(self, folder: Path, process: subprocess.Popen[str]) -> None:
        self.process = process
        self.work = folder / "work"
        self.fancontrol = FakeFanControl(folder / "theirs")
        self.log = folder / "acousticurve-helper.log"

    def says(self, word: str) -> list[str]:
        """What follows this word on the next line that begins with it."""
        assert self.process.stdout is not None
        for line in self.process.stdout:
            first, *rest = line.split()
            if first == word:
                return rest
        raise AssertionError(f"the app ended before it said {word}")

    def helper(self) -> Process:
        pid, started = self.says("helper")
        return processes.open_process(Identity(int(pid), int(started)))

    def gets_its_fans_back(self) -> None:
        since = time.monotonic()
        wait_until(lambda: self.fancontrol.current_config() == self.fancontrol.config)
        print(f"The fans were back after {time.monotonic() - since:.2f} s")
        wait_until(lambda: not list(self.work.iterdir()))
        assert self.fancontrol.loads[1:] == [self.fancontrol.config]


@contextmanager
def running_app(folder: Path, then: str) -> Generator[App]:
    FakeFanControl.with_config(folder / "theirs")
    with subprocess.Popen(
        [sys.executable, APP, folder / "theirs", folder / "work", then],
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            yield App(folder, process)
        finally:
            process.kill()


def end_tree(pid: int) -> None:
    """The process, and all that lead to it as their parent's parent."""
    if sys.platform == "win32":
        # Python's launcher in a virtual environment is the parent of the real one. It
        # may end by itself before its turn, which taskkill then calls an error.
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], check=False)
        return
    tree = [pid]
    everybody = [int(p.name) for p in Path("/proc").iterdir() if p.name.isdecimal()]
    for one in tree:
        for other in everybody:
            try:
                if linux_processes.parent(other) == one:
                    tree.append(other)
            except ProcessLookupError:
                pass  # it ended meanwhile
    for one in tree:
        os.kill(one, 9)


@pytest.mark.parametrize("folder", ["work here", "Lüfter 风扇"])
@pytest.mark.parametrize("whole_tree", [False, True])
def test_an_app_that_is_ended(tmp_path: Path, folder: str, whole_tree: bool) -> None:
    with running_app(tmp_path / folder, "wait") as app:
        helper = app.helper()
        app.says("ready")
        assert app.fancontrol.current_config() != app.fancontrol.config
        if whole_tree:
            end_tree(app.process.pid)
        else:
            app.process.kill()
        app.process.wait(10)
        app.gets_its_fans_back()
        assert helper.ends_within(10)
        helper.close()
    log = app.log.read_text(encoding="utf-8")
    assert "AcoustiCurve is gone" in log
    assert "mine.json is loaded again" in log


def test_an_app_whose_helper_is_its_child_is_ended(tmp_path: Path) -> None:
    with running_app(tmp_path, "only a child") as app:
        app.says("ready")
        assert app.fancontrol.current_config() != app.fancontrol.config
        app.process.kill()
        app.gets_its_fans_back()


def test_an_app_that_ends_its_test(tmp_path: Path) -> None:
    with running_app(tmp_path, "end") as app:
        helper = app.helper()
        app.says("ready")
        assert helper.ends_within(10)
        helper.close()
        app.gets_its_fans_back()
    assert "AcoustiCurve is gone" not in app.log.read_text(encoding="utf-8")


def test_an_app_that_is_ended_while_it_gives_the_fans_back(tmp_path: Path) -> None:
    """As Windows does with one that takes long to close. The fans run by then."""
    with running_app(tmp_path, "closing") as app:
        app.says("ready")
        wait_until(lambda: app.fancontrol.values([EXHAUST])[EXHAUST] == 100)
        app.process.kill()
        assert app.fancontrol.current_config() != app.fancontrol.config
        app.gets_its_fans_back()
    log = app.log.read_text(encoding="utf-8")
    assert "AcoustiCurve is gone" in log


def test_a_helper_that_is_ended_is_started_again(tmp_path: Path) -> None:
    with running_app(tmp_path, "wait") as app:
        first = app.helper()
        app.says("ready")
        first.end()
        second = app.helper()
        assert second.running()
        wait_until(lambda: app.log.read_text(encoding="utf-8").count("is ready") == 2)
        app.process.kill()
        app.gets_its_fans_back()
        first.close()
        second.close()


def test_the_app_gives_the_fans_back_if_no_helper_starts(tmp_path: Path) -> None:
    with running_app(tmp_path, "no second helper") as app:
        helper = app.helper()
        app.says("ready")
        helper.end()
        app.gets_its_fans_back()
        assert app.process.poll() is None
        helper.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has jobs")
def test_an_app_whose_job_is_ended(tmp_path: Path) -> None:
    with running_app(tmp_path, "job") as app:
        app.says("ready")
        app.process.kill()
        app.gets_its_fans_back()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has jobs")
def test_a_job_that_the_helper_may_not_leave(tmp_path: Path) -> None:
    """Better a helper that ends with the job than none."""
    with running_app(tmp_path, "strict job") as app:
        helper = app.helper()
        app.says("ready")
        assert helper.running()
        app.process.kill()
        assert helper.ends_within(10)
        helper.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows has these messages")
def test_an_app_that_is_ended_through_its_window(tmp_path: Path) -> None:
    """As Task Manager does it: ask the window to close, and do not wait for long."""
    if sys.platform != "win32":
        return
    with running_app(tmp_path, "window") as app:
        app.helper().close()
        app.says("ready")
        user32 = ctypes.WinDLL("user32")
        user32.FindWindowW.restype = ctypes.c_void_p
        title = app.work.as_posix()
        wait_until(lambda: bool(user32.FindWindowW(None, title)))
        window: int = user32.FindWindowW(None, title)
        user32.PostMessageW(ctypes.c_void_p(window), 0x0010, 0, 0)  # WM_CLOSE
        app.says("closing")
        time.sleep(3)
        app.process.kill()
        app.gets_its_fans_back()
