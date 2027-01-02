import re
import runpy
import subprocess
import sys
from collections.abc import Callable
from html.parser import HTMLParser
from importlib.metadata import distribution
from pathlib import Path
from typing import override
from urllib.parse import unquote

import PySide6
import pytest

from acousticurve import cli
from acousticurve.assistant import server
from acousticurve.fancontrol import watchdog

PACKAGING = Path(__file__).parents[1] / "packaging"
ENTRY = PACKAGING / "entry_window.py"
OUR_FILES = "https://github.com/acousticurve/acousticurve/blob/main/"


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


@pytest.mark.parametrize(
    ("given", "started", "code"),
    [
        (["--launch", "state.json", "1", "2"], "launch", 0),
        (["--watchdog", "state.json", "1", "2"], "main", 0),
        (["--other"], None, 2),
    ],
)
def test_the_safety_helpers_program(
    monkeypatch: pytest.MonkeyPatch, given: list[str], started: str | None, code: int
) -> None:
    seen: list[tuple[str, list[str]]] = []

    def note(name: str) -> None:
        def run(arguments: list[str]) -> int:
            seen.append((name, arguments))
            return 0

        monkeypatch.setattr(watchdog, name, run)

    note("launch")
    note("main")
    monkeypatch.setattr(sys, "argv", ["helper.exe", *given])
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(str(PACKAGING / "entry_helper.py"), run_name="__main__")
    assert ended.value.code == code
    assert seen == ([(started, given[1:])] if started else [])


def test_people_who_open_the_helper_hear_what_to_open_instead(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shown: list[str] = []
    monkeypatch.setattr(watchdog, "show_message", shown.append)
    monkeypatch.setattr(sys, "argv", ["internal-safety-helper.exe"])
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(str(PACKAGING / "entry_helper.py"), run_name="__main__")
    assert ended.value.code == 2
    (text,) = shown
    assert "AcoustiCurve.exe" in text


def test_only_the_window_has_a_name_that_invites_people_to_open_it() -> None:
    spec = (PACKAGING / "acousticurve.spec").read_text("utf-8")
    assert watchdog.HELPER == "internal-safety-helper"
    names = re.findall(r'^ {4}program\((?:"([^"]+)"|(HELPER_NAME))', spec, re.MULTILINE)
    assert names == [("AcoustiCurve", ""), ("internal-cli", ""), ("", "HELPER_NAME")]


@pytest.mark.parametrize(
    ("given", "started"), [(["mcp"], ("server", [])), (["self-check"], ("cli", None))]
)
def test_the_command_line_program_is_also_the_mcp_server(
    monkeypatch: pytest.MonkeyPatch,
    given: list[str],
    started: tuple[str, list[str] | None],
) -> None:
    seen: list[tuple[str, list[str] | None]] = []

    def note(name: str) -> Callable[..., int]:
        def run(arguments: list[str] | None = None) -> int:
            seen.append((name, arguments))
            return 0

        return run

    monkeypatch.setattr(server, "main", note("server"))
    monkeypatch.setattr(cli, "main", note("cli"))
    monkeypatch.setattr(sys, "argv", ["internal-cli.exe", *given])
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(str(PACKAGING / "entry_cli.py"), run_name="__main__")
    assert ended.value.code == 0 and seen == [started]


def test_the_package_has_the_licences(tmp_path: Path) -> None:
    finish(tmp_path)
    folder = tmp_path / "licences"
    assert "Version 3, 29 June 2007" in (folder / "GPL-3.0.txt").read_text("utf-8")
    assert "GNU LESSER" in (folder / "LGPL-3.0.txt").read_text("utf-8")
    notice = (folder / "NOTICE.txt").read_text("utf-8")
    assert f"PySide6-{PySide6.__version__}-src" in notice
    assert "{" not in notice
    libraries = {file.parent.name for file in folder.glob("libraries/*/*")}
    assert {"Python", "numpy", "scipy", "mcp"} <= libraries
    assert {"cryptography", "PyYAML"} <= libraries, "which only options of others need"
    assert "pytest" not in libraries


def test_every_library_brings_its_licence(tmp_path: Path) -> None:
    finish(tmp_path)
    folder = tmp_path / "licences" / "libraries"
    code = runpy.run_path(str(PACKAGING / "finish.py"))
    needed = {library.name for library in code["libraries"]("acousticurve", set())}
    # Those of Qt are apart from the others, as its licence asks for more.
    qt = {name for name in needed if name.lower().startswith(("pyside6", "shiboken6"))}
    without = {n for n in needed - qt if not [*(folder / n).rglob("*")]}
    assert needed - qt and not without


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
    assert "<title>FanControl settings that affect the test</title>" in page
    assert "<table>" in page
    assert not [entry for entry in (tmp_path / "docs").iterdir() if entry.is_dir()]
    for file in (tmp_path / "docs").iterdir():
        text = file.read_text("utf-8")
        assert "src=" not in text  # nothing to fetch
        assert "<p></p>" not in text  # where a picture was


class Page(HTMLParser):
    def __init__(self, file: Path) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.links: list[str] = []
        self.feed(file.read_text("utf-8"))

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name == "id" and value:
                self.ids.append(value)
            elif name == "href" and value:
                self.links.append(value)


def test_every_link_in_the_help_leads_somewhere(tmp_path: Path) -> None:
    finish(tmp_path)
    pages = {file.name: Page(file) for file in (tmp_path / "docs").iterdir()}
    dead: list[str] = []
    between = 0
    for name, page in pages.items():
        assert len(page.ids) == len(set(page.ids))
        for link in page.links:
            if link.startswith(OUR_FILES):
                inside = link.removeprefix(OUR_FILES).partition("#")[0]
                found = (PACKAGING.parent / unquote(inside)).is_file()
            elif link.startswith("https://"):
                continue  # somebody else's page
            else:
                file, _, heading = link.partition("#")
                other = pages.get(file or name)
                found = other is not None and (
                    not heading or unquote(heading) in other.ids
                )
                between += 1
            if not found:
                dead.append(f"{name}: {link}")
    assert not dead
    assert between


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
