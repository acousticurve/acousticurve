"""The MCP server as an assistant sees it, with the SDK's own client.

Every test runs with the newest protocol and with an older one.
"""

import asyncio
import subprocess
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

import pytest
from assistants import accept, number_of_request
from demo_states import session_in, until
from mcp import Client, StdioServerParameters
from mcp_types import CallToolResult, Implementation, TextContent
from PySide6.QtCore import QCoreApplication

from acousticurve.assistant import server
from acousticurve.assistant.folder import HOW_TO_ALLOW
from acousticurve.assistant.pipe import Pipe
from acousticurve.assistant.server import make_server
from acousticurve.settings import Settings, save_settings
from acousticurve.ui.session import Session

pytestmark = pytest.mark.usefixtures("application")

type Mode = Literal["2026-07-28", "legacy"]
type Talk[T] = Callable[[Client], Awaitable[T]]

MODES: tuple[Mode, ...] = ("2026-07-28", "legacy")
READING = {
    "get_status",
    "list_fans",
    "list_temperatures",
    "list_results",
    "get_sound_result",
    "get_cooling_result",
    "get_curves",
    "get_test_progress",
    "read_guide",
}
ASKING = {
    "request_sound_test",
    "request_cooling_test",
    "request_save_curves",
    "request_switch_config",
}
AT_ONCE = {"open_acousticurve", "withdraw_request", "stop_test"}
GIVEN: Mapping[str, dict[str, object]] = {
    "read_guide": {"name": "fix-setup"},
    "request_sound_test": {"fans": ["demo/rear"]},
    "request_cooling_test": {"kind": "quick", "fans": ["demo/rear"]},
    "request_save_curves": {"option": "balanced"},
    "request_switch_config": {"to": "own"},
}


class Rig:
    """The window's thread is that of the test, and the assistant has its own."""

    def __init__(self, folder: Path, mode: Mode) -> None:
        self.folder = folder
        self.mode: Mode = mode
        self.started: list[Path] = []
        self.session: Session | None = None
        self.pipe: Pipe | None = None

    def open(self, state: str) -> Session:
        session = session_in(state, self.folder)
        session.choose_assistants(True)
        self.session, self.pipe = session, Pipe(session.desk, self.folder)
        assert self.pipe.follow(True) == ""
        return session

    def close(self) -> None:
        if self.pipe is not None:
            self.pipe.close()
        if self.session is not None:
            self.session.close()

    def talk[T](self, work: Talk[T], meanwhile: Callable[[], object] = bool) -> T:
        """meanwhile: called again and again in the window's thread."""

        async def run() -> T:
            server = make_server(self.folder, self.started.append)
            who = Implementation(name="some-client", title="Some client", version="1")
            async with Client(server, mode=self.mode, client_info=who) as client:
                return await work(client)

        with ThreadPoolExecutor(1) as threads:
            working = threads.submit(lambda: asyncio.run(run()))
            deadline = time.monotonic() + 60
            while not working.done():
                assert time.monotonic() < deadline, "the assistant got no answer"
                if self.session is not None:
                    self.session.pump()
                QCoreApplication.processEvents()
                meanwhile()
                time.sleep(0.005)
            return working.result()

    def call(
        self,
        tool: str,
        given: dict[str, object],
        meanwhile: Callable[[], object] = bool,
    ) -> CallToolResult:
        return self.talk(lambda client: client.call_tool(tool, given), meanwhile)

    def found(self, tool: str, **given: object) -> dict[str, object]:
        result = self.call(tool, given)
        assert not result.is_error, text_of(result)
        assert isinstance(result.structured_content, dict)
        return result.structured_content

    def refused(self, tool: str, **given: object) -> str:
        result = self.call(tool, given)
        assert result.is_error
        return text_of(result)


def text_of(result: CallToolResult) -> str:
    (content,) = result.content
    assert isinstance(content, TextContent)
    return content.text


