import runpy
import subprocess
import sys
from importlib.metadata import distribution
from pathlib import Path

import PySide6
import pytest

from acousticurve import cli

PACKAGING = Path(__file__).parents[1] / "packaging"
ENTRY = PACKAGING / "entry_window.py"


def finish(package: Path) -> None:
    """What build.ps1 does with the folder that PyInstaller made."""
    subprocess.run([sys.executable, PACKAGING / "finish.py", package], check=True)


@pytest.mark.parametrize(
    ("given", "passed_on"),
    [
        (["--watchdog", "state.json"], ["--watchdog", "state.json"]),
        (["--restore", "state.json"], ["--restore", "state.json"]),
        (["--load", "cpu", "1", "5"], ["--load", "cpu", "1", "5"]),
        (["analyse", "sweep.csv"], []),
        ([], []),
    ],
)
def test_the_window_program_is_also_its_own_helper(
    monkeypatch: pytest.MonkeyPatch, given: list[str], passed_on: list[str]
) -> None:
    seen: list[list[str]] = []

    def main(arguments: list[str]) -> int:
        seen.append(arguments)
        return 0

    monkeypatch.setattr(cli, "main", main)
    monkeypatch.setattr(sys, "argv", ["AcoustiCurve.exe", *given])
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(str(ENTRY), run_name="__main__")
    assert ended.value.code == 0
    assert seen == [passed_on]


def test_the_package_has_the_licences(tmp_path: Path) -> None:
    finish(tmp_path)
    folder = tmp_path / "licences"
    assert "Version 3, 29 June 2007" in (folder / "GPL-3.0.txt").read_text("utf-8")
    assert "GNU LESSER" in (folder / "LGPL-3.0.txt").read_text("utf-8")
    notice = (folder / "NOTICE.txt").read_text("utf-8")
    assert f"PySide6-{PySide6.__version__}-src" in notice
    assert "{" not in notice
    libraries = {file.parent.name for file in folder.glob("libraries/*/*")}
    assert {"Python", "numpy", "scipy"} <= libraries
    assert "pytest" not in libraries


def test_no_licence_replaces_another_of_the_same_name(tmp_path: Path) -> None:
    finish(tmp_path)
    folder = tmp_path / "licences" / "libraries" / "numpy"
    packed = {f.read_bytes() for f in folder.rglob("*") if f.is_file()}
    own = [f for f in distribution("numpy").files or [] if "licenses" in f.parts]
    assert own
    assert {Path(str(f.locate())).read_bytes() for f in own} == packed


def test_the_package_has_the_help_as_pages_for_a_browser(tmp_path: Path) -> None:
    finish(tmp_path)
    page = (tmp_path / "docs" / "fancontrol-settings.html").read_text("utf-8")
    assert "<title>FanControl's settings and your test</title>" in page
    assert "<table>" in page
    assert "src=" not in page  # nothing to fetch


@pytest.mark.parametrize(
    "library", ("FanControl.IPC.dll", "Grpc.Core.Api.dll", "Google.Protobuf.DLL")
)
def test_a_package_with_fancontrols_libraries_is_refused(
    tmp_path: Path, library: str
) -> None:
    (tmp_path / "_internal").mkdir()
    (tmp_path / "_internal" / library).touch()
    with pytest.raises(subprocess.CalledProcessError):
        finish(tmp_path)
