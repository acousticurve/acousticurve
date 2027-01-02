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
    GOOGLE,
    NotGenuineError,
    Signer,
    is_signed,
    read_known,
    read_signed,
)
from acousticurve.fancontrol.model import (
    FanControlError,
    NewerFanControlError,
    WrongFanControlError,
)
from acousticurve.fancontrol.restore import Session, save_session, speed, state_path
from acousticurve.fancontrol.rpc import Rpc

on_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows checks them")
PIPES = "GrpcDotNetNamedPipes.dll"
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


def original(folder: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Signer | None]:
    """A FanControl that passes, and who has signed each of its files."""
    signers: dict[str, Signer | None] = {
        "FanControl.exe": FANCONTROL,
        "FanControl.IPC.dll": FANCONTROL,
        "Google.Protobuf.dll": GOOGLE,
        "Grpc.Core.Api.dll": GOOGLE,
    }
    for name in (*signers, PIPES, "FanControl.runtimeconfig.json"):
        (folder / name).write_text(name, encoding="utf-8")

    def read(path: Path) -> tuple[bytes, Signer | None]:
        return path.read_bytes(), signers[path.name]

    monkeypatch.setattr(genuine, "_read", read)
    known = hashlib.sha256(PIPES.encode()).hexdigest()
    monkeypatch.setattr(dotnet, "NAMED_PIPES_SHA256", known)
    monkeypatch.setattr(dotnet, "fancontrol_folder", lambda: folder)
    return signers


def test_the_original_passes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original(tmp_path, monkeypatch)
    checked = dotnet.checked_libraries(tmp_path)
    assert list(checked) == list(dotnet._LIBRARIES), "each after those that it needs"
    assert all(content == name.encode() for name, content in checked.items())


@pytest.mark.parametrize("signer", [None, Signer("Somebody Else", "US")])
@pytest.mark.parametrize(
    "name",
    [
        "FanControl.exe",
        "FanControl.IPC.dll",
        "Google.Protobuf.dll",
        "Grpc.Core.Api.dll",
    ],
)
def test_each_file_has_to_be_signed_by_its_author(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, signer: Signer | None
) -> None:
    """No fan can be slowed then either, as that needs the connection."""
    original(tmp_path, monkeypatch)[name] = signer
    (tmp_path / PIPES).write_text("another", encoding="utf-8")  # this comes first
    with pytest.raises(WrongFanControlError, match="could not verify"):
        dotnet.connect_rpc()


def test_a_library_that_nobody_signs_has_to_be_known(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An update of FanControl would not help, so it must not ask for one."""
    original(tmp_path, monkeypatch)
    (tmp_path / PIPES).write_text("a newer one", encoding="utf-8")
    with pytest.raises(NewerFanControlError, match="newest version of AcoustiCurve"):
        dotnet.connect_rpc()


@pytest.mark.parametrize(
    ("version", "why"), [(272, "You have V272. Update to V273"), (273, ""), (None, "")]
)
def test_the_oldest_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: int | None, why: str
) -> None:
    original(tmp_path, monkeypatch)

    def file_version(_: Path) -> int | None:
        return version

    monkeypatch.setattr(dotnet, "file_version", file_version)
    if why:
        with pytest.raises(WrongFanControlError, match=why):
            dotnet.check_edition(tmp_path)
    else:
        dotnet.check_edition(tmp_path)
    (tmp_path / "FanControl.runtimeconfig.json").unlink()
    with pytest.raises(WrongFanControlError, match=r"\.NET Framework edition"):
        dotnet.check_edition(tmp_path)


@pytest.mark.parametrize("library", dotnet._LIBRARIES)
@pytest.mark.parametrize(
    ("version", "error"),
    [
        (272, WrongFanControlError),
        (273, NewerFanControlError),
        (400, NewerFanControlError),
        (None, WrongFanControlError),
    ],
)
def test_a_library_that_is_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    library: str,
    version: int | None,
    error: type[FanControlError],
) -> None:
    """A newer version can have dropped or renamed it, and an older one not have it."""
    original(tmp_path, monkeypatch)
    (tmp_path / library).unlink()

    def file_version(_: Path) -> int | None:
        return version

    monkeypatch.setattr(dotnet, "file_version", file_version)
    with pytest.raises(error):
        dotnet.connect_rpc()


def test_an_update_does_not_matter_once_the_libraries_are_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app may have to give fans back then."""
    original(tmp_path, monkeypatch)
    (tmp_path / PIPES).unlink()
    monkeypatch.setattr(dotnet, "_loaded", set(dotnet._LIBRARIES))

    class Connected:
        def __init__(self, folder: Path) -> None:
            self.folder = folder

        def check(self) -> None: ...

    monkeypatch.setattr(dotnet, "_DotNetRpc", Connected)
    assert isinstance(dotnet.connect_rpc(), Connected)


@on_windows
def test_the_version_of_a_program() -> None:
    assert genuine.file_version(explorer()) == 10


def test_a_file_without_a_version(tmp_path: Path) -> None:
    (tmp_path / "FanControl.exe").write_bytes(b"MZ")
    assert genuine.file_version(tmp_path / "FanControl.exe") is None


@pytest.mark.skipif("FANCONTROL_RELEASES" not in os.environ, reason="needs them")
def test_the_releases_of_fancontrol_pass() -> None:
    """package.yml gets the oldest and the newest one before it builds a package."""
    folders = [*Path(os.environ["FANCONTROL_RELEASES"]).iterdir()]
    assert folders
    for folder in folders:
        dotnet.check_edition(folder)
        assert len(dotnet.checked_libraries(folder)) == 4
        theirs = json.loads((folder / "FanControl.runtimeconfig.json").read_bytes())
        ours = json.loads(dotnet.DOTNET.read_bytes())
        for key in ("frameworks", "rollForward"):
            assert ours["runtimeOptions"][key] == theirs["runtimeOptions"][key]


@pytest.mark.parametrize("refused", [WrongFanControlError, NewerFanControlError])
@pytest.mark.parametrize("at", ["sign-in", "start of the app"])
def test_an_interrupted_test_waits_at_full_speed_until_one_is_updated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    at: str,
    refused: type[FanControlError],
) -> None:
    """The PC lost power in a test, and now FanControl is too old, or too new."""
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
            raise refused("Update it.")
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
        with pytest.raises(refused, match=r"^Update it\..*config.*may not be loaded"):
            give_back()
    assert slowed.read_bytes() == speed(100)
    assert state.exists() and startup.command is not None
    known = True
    give_back()
    assert fake.current_config() == fake.config
    assert not state.exists() and startup.command is None
