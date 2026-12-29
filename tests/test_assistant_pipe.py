"""Both ends of the pipe. Whatever arrives there, the window goes on."""

import asyncio
import json
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtNetwork import QLocalSocket

from acousticurve.assistant import folder as places
from acousticurve.assistant import pipe
from acousticurve.assistant.client import NotOpenError, Window
from acousticurve.assistant.pipe import Pipe
from acousticurve.assistant.protocol import (
    CALL_LIMIT,
    Answer,
    Call,
    RefusedError,
    call_line,
    read_answer,
)

pytestmark = pytest.mark.usefixtures("application")


class FakeDesk:
    def __init__(self) -> None:
        self.calls: list[Call] = []
        self.here: dict[int, str] = {}
        self.found: Mapping[str, object] = {"text": "Hello"}
        self.fault: Exception | None = None

    def answer(self, call: Call) -> Mapping[str, object]:
        self.calls.append(call)
        if self.fault is not None:
            raise self.fault
        return self.found

    def arrived(self, connection: int, client: str) -> None:
        self.here[connection] = client

    def left(self, connection: int) -> None:
        self.here.pop(connection, None)


class Rig:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.desk = FakeDesk()
        self.now = 0.0
        self.pipe = Pipe(self.desk, folder, lambda: self.now)
        self.sockets: list[QLocalSocket] = []

    def connect(self) -> QLocalSocket:
        name = places.pipe_name(self.folder)
        assert name is not None
        socket = QLocalSocket()
        self.sockets.append(socket)
        socket.connectToServer(name)
        self.until(lambda: socket.state() == _CONNECTED)
        return socket

    def until(self, condition: Callable[[], bool]) -> None:
        deadline = time.monotonic() + 10
        while not condition():
            assert time.monotonic() < deadline, "it never happened"
            QCoreApplication.processEvents()
            time.sleep(0.001)

    def a_while(self) -> None:
        until = time.monotonic() + 0.3
        self.until(lambda: time.monotonic() > until)

    def answer(self, socket: QLocalSocket) -> Answer:
        self.until(socket.canReadLine)
        return read_answer(bytes(socket.readLine().data()))

    def in_thread[T](self, work: Callable[[], T]) -> T:
        """While the window's own thread goes on."""
        with ThreadPoolExecutor(1) as threads:
            working = threads.submit(work)
            self.until(working.done)
            return working.result()


_CONNECTED = QLocalSocket.LocalSocketState.ConnectedState
_GONE = QLocalSocket.LocalSocketState.UnconnectedState
STATUS = call_line(Call(1, "status", {}, "Some client"))


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    made = Rig(tmp_path)
    assert made.pipe.follow(True) == ""
    yield made
    made.pipe.close()


def test_a_call_gets_its_answer(rig: Rig) -> None:
    socket = rig.connect()
    socket.write(STATUS)
    assert rig.answer(socket) == Answer(1, {"text": "Hello"})
    assert rig.desk.calls == [Call(1, "status", {}, "Some client")]
    assert list(rig.desk.here.values()) == ["Some client"]
    socket.disconnectFromServer()
    rig.until(lambda: not rig.desk.here)


def test_a_refusal_arrives_with_its_reason(rig: Rig) -> None:
    rig.desk.fault = RefusedError("Not now,\nas a test is running.")
    socket = rig.connect()
    socket.write(STATUS)
    assert rig.answer(socket) == Answer(1, {}, "Not now, as a test is running.")


def test_a_fault_of_the_desk_does_not_reach_the_window(rig: Rig) -> None:
    rig.desk.fault = KeyError("secret detail")
    socket = rig.connect()
    socket.write(STATUS)
    why = rig.answer(socket).why
    assert "Something went wrong" in why and "secret" not in why
    rig.desk.fault = None
    socket.write(STATUS)
    assert rig.answer(socket).found


