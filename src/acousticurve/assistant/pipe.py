"""The window's end of the pipe to the MCP server.

It runs on the window's own thread, which also draws a test. So an assistant that floods
it, hangs or never reads its answers may only slow itself: a few calls are taken with
each turn of a timer, one at a time from each connection, and the rest waits on the
other side, because Qt reads no more than one call ahead.

Who can connect: programs of the same Windows user on this PC. UserAccessOption gives
the pipe an access list with only that user in it, while without it any user could read.
Qt sets PIPE_REJECT_REMOTE_CLIENTS itself (read in the source of Qt 6.12.1). It does not
claim the name for itself, so the name is random; see folder.new_name.
"""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QObject, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from .folder import forget_name, leave_name, new_name
from .protocol import (
    CALL_LIMIT,
    Call,
    ProtocolError,
    RefusedError,
    answer_line,
    plain,
    read_call,
    refusal_line,
)

_EVERY_MS = 50
_CALLS_A_TURN = 4
_MOST_CONNECTIONS = 8
"""Each assistant that runs has one of its own, also one that does nothing."""
_PATIENCE_S = 30.0
"""For an answer that nobody reads."""
_GOODBYE_S = 2.0
"""For reading why it was let go."""
_MOST_WARNINGS = 20
"""And as many faults, so that nonsense from outside does not hide those."""
_CLOSED = QLocalSocket.LocalSocketState.UnconnectedState
_FAULT = "Something went wrong in AcoustiCurve. Its log has the details."

_logger = logging.getLogger(__name__)


class Answers(Protocol):
    """The desk, as far as the pipe knows it."""

    def answer(self, call: Call) -> Mapping[str, object]: ...
    def arrived(self, connection: int, client: str) -> None: ...
    def left(self, connection: int) -> None: ...


@dataclass
class _Connection:
    socket: QLocalSocket
    last_call: float
    client: str | None = None
    let_go_at: float | None = None
    """It has got its last answer, and counts until it is closed: otherwise there could
    be any number of those that do not read it."""


class Pipe(QObject):
    def __init__(
        self,
        desk: Answers,
        folder: Path,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """folder: where the MCP server finds the name."""
        super().__init__()
        self._desk = desk
        self._folder = folder
        self._clock = clock
        self._server: QLocalServer | None = None
        self._connections: dict[int, _Connection] = {}
        self._number = 0
        self._warnings = 0
        self._faults = 0
        self._timer = QTimer(self)
        self._timer.setInterval(_EVERY_MS)
        self._timer.timeout.connect(self.turn)

    @property
    def is_open(self) -> bool:
        return self._server is not None

    def follow(self, allowed: bool) -> str:
        """Open or close it, as the setting says. Returns why it cannot be opened."""
        if not allowed:
            self.close()
            return ""
        if self._server is not None:
            return ""
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        server.setMaxPendingConnections(_MOST_CONNECTIONS)
        name = new_name()
        if not server.listen(name):
            why = server.errorString()
            server.deleteLater()
            _logger.warning("Assistants cannot connect: %s", why)
            return why
        server.newConnection.connect(self._welcome)
        self._server = server
        try:
            leave_name(self._folder, name)
        except OSError as error:
            _logger.warning("Assistants cannot find the pipe: %s", error)
            self.close()
            return str(error)
        self._timer.start()
        return ""

    def close(self) -> None:
        self._timer.stop()
        if self._server is None:
            return
        forget_name(self._folder)
        self._server.close()
        for number in list(self._connections):
            self._drop(number)
        self._server.deleteLater()
        self._server = None

    def turn(self) -> None:
        """Take in a few calls. The timer does this about 20 times a second."""
        now, taken = self._clock(), 0
        # Whoever has waited longest is first, so that a flood does not keep the others
        # waiting.
        waiting = sorted(self._connections.items(), key=lambda one: one[1].last_call)
        for number, connection in waiting:
            socket = connection.socket
            if connection.let_go_at is not None:
                if socket.state() == _CLOSED or now - connection.let_go_at > _GOODBYE_S:
                    self._drop(number)
            elif socket.state() != QLocalSocket.LocalSocketState.ConnectedState:
                # What it still wanted, nobody waits for any more.
                self._drop(number)
            elif socket.bytesToWrite():
                if now - connection.last_call > _PATIENCE_S:
                    self._warn("An assistant does not read its answers")
                    self._drop(number)
            elif socket.canReadLine():
                if taken < _CALLS_A_TURN:
                    taken += 1
                    connection.last_call = now
                    self._take(number, connection)
            elif socket.bytesAvailable() >= CALL_LIMIT:
                self._warn("An assistant sent a call without an end")
                self._drop(number)

    def _welcome(self) -> None:
        while self._server is not None and self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            # Qt stops reading there, and the sender has to wait.
            socket.setReadBufferSize(CALL_LIMIT)
            if len(self._connections) >= _MOST_CONNECTIONS:
                # Who is idle connects again when it needs something.
                self._drop(min(self._connections, key=self._how_needed))
            self._number += 1
            self._connections[self._number] = _Connection(socket, self._clock())

    def _how_needed(self, number: int) -> tuple[bool, float]:
        connection = self._connections[number]
        return connection.let_go_at is None, connection.last_call

    def _take(self, number: int, connection: _Connection) -> None:
        line = bytes(connection.socket.readLine(CALL_LIMIT + 1).data())
        try:
            call = read_call(line)
        except ProtocolError as error:
            self._warn(f"An assistant sent something else than a call: {error}")
            connection.socket.write(refusal_line(0, str(error)))
            connection.let_go_at = self._clock()
            self._desk.left(number)
            connection.socket.disconnectFromServer()  # once that has gone out
            return
        if connection.client != call.client:
            connection.client = call.client
            self._desk.arrived(number, call.client)
        try:
            answer = answer_line(call.number, self._desk.answer(call))
        except RefusedError as error:
            answer = refusal_line(call.number, str(plain(str(error))))
        except Exception:
            # Whatever it is, the window and a running test go on.
            self._faults += 1
            if self._faults <= _MOST_WARNINGS:
                _logger.exception("A call of an assistant failed: %s", call.ask)
            answer = refusal_line(call.number, _FAULT)
        connection.socket.write(answer)

    def _drop(self, number: int) -> None:
        connection = self._connections.pop(number)
        if connection.let_go_at is None:
            self._desk.left(number)
        socket = connection.socket
        if socket.state() == _CLOSED:
            socket.deleteLater()
            return
        socket.disconnected.connect(socket.deleteLater)
        socket.abort()

    def _warn(self, text: str) -> None:
        """Not again and again, as the log is there for other faults too."""
        self._warnings += 1
        if self._warnings <= _MOST_WARNINGS:
            _logger.warning("%s", text)
