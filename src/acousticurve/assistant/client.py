"""The MCP server's end of the pipe to the window. Without Qt, which starts slowly."""

import asyncio
import sys
import tempfile
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path

from .folder import pipe_name
from .protocol import (
    ANSWER_LIMIT,
    Ask,
    Call,
    ProtocolError,
    RefusedError,
    call_line,
    read_answer,
)

_CONNECT_S = 5.0
_ANSWER_S = 10.0

type _Ends = tuple[asyncio.StreamReader, asyncio.StreamWriter]


class NotOpenError(Exception):
    """No window of AcoustiCurve waits for assistants."""


class Window:
    """One connection for all calls, one after another. It is made when it is needed,
    also again after the window was closed and opened."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._ends: _Ends | None = None
        self._number = 0
        self._one_at_a_time = asyncio.Lock()

    async def ask(
        self, what: Ask, given: Mapping[str, object], client: str
    ) -> Mapping[str, object]:
        """Raises NotOpenError, or RefusedError with a text for the assistant."""
        async with self._one_at_a_time:
            self._number += 1
            line = call_line(Call(self._number, what, given, client))
            known = self._ends is not None
            answer = await self._send(line)
            if not answer and known:
                # The window has let go of an idle connection, or was opened anew.
                answer = await self._send(line)
            if not answer:
                raise NotOpenError
            try:
                read = read_answer(answer)
            except ProtocolError as error:
                self.close()
                raise RefusedError(str(error)) from error
        if read.why:
            raise RefusedError(read.why)
        if read.number != self._number:
            self.close()
            raise RefusedError("AcoustiCurve gave the answer to another call.")
        return read.found

    def close(self) -> None:
        ends, self._ends = self._ends, None
        if ends is not None:
            ends[1].close()

    async def hang_up(self) -> None:
        """At the end, with time for the connection to close."""
        ends = self._ends
        self.close()
        if ends is not None:
            with suppress(OSError):
                await ends[1].wait_closed()

    async def _send(self, line: bytes) -> bytes:
        """The answer, or nothing if the window has hung up."""
        done = False
        try:
            if self._ends is None:
                self._ends = await self._connect()
            reader, writer = self._ends
            async with asyncio.timeout(_ANSWER_S):
                writer.write(line)
                await writer.drain()
                answer = await reader.readline()
            done = answer.endswith(b"\n")
            return answer if done else b""
        except TimeoutError as error:
            raise RefusedError(
                "The window of AcoustiCurve does not answer. If a test is running, the "
                "person should look at the window."
            ) from error
        except ValueError as error:  # longer than any answer
            raise RefusedError(str(error)) from error
        except OSError:
            return b""
        finally:
            if not done:
                # Also after a cancelled call, whose answer would else be taken for
                # that to the next one.
                self.close()

    async def _connect(self) -> _Ends:
        name = pipe_name(self._folder)
        if name is None:
            raise NotOpenError
        try:
            async with asyncio.timeout(_CONNECT_S):
                return await _open(name)
        except OSError as error:
            raise NotOpenError from error


if sys.platform == "win32":

    async def _open(name: str) -> _Ends:
        loop = asyncio.get_running_loop()
        assert isinstance(loop, asyncio.ProactorEventLoop)
        reader = asyncio.StreamReader(limit=ANSWER_LIMIT + 1)
        protocol = asyncio.StreamReaderProtocol(reader)
        transport, _ = await loop.create_pipe_connection(
            lambda: protocol, rf"\\.\pipe\{name}"
        )
        return reader, asyncio.StreamWriter(transport, protocol, reader, loop)

else:

    async def _open(name: str) -> _Ends:
        """Only for tests: Qt has a socket there, in the folder for temporary files."""
        place = Path(tempfile.gettempdir()) / name
        return await asyncio.open_unix_connection(place, limit=ANSWER_LIMIT + 1)
