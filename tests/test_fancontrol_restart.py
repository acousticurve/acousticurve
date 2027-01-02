import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace, TracebackType
from typing import Self

import pytest
from fake_fancontrol import Clock, FakeFanControl, FakeStartup

from acousticurve.fancontrol import restart, restore, startup
from acousticurve.fancontrol.restore import Session, save_session, state_path
from acousticurve.fancontrol.startup import RunKey

ADD, REMOVE = RunKey.add, RunKey.remove
KEEP, KEPT, DROP = RunKey.keep_config, RunKey.kept_config, RunKey.drop_config
"""Before conftest.py takes them away from every test."""


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    for module in (restart, restore):
        monkeypatch.setattr(module, "sleep", clock.sleep)
        monkeypatch.setattr(module, "monotonic", clock)
    return clock


class Restarted:
    """A PC that restarted in the middle of a test."""

    def __init__(self, folder: Path) -> None:
        self.fake = FakeFanControl.with_config(folder / "theirs")
        self.state = state_path(folder / "work")
        self.startup = FakeStartup()
        self.session = self.test("1")
        self.fake.load_config(self.session.test_config)

    def test(self, number: str) -> Session:
        config = self.state.parent / f"test-{number}" / f"test-{number}.json"
        config.parent.mkdir(parents=True)
        config.write_bytes(self.fake.config.read_bytes())
        session = Session(self.fake.config, config)
        save_session(self.state, session)
        assert restart.prepare(self.state, self.startup)
        return session

    def sign_in(self) -> int:
        return restart.restore(self.state, self.connect, self.startup)

    def connect(self) -> FakeFanControl:
        self.fake.current_config()  # raises when it does not answer
        return self.fake


@pytest.fixture
def pc(tmp_path: Path, clock: Clock) -> Restarted:
    return Restarted(tmp_path)


def test_gives_the_fans_back_once_fancontrol_has_started(
    pc: Restarted, clock: Clock
) -> None:
    pc.fake.answers = False

    def start() -> None:
        pc.fake.answers = clock.now > 200

    clock.on_sleep = start
    assert pc.sign_in() == 0
    assert pc.fake.loads[1:] == [pc.fake.config]
    assert pc.startup.command is None
    assert list(pc.state.parent.iterdir()) == []


def test_leaves_another_config_alone(pc: Restarted, tmp_path: Path) -> None:
    other = tmp_path / "theirs" / "other.json"
    other.write_bytes(pc.fake.config.read_bytes())
    pc.fake.load_config(other)
    assert pc.sign_in() == 0
    assert pc.fake.current_config() == other
    assert pc.startup.command is None
    assert list(pc.state.parent.iterdir()) == []


