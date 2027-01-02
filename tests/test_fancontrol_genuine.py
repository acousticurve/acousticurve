import hashlib
import json
import os
import sys
from pathlib import Path

import pytest
from fake_fancontrol import Clock, FakeFanControl, FakeStartup

from acousticurve.fancontrol import dotnet, find, genuine, link, restart, restore
from acousticurve.fancontrol.genuine import (
    FANCONTROL,
    NotGenuineError,
    Signer,
    is_signed,
    read_known,
    read_signed,
)
from acousticurve.fancontrol.model import WrongFanControlError
from acousticurve.fancontrol.restore import Session, save_session, speed, state_path
from acousticurve.fancontrol.rpc import Rpc

on_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows checks them")
WINDOWS = Signer("Microsoft Windows", "US")


def explorer() -> Path:
    return Path(os.environ["SYSTEMROOT"], "explorer.exe")


def signed_by(
    monkeypatch: pytest.MonkeyPatch, signers: dict[str, Signer | None]
) -> None:
    def read(path: Path) -> tuple[bytes, Signer | None]:
        return path.read_bytes(), signers.get(path.parent.name)

    monkeypatch.setattr(genuine, "_read", read)


@on_windows
def test_a_program_of_windows_is_signed_by_microsoft() -> None:
    assert read_signed(explorer(), WINDOWS) == explorer().read_bytes()


@on_windows
def test_somebody_else_has_signed_it() -> None:
    with pytest.raises(NotGenuineError, match="Microsoft Windows"):
        read_signed(explorer(), FANCONTROL)


@on_windows
def test_a_changed_program_is_not_signed(tmp_path: Path) -> None:
    content = bytearray(explorer().read_bytes())
    content[len(content) // 2] ^= 1
    changed = tmp_path / "explorer.exe"
    changed.write_bytes(content)
    assert not is_signed(changed, WINDOWS)


def test_a_file_without_a_signature(tmp_path: Path) -> None:
    program = tmp_path / "FanControl.exe"
    program.write_bytes(b"MZ")
    assert not is_signed(program, FANCONTROL)
    assert not is_signed(tmp_path / "missing.exe", FANCONTROL)


def test_a_known_file_has_to_be_exactly_that(tmp_path: Path) -> None:
    library = tmp_path / "library.dll"
    library.write_bytes(b"known")
    known = hashlib.sha256(b"known").hexdigest()
    assert read_known(library, known) == b"known"
    library.write_bytes(b"changed")
    with pytest.raises(NotGenuineError, match=r"library\.dll"):
        read_known(library, known)


def test_a_program_that_only_has_the_name_does_not_hide_the_real_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    programs = [tmp_path / name / "FanControl.exe" for name in ("other", "real")]
    for program in programs:
        program.parent.mkdir()
        program.touch()
    monkeypatch.setattr(find, "_running_programs", lambda: programs)
    signed_by(monkeypatch, {"real": FANCONTROL})
    assert find.fancontrol_folder() == tmp_path / "real"
    signed_by(monkeypatch, {})
    assert find.fancontrol_folder() == tmp_path / "other"


@pytest.mark.parametrize("program_is_real", [True, False])
def test_nothing_of_another_fancontrol_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, program_is_real: bool
) -> None:
    """No fan can be slowed then either, as that needs the connection."""
    for name in ("FanControl.exe", "FanControl.runtimeconfig.json", *dotnet._LIBRARIES):
        (tmp_path / name).touch()
    signed_by(monkeypatch, {tmp_path.name: FANCONTROL if program_is_real else None})
    monkeypatch.setattr(dotnet, "fancontrol_folder", lambda: tmp_path)
    started: list[Path] = []
    monkeypatch.setattr(dotnet, "_start_dotnet", started.append)
    with pytest.raises(WrongFanControlError, match="could not verify"):
        dotnet.connect_rpc()
    assert not started


def test_only_the_frameworks_are_taken_from_the_settings(tmp_path: Path) -> None:
    core = {"name": "Microsoft.NETCore.App", "version": "10.0.0"}
    settings = tmp_path / "FanControl.runtimeconfig.json"
    options = {
        "frameworks": [core, {"name": "Another.App", "version": "1.0.0"}],
        "additionalProbingPaths": ["C:/elsewhere"],
        "configProperties": {"STARTUP_HOOKS": "C:/elsewhere/code.dll"},
    }
    settings.write_text(json.dumps({"runtimeOptions": options}), encoding="utf-8")
    assert dotnet.runtime_settings(settings) == {
        "runtimeOptions": {"rollForward": "LatestMinor", "frameworks": [core]}
    }


@pytest.mark.parametrize("at", ["sign-in", "start of the app"])
def test_an_interrupted_test_waits_at_full_speed_for_a_version_that_knows_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, at: str
) -> None:
    """Such as when FanControl was updated after the PC lost power in a test."""
    clock, startup = Clock(), FakeStartup()
    for module in (restart, restore):
        monkeypatch.setattr(module, "sleep", clock.sleep)
        monkeypatch.setattr(module, "monotonic", clock)
    fake = FakeFanControl.with_config(tmp_path / "theirs")
    state = state_path(tmp_path / "work")
    session = Session(fake.config, state.parent / "test-1" / "acousticurve-test-1.json")
    session.test_config.parent.mkdir(parents=True)
    session.test_config.write_bytes(fake.config.read_bytes())
    slowed = session.test_config.with_name("fan-0.sensor")
    slowed.write_bytes(speed(20))
    save_session(state, session)
    assert restart.prepare(state, startup)
    fake.load_config(session.test_config)
    known = False

    def connect() -> Rpc:
        if not known:
            raise WrongFanControlError("could not verify")
        return fake

    def give_back() -> None:
        if at == "sign-in":
            assert restart.restore(state, connect, startup) == (0 if known else 1)
        else:
            link.recover(state.parent)

    monkeypatch.setattr(link, "connect_rpc", connect)
    monkeypatch.setattr(link, "RunKey", lambda: startup)
    if at == "sign-in":
        give_back()
    else:
        with pytest.raises(WrongFanControlError):
            give_back()
    assert slowed.read_bytes() == speed(100)
    assert state.exists() and startup.command is not None
    known = True
    give_back()
    assert fake.current_config() == fake.config
    assert not state.exists() and startup.command is None
