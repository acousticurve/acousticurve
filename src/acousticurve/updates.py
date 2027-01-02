"""Looks on GitHub for a newer version, if people have allowed it or ask for it."""

import json
import logging
import re
import socket
import threading
import urllib.request
from collections.abc import Callable
from concurrent.futures import Future, wait
from contextlib import suppress
from dataclasses import dataclass
from http.client import HTTPException, HTTPMessage, HTTPResponse, HTTPSConnection
from importlib.metadata import version as version_of
from time import monotonic
from typing import IO, Protocol, override
from urllib.error import HTTPError, URLError

LIST = "https://api.github.com/repos/acousticurve/acousticurve/releases?per_page=10"
"""Not "latest", which leaves out the pre-releases."""
MOST_BYTES = 2_000_000
_GITHUB = "https://api.github.com/"
_PAGE = "https://github.com/acousticurve/acousticurve/releases/tag/"
_SILENCE_S = 10.0
_LONGEST_S = 15.0
_LOOKS_EVERY_S = 0.1
_NOT_REACHED = "GitHub could not be reached. Check your internet connection."
_logger = logging.getLogger(__name__)
_TAG = re.compile(r"v(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})")


class UpdateError(Exception):
    """Nobody knows whether there is a newer version. The text says why, for people."""


@dataclass(frozen=True)
class Release:
    version: str
    """Such as 0.1.3."""
    url: str
    """Its page on GitHub, which says what is new."""


def look_for_update(ended: threading.Event) -> Release | None:
    """One that is newer than this copy. Takes up to 15 seconds, or until it is told
    to end. Raises UpdateError."""
    return newest_release(version_of("acousticurve"), lambda: _ask(ended))


def newest_release(current: str, ask: Callable[[], bytes]) -> Release | None:
    """If it is newer than the current version. What GitHub answers is not trusted:
    nothing of it is used but the number, and the address is our own."""
    try:
        listed: object = json.loads(ask())
    except (RecursionError, ValueError) as error:
        raise UpdateError("GitHub gave an answer that makes no sense.") from error
    if not isinstance(listed, list):
        raise UpdateError("GitHub gave an answer that makes no sense.")
    entries: list[object] = listed
    found = [tag for entry in entries if (tag := _tag(entry)) is not None]
    if not found:
        raise UpdateError("GitHub shows no release of AcoustiCurve.")
    newest = max(found, key=_numbers)
    if _numbers(newest) <= _numbers(f"v{current}"):
        return None
    return Release(newest.removeprefix("v"), f"{_PAGE}{newest}")


def is_page(url: str) -> bool:
    """Whether it is the page of a release, and not only begins like one."""
    return url.startswith(_PAGE) and _TAG.fullmatch(url.removeprefix(_PAGE)) is not None


def is_newer(version: str, current: str) -> bool:
    return _numbers(f"v{version}") > _numbers(f"v{current}")


def _tag(entry: object) -> str | None:
    if not isinstance(entry, dict):
        return None
    release: dict[object, object] = entry
    tag = release.get("tag_name")
    if not isinstance(tag, str) or not _TAG.fullmatch(tag):
        return None
    ours = release.get("html_url") == f"{_PAGE}{tag}" and not release.get("draft")
    return tag if ours else None


def _numbers(tag: str) -> tuple[int, ...]:
    """Empty for a copy that is no release, for which every release is newer."""
    match = _TAG.fullmatch(tag)
    return () if match is None else tuple(int(number) for number in match.groups())


class OnlyGitHub(urllib.request.HTTPRedirectHandler):
    """GitHub sends people on when a project gets another name."""

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not newurl.startswith(_GITHUB):
            raise URLError("led away from GitHub")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _Response(Protocol):
    def read1(self, size: int = ..., /) -> bytes: ...
    def close(self) -> None: ...


class _Line:
    """The connection to GitHub. Any thread can end it, also while another one waits
    for an answer."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._socket: socket.socket | None = None
        self._ended = False

    def opened(self, connected: socket.socket) -> None:
        with self._lock:
            self._socket = connected
            self._end_if_told()

    def end(self) -> None:
        with self._lock:
            self._ended = True
            self._end_if_told()

    def _end_if_told(self) -> None:
        if self._ended and self._socket is not None:
            with suppress(OSError):  # it has ended by itself
                # Not that of a TLS socket, which would go on without encryption.
                socket.socket.shutdown(self._socket, socket.SHUT_RDWR)


class _Https(urllib.request.HTTPSHandler):
    def __init__(self, line: _Line) -> None:
        super().__init__()
        self._line = line

    @override
    def https_open(self, req: urllib.request.Request) -> HTTPResponse:
        line = self._line

        class Connection(HTTPSConnection):
            @override
            def connect(self) -> None:
                super().connect()
                line.opened(self.sock)

        return self.do_open(Connection, req)


def _open(request: urllib.request.Request, timeout: float, line: _Line) -> _Response:
    response: _Response = urllib.request.build_opener(OnlyGitHub(), _Https(line)).open(
        request, timeout=timeout
    )
    return response


def _ask(ended: threading.Event) -> bytes:
    """On a thread of its own, as nothing can end the search for GitHub's address."""
    line, answer = _Line(), Future[bytes]()

    def fetch() -> None:
        try:
            answer.set_result(_fetch(line))
        except (OSError, HTTPException, ValueError) as error:
            answer.set_exception(error)
        except Exception as error:
            _logger.exception("unexpected failure")
            answer.set_exception(error)

    threading.Thread(target=fetch, name="github", daemon=True).start()
    until = monotonic() + _LONGEST_S
    while not wait([answer], _LOOKS_EVERY_S).done:
        if ended.is_set() or monotonic() > until:
            line.end()
            raise UpdateError(_NOT_REACHED)
    try:
        return answer.result()
    except HTTPError as error:
        with error:
            raise UpdateError(_refusal(error)) from error
    except (OSError, HTTPException, ValueError) as error:
        raise UpdateError(_NOT_REACHED) from error


def _fetch(line: _Line) -> bytes:
    """Sends what every website gets, and that it is this app. Nothing about the PC."""
    request = urllib.request.Request(
        LIST,
        headers={"User-Agent": "AcoustiCurve", "Accept": "application/vnd.github+json"},
    )
    answer = bytearray()
    response = _open(request, _SILENCE_S, line)
    try:
        while part := response.read1(65536):
            answer += part
            if len(answer) > MOST_BYTES:
                raise ValueError("too much")
    finally:
        response.close()
    return bytes(answer)


def _refusal(error: HTTPError) -> str:
    """GitHub counts the requests of each IP address, which several people may share."""
    used_up = error.headers.get("x-ratelimit-remaining") == "0"
    waits = used_up or error.headers.get("Retry-After") is not None
    if error.code == 429 or (error.code == 403 and waits):
        return (
            "GitHub got too many requests from your IP address. Try again in an hour."
        )
    return f"GitHub answered with error {error.code}. Try again later."