def test_waits_until_fancontrol_knows_its_config(
    pc: Restarted, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready = pc.fake.current_config

    def starting() -> Path:
        return ready() if clock.now > 60 else pc.fake.config.parent

    monkeypatch.setattr(pc.fake, "current_config", starting)
    assert pc.sign_in() == 0
    assert pc.fake.loads[1:] == [pc.fake.config]


def test_tries_again_at_the_next_sign_in(pc: Restarted) -> None:
    pc.fake.answers = False
    assert pc.sign_in() == 1
    assert pc.startup.command is not None and pc.state.exists()
    pc.fake.answers = True
    assert pc.sign_in() == 0
    assert pc.fake.current_config() == pc.fake.config


def test_does_nothing_when_the_fans_are_back(pc: Restarted) -> None:
    pc.state.unlink()
    assert pc.sign_in() == 0
    assert len(pc.fake.loads) == 1
    assert pc.startup.command is None


def test_leaves_a_test_alone_that_started_meanwhile(
    pc: Restarted, clock: Clock
) -> None:
    pc.fake.answers = False

    def open_the_app() -> None:
        if clock.now > 100 and not pc.fake.answers:
            pc.fake.answers = True
            restore.give_back(pc.fake, pc.state, pc.session, pc.startup)
            pc.fake.load_config(pc.test("2").test_config)

    clock.on_sleep = open_the_app
    assert pc.sign_in() == 0
    assert pc.fake.current_config().name == "test-2.json"
    assert pc.state.exists() and pc.startup.command is not None


def test_a_damaged_state_file_is_left_for_the_app(pc: Restarted) -> None:
    pc.state.write_text("{", encoding="utf-8")
    assert pc.sign_in() == 1
    assert pc.state.exists() and len(pc.fake.loads) == 1


def package(folder: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(folder / "AcoustiCurve.exe"))
    return state_path(folder / "data" / "fancontrol")


def test_the_packages_command_finds_the_state_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = package(tmp_path / "My apps", monkeypatch)
    startup = FakeStartup()
    assert restart.prepare(state, startup)
    short = Path("data", "fancontrol", "restore.json")
    program = str(tmp_path / "My apps" / "AcoustiCurve.exe")
    assert startup.command == f'"{program}" --restore {short}'

    found: list[Path] = []

    def note(state_file: Path, connect: object, startup: object) -> int:
        found.append(state_file)
        return 0

    monkeypatch.setattr(restart, "restore", note)
    assert restart.main([str(short)]) == 0
    assert found == [state]


def test_the_command_from_source_works_in_any_folder(tmp_path: Path) -> None:
    state = state_path(tmp_path / "a b")
    startup = FakeStartup()
    assert restart.prepare(state, startup)
    start = [sys.executable, "-m", "acousticurve", "--restore", str(state)]
    assert startup.command == subprocess.list2cmdline(start)


def test_a_command_too_long_for_windows_is_not_registered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    state = package(tmp_path / ("x" * 250), monkeypatch)
    startup = FakeStartup()
    assert not restart.prepare(state, startup)
    assert startup.command is None
    assert "too long" in caplog.text


def test_the_users_config_is_on_the_disk_before_a_test_relies_on_it(
    pc: Restarted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without that, a power cut can leave an empty file, and nobody knows which config
    to load."""
    done: list[object] = []
    replace = os.replace

    def fsync(file: int) -> None:
        done.append(os.fstat(file).st_size)

    def rename(old: Path, new: Path) -> None:
        done.append(new)
        replace(old, new)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", rename)
    save_session(pc.state, pc.session)
    assert done == [pc.state.stat().st_size, pc.state]


class FakeRunKey:
    """A key of the registry. No test touches the real one."""

    def __init__(self) -> None:
        self.commands: dict[str, str] = {}

    def open(self, *_: object) -> Self:
        return self

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None: ...

    def set(self, _key: Self, name: str, _zero: int, _kind: int, command: str) -> None:
        self.commands[name] = command

    def flush(self, _key: Self) -> None: ...

    def query(self, _key: Self, name: str) -> tuple[str, int]:
        self._check(name)
        return self.commands[name], 1

    def delete(self, _key: Self, name: str) -> None:
        self._check(name)
        del self.commands[name]

    def _check(self, name: str) -> None:
        if name not in self.commands:
            raise FileNotFoundError(2, "The system cannot find the file specified")


def pretend_windows(monkeypatch: pytest.MonkeyPatch) -> FakeRunKey:
    key = FakeRunKey()
    winreg = SimpleNamespace(
        HKEY_CURRENT_USER=1,
        KEY_SET_VALUE=2,
        REG_SZ=1,
        CreateKey=key.open,
        OpenKey=key.open,
        SetValueEx=key.set,
        QueryValueEx=key.query,
        FlushKey=key.flush,
        DeleteValue=key.delete,
    )
    monkeypatch.setitem(sys.modules, "winreg", winreg)
    monkeypatch.setattr(startup, "sys", SimpleNamespace(platform="win32"))
    return key


def test_windows_starts_the_restore_until_the_fans_are_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = pretend_windows(monkeypatch)
    ADD(RunKey(), "the restore")
    assert [*key.commands.values()] == ["the restore"]
    REMOVE(RunKey())
    REMOVE(RunKey())  # there may be none
    assert key.commands == {}


def test_windows_keeps_the_users_config_for_each_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = pretend_windows(monkeypatch)
    assert KEPT(RunKey(), "test-1") is None
    KEEP(RunKey(), "test-1", "quiet.json")
    KEEP(RunKey(), "test-2", "loud.json")
    assert KEPT(RunKey(), "test-1") == "quiet.json"
    DROP(RunKey(), "test-1")
    DROP(RunKey(), "test-1")  # there may be none
    assert key.commands == {"test-2": "loud.json"}