@pytest.fixture(params=MODES)
def rig(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[Rig]:
    made = Rig(tmp_path, request.param)
    yield made
    made.close()


def test_the_tools_and_what_they_say_of_themselves(rig: Rig) -> None:
    listed = rig.talk(lambda client: client.list_tools()).tools
    tools = {tool.name: tool for tool in listed}
    assert {*tools} == READING | ASKING | AT_ONCE
    for name, tool in tools.items():
        assert tool.description and tool.title and tool.annotations is not None
        assert tool.annotations.read_only_hint is (name in READING)
        assert tool.annotations.open_world_hint is False
    hints = {name: tools[name].annotations for name in ASKING | AT_ONCE}
    assert all(h is not None and h.destructive_hint is False for h in hints.values())


def test_with_the_setting_off_every_tool_says_how_to_turn_it_on(rig: Rig) -> None:
    async def all_of_them(client: Client) -> list[CallToolResult]:
        return [
            await client.call_tool(name, GIVEN.get(name, {}))
            for name in sorted(READING | ASKING | AT_ONCE)
        ]

    for result in rig.talk(all_of_them):
        assert result.is_error and text_of(result).endswith(HOW_TO_ALLOW)
    assert rig.started == [], "and it opens no window"


def test_with_the_window_closed_saved_results_can_be_read(rig: Rig) -> None:
    session = rig.open("results")
    names = [fan.name for fan in session.found.fans] if session.found else []
    rig.close()
    status = rig.found("get_status")
    assert status["window_open"] is False and "open_acousticurve" in str(status["text"])
    assert status["results"] == rig.found("list_results")["results"] != []
    assert rig.found("get_sound_result")["fans"]
    fans = rig.found("list_fans")["fans"]
    assert isinstance(fans, list) and {f["name"] for f in fans} <= {*names}
    for tool in ("get_curves", "stop_test", "withdraw_request", *ASKING):
        assert "open_acousticurve" in rig.refused(tool, **GIVEN.get(tool, {}))


def test_the_window_answers(rig: Rig) -> None:
    session = rig.open("fans")
    status = rig.found("get_status")
    assert status["window_open"] is True
    assert "water-cooled" in str(status["open_questions"])
    fans = rig.found("list_fans")["fans"]
    assert session.found is not None and isinstance(fans, list)
    assert [f["id"] for f in fans] == [f.identifier for f in session.found.fans]
    assert rig.found("list_temperatures")["temperatures"]


def test_a_request_shows_in_the_window_with_the_name_of_the_assistant(rig: Rig) -> None:
    session = rig.open("before")
    rig.found("request_sound_test", fans=["demo/rear"])
    assert '"Some client"' in session.desk.shown().line
    assert not session.testing
    assert "still open" in rig.refused("request_sound_test", fans=["demo/rear"])
    rig.found("withdraw_request")
    assert session.desk.shown().request is None


def test_waiting_ends_when_the_person_decides(rig: Rig) -> None:
    session = rig.open("before")
    rig.found("request_sound_test", fans=["demo/rear"])
    begin = time.monotonic()

    def decline() -> None:
        shown = session.desk.shown().request is not None
        if shown and time.monotonic() > begin + 1.5:
            session.desk.decline(number_of_request(session))

    result = rig.call("get_test_progress", {"wait_seconds": 45}, decline)
    assert time.monotonic() < begin + 20
    assert result.structured_content is not None
    assert result.structured_content["request"]["state"] == "declined"


def test_a_test_that_a_person_started_can_be_followed_and_stopped(rig: Rig) -> None:
    session = rig.open("before")
    rig.found("request_sound_test", fans=["demo/rear"])
    accept(session)
    assert rig.found("get_test_progress")["test_running"] == "sound test"
    rig.found("stop_test")
    until(session, lambda: not session.testing)


@pytest.mark.parametrize("wait", [-1, 46, 3600])
def test_nobody_can_wait_for_long(rig: Rig, wait: int) -> None:
    rig.open("before")
    assert "wait_seconds" in rig.refused("get_test_progress", wait_seconds=wait)


def test_wrong_arguments_are_refused_with_a_reason(rig: Rig) -> None:
    rig.open("before")
    assert rig.refused("request_sound_test", fans=["demo/none"])
    assert "fans" in rig.refused("request_sound_test", fans=[])
    assert "option" in rig.refused("request_save_curves", option="silent")
    assert "no saved result" in rig.refused("get_sound_result", name="../settings")


def test_opening_the_window(rig: Rig) -> None:
    save_settings(Settings(assistants=True), rig.folder / "settings.json")

    def as_a_person_would_see() -> None:
        if rig.started and rig.session is None:
            rig.open("start")

    result = rig.call("open_acousticurve", {}, as_a_person_would_see)
    assert result.structured_content is not None
    assert result.structured_content["window_open"] is True
    assert rig.started == [rig.folder]
    rig.found("open_acousticurve")
    assert rig.started == [rig.folder], "it is open already"


def test_the_window_is_started_only_once(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It may be open without a pipe, or slow. Each call would open another one."""
    monkeypatch.setattr(server, "_OPENS_WITHIN_S", 0.2)
    monkeypatch.setattr(server, "_LOOK_EVERY_S", 0.05)
    save_settings(Settings(assistants=True), rig.folder / "settings.json")

    async def open_it(client: Client) -> list[CallToolResult]:
        together = [client.call_tool("open_acousticurve", {}) for _ in range(2)]
        first = await asyncio.gather(*together)
        return [*first, await client.call_tool("open_acousticurve", {})]

    for result in rig.talk(open_it):
        assert result.is_error
        assert "only once" in text_of(result) and "Settings" in text_of(result)
    assert rig.started == [rig.folder]


def test_a_start_that_failed_can_be_tried_again_and_tells_no_path(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    save_settings(Settings(assistants=True), rig.folder / "settings.json")
    tried: list[Path] = []

    def fail(folder: Path) -> None:
        tried.append(folder)
        raise FileNotFoundError(2, "No such file", str(folder / "AcoustiCurve.exe"))

    async def run() -> list[CallToolResult]:
        async with Client(make_server(rig.folder, fail), mode=rig.mode) as client:
            return [await client.call_tool("open_acousticurve", {}) for _ in range(2)]

    for result in asyncio.run(run()):
        assert result.is_error and "No such file" in text_of(result)
        assert str(rig.folder) not in text_of(result)
    assert len(tried) == 2
    assert str(rig.folder) in caplog.text


def test_as_a_program_over_stdin_and_stdout(rig: Rig) -> None:
    session = rig.open("results")
    command = StdioServerParameters(
        command=sys.executable,
        args=["-m", "acousticurve.assistant", "--data", str(rig.folder)],
        # The client passes on little, and the pipe is a file in that folder here.
        env={"TMPDIR": tempfile.gettempdir()},
    )

    async def look(client: Client) -> tuple[CallToolResult, CallToolResult]:
        return (
            await client.call_tool("get_status", {}),
            await client.call_tool("get_sound_result", {}),
        )

    async def over_there(_: Client) -> tuple[CallToolResult, CallToolResult]:
        async with Client(command, mode=rig.mode) as client:
            return await look(client)

    status, result = rig.talk(over_there)
    assert status.structured_content is not None
    assert status.structured_content["window_open"] is True
    assert result.structured_content is not None
    assert result.structured_content["title"] == session.results_page().title


def test_nothing_large_is_imported_for_a_session_that_is_not_about_fans() -> None:
    look = (
        "import sys, acousticurve.assistant.server; "
        "print([m for m in ('numpy', 'scipy', 'PySide6', 'clr') if m in sys.modules])"
    )
    said = subprocess.run(
        [sys.executable, "-c", look], check=True, capture_output=True, text=True
    )
    assert said.stdout.strip() == "[]"
