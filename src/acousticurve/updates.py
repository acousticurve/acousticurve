"""Looks on GitHub for a newer version, if people have allowed it or ask for it."""

import json
import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPException, HTTPMessage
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
_TAG = re.compile(r"v(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})")


class UpdateError(Exception):
    """Nobody knows whether there is a newer version. The text says why, for people."""


@dataclass(frozen=True)
class Release:
    version: str
    """Such as 0.1.3."""
    url: str
    """Its page on GitHub, which says what is new."""


def look_for_update() -> Release | None:
    """One that is newer than this copy. Takes up to about 25 seconds without a
    network. Raises UpdateError."""
    return newest_release(version_of("acousticurve"), _ask)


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


def _open(request: urllib.request.Request, timeout: float) -> _Response:
    response: _Response = urllib.request.build_opener(OnlyGitHub()).open(
        request, timeout=timeout
    )
    return response


def _ask() -> bytes:
    """Sends what every website gets, and that it is this app. Nothing about the PC."""
    request = urllib.request.Request(
        LIST,
        headers={"User-Agent": "AcoustiCurve", "Accept": "application/vnd.github+json"},
    )
    until = monotonic() + _LONGEST_S
    answer = bytearray()
    try:
        response = _open(request, _SILENCE_S)
        try:
            while part := response.read1(65536):
                answer += part
                if len(answer) > MOST_BYTES or monotonic() > until:
                    raise TimeoutError("too much, or too slow")
        finally:
            response.close()
    except HTTPError as error:
        with error:
            raise UpdateError(_refusal(error)) from error
    except (OSError, HTTPException, ValueError) as error:
        raise UpdateError(
            "GitHub could not be reached. Check your internet connection."
        ) from error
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
