"""Looking on GitHub for a newer version. No test goes online."""

import io
import json
import socket
import threading
import time
import urllib.request
from collections.abc import Iterator, Mapping
from contextlib import suppress
from http.client import HTTPException, HTTPMessage, HTTPSConnection
from urllib.error import HTTPError, URLError

import pytest

from acousticurve import updates
from acousticurve.updates import Release, UpdateError, newest_release

PAGE = "https://github.com/acousticurve/acousticurve/releases/tag/"


def release(version: str, **more: object) -> dict[str, object]:
    url = f"{PAGE}v{version}"
    return {"tag_name": f"v{version}", "html_url": url, "draft": False, **more}


def answers(*releases: object) -> bytes:
    return json.dumps(releases).encode()


def look(answer: bytes, current: str = "0.1.2") -> Release | None:
    return newest_release(current, lambda: answer)


def test_a_newer_version_is_found_whatever_the_order() -> None:
    found = look(answers(release("0.1.3"), release("0.1.10"), release("0.1.9")))
    assert found == Release("0.1.10", f"{PAGE}v0.1.10")


def test_testers_also_hear_about_test_versions() -> None:
    """All of them are such, so far."""
    assert look(answers(release("0.2.0", prerelease=True))) is not None


@pytest.mark.parametrize("version", ["0.1.2", "0.1.1", "0.0.9"])
def test_nothing_is_said_without_a_newer_one(version: str) -> None:
    assert look(answers(release(version))) is None


@pytest.mark.parametrize(
    "other",
    [
        release("9.0.0", draft=True),
        release("9.0.0", html_url="https://example.com/v9.0.0"),
        release("9.0.0", html_url=f"{PAGE}v9.0.0/../../../../else"),
        release("9.0.0", tag_name="v9"),
        release("9.0.0", tag_name="9.0.0"),
        release("9.0.0", tag_name="v9.0.0-rc1"),
        release("9.0.0", tag_name="v9.0.٣"),
        release("9.0.0", tag_name=9),
        {},
        None,
        "v9.0.0",
    ],
)
def test_what_is_no_release_of_ours_is_passed_over(other: object) -> None:
    found = look(answers(other, release("0.1.3")))
    assert found is not None and found.version == "0.1.3"


@pytest.mark.parametrize(
    "answer",
    [
        answers(),
        answers(release("0.1.3", html_url="https://github.com/a/new-name/v0.1.3")),
        answers(release("0.1.3", draft=True), None),
    ],
)
def test_a_list_without_a_release_of_ours_is_an_error(answer: bytes) -> None:
    """Else the app would say for ever that it is the newest version, if the project
    got another name."""
    with pytest.raises(UpdateError, match="no release of AcoustiCurve"):
        look(answer)


@pytest.mark.parametrize(
    "answer", [b"", b"<html>", b"{}", b"[" * 100_000, b"\xff\xfe", b"null"]
)
def test_an_answer_that_is_no_list_is_an_error(answer: bytes) -> None:
    with pytest.raises(UpdateError, match="GitHub"):
        look(answer)


class _Answer(io.BytesIO):
    status = 200


class _Opener:
    def __init__(self, given: bytes | Exception) -> None:
        self.given = given
        self.asked: list[urllib.request.Request] = []

    def open(
        self, request: urllib.request.Request, timeout: float, line: object
    ) -> _Answer:
        self.asked.append(request)
        assert 0 < timeout <= 15
        if isinstance(self.given, Exception):
            raise self.given
        return _Answer(self.given)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Iterator[socket.socket]:
    """The other end of the connection that a look opens."""
    near, far = socket.socketpair()

    def connect(self: HTTPSConnection) -> None:
        self.sock = near

    monkeypatch.setattr(HTTPSConnection, "connect", connect)
    monkeypatch.setattr(urllib.request, "getproxies", dict)
    near.settimeout(5)
    far.settimeout(5)
    with near, far:
        yield far


def trickles(far: socket.socket, begin: bytes) -> threading.Thread:
    """Sends a little for five seconds, unless the connection ends before."""

    def send() -> None:
        with suppress(OSError):
            far.sendall(begin)
            for _ in range(500):
                far.sendall(b"x")
                time.sleep(0.01)
            far.shutdown(socket.SHUT_RDWR)

    sending = threading.Thread(target=send)
    sending.start()
    return sending


def opens(monkeypatch: pytest.MonkeyPatch, given: bytes | Exception) -> _Opener:
    opener = _Opener(given)
    monkeypatch.setattr(updates, "_open", opener.open)
    return opener