def test_faults_and_nonsense_do_not_fill_the_log(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    """And much of the one leaves room for the other."""
    for _ in range(30):
        socket = rig.connect()
        socket.write(b"{}\n")
        assert rig.answer(socket).why
    rig.desk.fault = KeyError("the fault")
    socket = rig.connect()
    for _ in range(30):
        socket.write(STATUS)
        assert rig.answer(socket).why
    faults = [r for r in caplog.records if r.exc_info]
    assert 0 < len(faults) <= 20
    assert 0 < len(caplog.records) - len(faults) <= 20


@pytest.mark.parametrize(
    "broken", [b"GET / HTTP/1.1\r\n", b"{}\n", b"[" * 5000 + b"\n", b"\x80\x04.\n"]
)
def test_who_sends_something_else_is_told_once_and_let_go(
    rig: Rig, broken: bytes
) -> None:
    other = rig.connect()
    socket = rig.connect()
    socket.write(broken + STATUS)
    assert rig.answer(socket).why
    rig.until(lambda: socket.state() == _GONE)
    assert rig.desk.calls == []
    other.write(STATUS)
    assert rig.answer(other).found, "the others stay connected"


def test_who_does_not_read_the_refusal_still_counts_and_is_cut_off(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def long(number: int, why: str) -> bytes:
        return b"x" * 5_000_000  # so that it does not fit into what Linux buffers

    monkeypatch.setattr(pipe, "refusal_line", long)
    server = vars(rig.pipe)["_server"]
    for _ in range(20):
        socket = rig.connect()
        socket.setReadBufferSize(1)
        socket.write(b"{}\n" + STATUS)
        rig.a_while()
        assert len(server.findChildren(QLocalSocket)) <= 8
    assert not rig.desk.calls and not rig.desk.here
    rig.now += 3
    rig.until(lambda: not server.findChildren(QLocalSocket))


def test_a_call_without_an_end_is_not_kept(rig: Rig) -> None:
    socket = rig.connect()
    socket.write(b"x" * (3 * CALL_LIMIT))
    rig.until(lambda: socket.state() == _GONE)
    assert rig.desk.calls == []


def test_a_flood_takes_a_few_calls_a_turn_and_the_others_get_theirs(rig: Rig) -> None:
    floods = [rig.connect() for _ in range(7)]
    other = rig.connect()
    rig.pipe.turn()
    vars(rig.pipe)["_timer"].stop()
    for flood in floods:
        flood.write(STATUS * 500)
    other.write(call_line(Call(9, "progress", {}, "Other")))
    rig.a_while()
    for turn in range(1, 4):
        rig.now += 0.05
        rig.pipe.turn()
        assert len(rig.desk.calls) == 4 * turn
        rig.a_while()
    assert "progress" in [call.ask for call in rig.desk.calls]


def test_answers_that_nobody_reads_stop_the_calls(rig: Rig) -> None:
    rig.desk.found = {"text": "x" * 500_000}
    socket = rig.connect()
    socket.setReadBufferSize(1)
    socket.write(STATUS * 100)
    rig.a_while()
    before = len(rig.desk.calls)
    assert before < 10
    rig.a_while()
    assert len(rig.desk.calls) == before
    rig.now += 31
    rig.until(lambda: not rig.desk.here)


def test_too_many_connections_let_the_idle_ones_go(rig: Rig) -> None:
    first = rig.connect()
    for _ in range(8):
        rig.now += 1
        rig.connect()
    rig.until(lambda: first.state() == _GONE)
    rig.a_while()
    assert [s.state() for s in rig.sockets[1:]] == [_CONNECTED] * 8


def test_with_the_setting_off_there_is_no_pipe(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    assert places.pipe_name(tmp_path) is None
    rig.pipe.follow(True)
    socket = rig.connect()
    rig.pipe.follow(False)
    rig.until(lambda: socket.state() == _GONE)
    assert places.pipe_name(tmp_path) is None and not rig.pipe.is_open
    rig.pipe.follow(True)
    assert places.pipe_name(tmp_path) is not None, "it can be turned on again"
    rig.pipe.close()


def test_the_name_is_new_each_time_and_nothing_else_is_taken_for_one(
    tmp_path: Path,
) -> None:
    names = {places.new_name() for _ in range(3)}
    assert len(names) == 3
    for name in names:
        places.leave_name(tmp_path, name)
        assert places.pipe_name(tmp_path) == name
    for wrong in (r"\\other-pc\pipe\acousticurve-1", "../x", 5, None):
        text = json.dumps({"pipe": wrong})
        (tmp_path / "assistant.json").write_text(text, encoding="utf-8")
        assert places.pipe_name(tmp_path) is None


def test_a_folder_that_cannot_be_written_is_told(tmp_path: Path) -> None:
    rig = Rig(tmp_path / "missing")
    assert rig.pipe.follow(True)
    assert not rig.pipe.is_open


# The server's end


def ask_twice(folder: Path, between: Callable[[], None] = lambda: None) -> object:
    async def ask() -> object:
        window = Window(folder)
        try:
            await window.ask("status", {}, "Some client")
            between()
            return await window.ask("progress", {}, "Some client")
        finally:
            window.close()

    return asyncio.run(ask())


def test_the_server_asks_over_one_connection(rig: Rig) -> None:
    assert rig.in_thread(lambda: ask_twice(rig.folder)) == {"text": "Hello"}
    assert [call.ask for call in rig.desk.calls] == ["status", "progress"]
    assert vars(rig.pipe)["_number"] == 1


def test_the_server_connects_again_after_it_was_let_go(rig: Rig) -> None:
    dropped = threading.Event()

    def drop() -> None:
        dropped.set()
        time.sleep(0.3)

    thread_result: list[object] = []
    thread = threading.Thread(
        target=lambda: thread_result.append(ask_twice(rig.folder, drop))
    )
    thread.start()
    rig.until(dropped.is_set)
    rig.pipe.follow(False)
    rig.pipe.follow(True)
    rig.until(lambda: not thread.is_alive())
    assert thread_result == [{"text": "Hello"}]


def test_the_server_says_when_no_window_waits(tmp_path: Path) -> None:
    def ask() -> object:
        return asyncio.run(Window(tmp_path).ask("status", {}, ""))

    with pytest.raises(NotOpenError):
        ask()
    # Left by a window that crashed.
    places.leave_name(tmp_path, places.new_name())
    with pytest.raises(NotOpenError):
        ask()


@pytest.mark.skipif(sys.platform != "win32", reason="that is how Windows does it")
def test_only_the_same_user_has_access(rig: Rig) -> None:
    """The access list of the pipe itself, as Windows tells it."""
    from pipe_access import owner_and_allowed

    name = places.pipe_name(rig.folder)
    assert name is not None
    me, allowed = owner_and_allowed(rf"\\.\pipe\{name}")
    assert allowed == [me]
