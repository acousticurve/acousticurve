"""The text that people copy has to survive any folder name."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from acousticurve.assistant.setup_text import (
    for_claude_code,
    for_others,
    server_command,
)

PROGRAMS = [
    r"C:\Tools\AcoustiCurve\acousticurve-cli.exe",
    r"C:\My Programs\AcoustiCurve 0.1\acousticurve-cli.exe",
    r"D:\100% $HOME `quiet` & (co)\acousticurve-cli.exe",
    r"C:\Users\O'Brien\it’s\acousticurve-cli.exe",
    r"C:\Users\Jürgen\机箱\acousticurve-cli.exe",
]


def test_a_plain_path_is_quoted_too() -> None:
    """Pasted into bash, as in WSL, its backslashes would vanish without a word."""
    assert for_claude_code([PROGRAMS[0], "mcp"]) == (
        r"claude mcp add --scope user acousticurve "
        r"'C:\Tools\AcoustiCurve\acousticurve-cli.exe' mcp"
    )


def test_a_path_with_spaces_or_signs_is_quoted_for_powershell() -> None:
    assert for_claude_code([PROGRAMS[1], "mcp"]).endswith(
        r" 'C:\My Programs\AcoustiCurve 0.1\acousticurve-cli.exe' mcp"
    )
    assert r"'C:\Users\O''Brien\it’’s\acousticurve-cli.exe'" in for_claude_code(
        [PROGRAMS[3], "mcp"]
    )


@pytest.mark.parametrize("program", PROGRAMS)
def test_the_json_gives_back_the_path(program: str) -> None:
    read = json.loads(for_others([program, "mcp"]))
    assert read == {
        "mcpServers": {"acousticurve": {"command": program, "args": ["mcp"]}}
    }


@pytest.mark.skipif(shutil.which("powershell.exe") is None, reason="needs PowerShell")
@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
@pytest.mark.parametrize("program", PROGRAMS)
def test_powershell_passes_the_path_on(program: str, tmp_path: Path) -> None:
    show = tmp_path / "show.py"
    show.write_text("import json, sys; print(json.dumps(sys.argv[1:]))", "utf-8")
    line = for_claude_code([program, "mcp"]).removeprefix("claude ")
    python = sys.executable.replace("'", "''")
    script = tmp_path / "try.ps1"
    script.write_text(f"& '{python}' '{show}' {line}\n", "utf-8-sig")
    said = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
        check=True,
        capture_output=True,
        timeout=60,
    ).stdout
    assert json.loads(said)[-2:] == [program, "mcp"]


def test_the_package_names_its_console_program(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "AcoustiCurve.exe"))
    assert server_command(tmp_path / "data") == (
        str(tmp_path / "acousticurve-cli.exe"),
        "mcp",
    )


def test_a_checkout_names_its_own_data_folder(tmp_path: Path) -> None:
    command = server_command(tmp_path)
    assert command == (
        sys.executable,
        "-m",
        "acousticurve.assistant",
        "--data",
        str(tmp_path.resolve()),
    )
    assert " -- " in for_claude_code(command)