def test_github_learns_nothing_about_the_pc(monkeypatch: pytest.MonkeyPatch) -> None:
    opener = opens(monkeypatch, answers(release("999.0.0")))
    found = updates.look_for_update(threading.Event())
    assert found is not None and found.version == "999.0.0"
    (request,) = opener.asked
    assert request.full_url.startswith(
        "https://api.github.com/repos/acousticurve/acousticurve/releases"
    )
    assert request.data is None
    sent: Mapping[str, str] = dict(request.header_items())
    assert sent == {
        "User-agent": "AcoustiCurve",
        "Accept": "application/vnd.github+json",
    }


@pytest.mark.parametrize(
    "trouble",
    [URLError("no network"), TimeoutError(), HTTPException("cut"), ValueError("odd")],
)
def test_no_network_is_said_in_plain_words(
    monkeypatch: pytest.MonkeyPatch, trouble: Exception
) -> None:
    opens(monkeypatch, trouble)
    with pytest.raises(UpdateError, match="internet connection"):
        updates.look_for_update(threading.Event())


@pytest.mark.parametrize(
    ("code", "headers", "said"),
    [
        (429, {}, "too many requests"),
        (403, {"x-ratelimit-remaining": "0"}, "too many requests"),
        (403, {"Retry-After": "60"}, "too many requests"),
        (403, {"x-ratelimit-remaining": "12"}, "error 403"),
        (403, {}, "error 403"),
        (404, {}, "error 404"),
        (502, {}, "error 502"),
    ],
)
def test_a_refusal_is_not_taken_for_a_missing_network(
    monkeypatch: pytest.MonkeyPatch, code: int, headers: dict[str, str], said: str
) -> None:
    sent = HTTPMessage()
    for name, value in headers.items():
        sent[name] = value
    opens(monkeypatch, HTTPError(updates.LIST, code, "", sent, io.BytesIO()))
    with pytest.raises(UpdateError, match=said) as caught:
        updates.look_for_update(threading.Event())
    assert "internet connection" not in str(caught.value)


def test_an_endless_answer_is_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    opens(monkeypatch, b" " * (updates.MOST_BYTES + 1))
    with pytest.raises(UpdateError):
        updates.look_for_update(threading.Event())


HEADERS = b"HTTP/1.1 200 OK\r\nX-Slow: "
BODY = b"HTTP/1.1 200 OK\r\n\r\n"


@pytest.mark.parametrize("begin", [b"", HEADERS, BODY])
def test_an_answer_that_only_trickles_in_ends(
    monkeypatch: pytest.MonkeyPatch, github: socket.socket, begin: bytes
) -> None:
    monkeypatch.setattr(updates, "_LONGEST_S", 0.3)
    sending, began = trickles(github, begin), time.monotonic()
    with pytest.raises(UpdateError, match="internet connection"):
        updates.look_for_update(threading.Event())
    sending.join()
    assert time.monotonic() - began < 3, "the connection ended too"


def test_a_look_can_be_ended(github: socket.socket) -> None:
    """A test begins, which wants the PC for itself."""
    ended, began = threading.Event(), time.monotonic()
    threading.Timer(0.2, ended.set).start()
    sending = trickles(github, HEADERS)
    with pytest.raises(UpdateError):
        updates.look_for_update(ended)
    sending.join()
    assert time.monotonic() - began < 3


def test_a_connection_that_comes_too_late_is_closed_at_once(
    monkeypatch: pytest.MonkeyPatch, github: socket.socket
) -> None:
    connects, connect = threading.Event(), HTTPSConnection.connect

    def late(self: HTTPSConnection) -> None:
        connects.wait(5)
        connect(self)

    monkeypatch.setattr(HTTPSConnection, "connect", late)
    ended = threading.Event()
    ended.set()
    with pytest.raises(UpdateError):
        updates.look_for_update(ended)
    connects.set()
    assert github.recv(1) == b"", "nothing was asked"


def test_the_whole_answer_is_read(github: socket.socket) -> None:
    answer = answers(release("999.0.0"))
    length = f"Content-Length: {len(answer)}\r\n\r\n".encode()
    github.sendall(b"HTTP/1.1 200 OK\r\n" + length + answer)
    found = updates.look_for_update(threading.Event())
    assert found is not None and found.version == "999.0.0"
    assert github.recv(9) == b"GET /repo"


@pytest.mark.parametrize(
    ("to", "follows"),
    [
        ("https://api.github.com/repositories/1/releases", True),
        ("http://api.github.com/repositories/1/releases", False),
        ("https://example.com/releases", False),
        ("file:///C:/Windows/win.ini", False),
    ],
)
def test_it_is_only_led_to_github(to: str, follows: bool) -> None:
    asked = urllib.request.Request(updates.LIST)
    handler = updates.OnlyGitHub()
    if follows:
        led = handler.redirect_request(asked, io.BytesIO(), 301, "", HTTPMessage(), to)
        assert led is not None and led.full_url == to
        return
    with pytest.raises(URLError):
        handler.redirect_request(asked, io.BytesIO(), 301, "", HTTPMessage(), to)
