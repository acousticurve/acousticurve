import sys
from types import ModuleType

import pytest
from fake_sounddevice import FakeSoundDevice

from acousticurve import selfcheck
from acousticurve.selfcheck import self_check


@pytest.fixture
def linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pretended, with stand-ins for what only Windows has."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "sounddevice", FakeSoundDevice(set()))
    for name in ("dearpygui", "dearpygui.dearpygui", "wgpu", "pythonnet", "clr"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))


@pytest.mark.usefixtures("linux")
def test_ends_with_ok(capsys: pytest.CaptureFixture[str]) -> None:
    assert self_check() == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == "OK"
    assert "sounddevice" not in "".join(lines)
    assert any("hum found at 60 %" in line for line in lines)


@pytest.mark.usefixtures("windows")
def test_on_windows_it_lists_microphones(capsys: pytest.CaptureFixture[str]) -> None:
    assert self_check() == 0
    out = capsys.readouterr().out
    assert "sounddevice" in out and "dearpygui" in out and "clr" in out
    assert "wgpu" in out
    assert "Desk Mic" in out


@pytest.mark.usefixtures("windows")
def test_a_missing_library_fails_but_the_rest_is_checked(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "dearpygui.dearpygui", None)
    assert self_check() == 1
    lines = capsys.readouterr().out.splitlines()
    assert [line for line in lines if line.startswith("Failed")] == [
        line for line in lines if "dearpygui" in line
    ]
    assert any("Desk Mic" in line for line in lines)
    assert "OK" not in lines


@pytest.mark.usefixtures("linux")
def test_a_wrong_answer_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(selfcheck, "_HUM_DB", 0.0)
    assert self_check() == 1
    assert "Failed" in capsys.readouterr().out
