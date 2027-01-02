import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from fake_sounddevice import FakeSoundDevice
from PySide6.QtGui import QGuiApplication

from acousticurve import selfcheck
from acousticurve.assistant import setup_text
from acousticurve.audio.hotplug import DeviceWatch
from acousticurve.selfcheck import self_check
from acousticurve.ui import window


def yes(watch: DeviceWatch) -> bool:
    return True


def no(watch: DeviceWatch) -> bool:
    return False


@pytest.fixture
def linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch, application: QGuiApplication) -> None:
    """Pretended, with stand-ins for what only Windows has."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "sounddevice", FakeSoundDevice(set()))
    for name in ("wgpu", "pythonnet", "clr"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    monkeypatch.setattr(DeviceWatch, "works", yes)


@pytest.mark.usefixtures("linux")
def test_ends_with_ok(capsys: pytest.CaptureFixture[str]) -> None:
    assert self_check() == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == "OK"
    assert "sounddevice" not in "".join(lines)
    assert any("hum found at 60%" in line for line in lines)
    assert "MCP server: acousticurve answers" in lines


@pytest.mark.usefixtures("windows")
def test_on_windows_it_lists_microphones(capsys: pytest.CaptureFixture[str]) -> None:
    assert self_check() == 0
    out = capsys.readouterr().out
    assert "sounddevice" in out and "wgpu" in out and "clr" in out
    assert "files ready" in out
    assert "Desk Mic" in out
    assert "new microphones: noticed" in out


@pytest.mark.usefixtures("windows")
def test_a_copy_that_does_not_notice_new_microphones_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(DeviceWatch, "works", no)
    assert self_check() == 1
    assert "Failed: new microphones" in capsys.readouterr().out


@pytest.mark.usefixtures("windows")
def test_a_missing_library_fails_but_the_rest_is_checked(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "wgpu", None)
    assert self_check() == 1
    lines = capsys.readouterr().out.splitlines()
    assert [line for line in lines if line.startswith("Failed")] == [
        line for line in lines if "wgpu" in line
    ]
    assert any("Desk Mic" in line for line in lines)
    assert "OK" not in lines


@pytest.mark.usefixtures("windows")
def test_a_window_file_with_a_fault_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "Main.qml").write_text("import QtQuick.NotThere\nItem {}\n")
    monkeypatch.setattr(window, "_QML", tmp_path)
    assert self_check() == 1
    assert "Failed: window" in capsys.readouterr().out


@pytest.mark.usefixtures("linux")
def test_an_mcp_server_that_does_not_start_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(_: Path) -> tuple[str, ...]:
        return sys.executable, "-c", "raise SystemExit(3)"

    monkeypatch.setattr(setup_text, "server_command", broken)
    assert self_check() == 1
    assert "Failed: MCP server: ValueError" in capsys.readouterr().out


@pytest.mark.usefixtures("linux")
def test_a_wrong_answer_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(selfcheck, "_HUM_DB", 0.0)
    assert self_check() == 1
    assert "Failed" in capsys.readouterr().out


@pytest.mark.usefixtures("linux")
def test_the_servers_own_errors_need_no_place_to_go(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Windows cannot hand on what some terminals give a program for them."""
    given: list[int | None] = []
    start = subprocess.Popen

    def watched(
        command: list[str],
        *,
        stdin: int | None = None,
        stdout: int | None = None,
        stderr: int | None = None,
        creationflags: int = 0,
    ) -> subprocess.Popen[bytes]:
        given.extend((stdin, stdout, stderr))
        return start(
            command,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            creationflags=creationflags,
        )

    monkeypatch.setattr(selfcheck.subprocess, "Popen", watched)
    assert self_check() == 0
    assert None not in given
