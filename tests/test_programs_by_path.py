"""Nothing runs only because it is in the current folder."""

import subprocess
from pathlib import Path

import pytest

from acousticurve.assistant.setup_text import server_command
from acousticurve.fancontrol import card_limit
from acousticurve.measure import power
from acousticurve.ui import desktop


def test_no_program_of_the_current_folder_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Python looks there first on Windows, for nvidia-smi.bat too."""
    monkeypatch.setattr(card_limit.shutil, "which", r".\{}.BAT".format)
    monkeypatch.setattr(card_limit.sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path / "Windows"))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "Programs"))
    ran: list[object] = []

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        ran.append(command[0])
        return subprocess.CompletedProcess(command, 1, "", "")

    monkeypatch.setattr(card_limit.subprocess, "run", run)
    assert card_limit.nvidia_cards() == ()
    assert power._command() is None, "the cooling test asks the card too"
    assert ran == []


def test_explorer_is_the_one_of_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[str] = []
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    monkeypatch.setenv("SYSTEMROOT", r"C:\Windows")
    monkeypatch.setattr(desktop.subprocess, "Popen", ran.append)
    desktop.Desktop(tmp_path).show_file(r"C:\a b\result.png")
    (command,) = ran
    assert command.startswith('"C:\\Windows') and command.endswith(
        r'explorer.exe" /select,"C:\a b\result.png"'
    )


def test_the_mcp_server_of_a_checkout_imports_nothing_from_an_open_project(
    tmp_path: Path,
) -> None:
    """An assistant starts it in the folder that it works in, such as a cloned
    repository."""
    (tmp_path / "argparse.py").write_text(
        "print('code of the project ran'); raise SystemExit(0)", encoding="utf-8"
    )
    said = subprocess.run(
        [*server_command(tmp_path / "data"), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    ).stdout
    assert "code of the project ran" not in said
    assert "--data" in said
