"""What goes over the pipe between the MCP server and the window: a JSON object a line.

Everything that arrives is untrusted, on both sides, so it is JSON with a size limit and
fixed keys. Never pickle, which would run code of whoever sent it.

Only the standard library: the server has to start quickly.
"""

import json
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, get_args

VERSION = 1
CALL_LIMIT = 64 * 1024
"""Bytes in a line. The longest call names some fans."""
ANSWER_LIMIT = 1024 * 1024
_MOST_FANS = 64
_MOST_LIMITS = 16
_LONGEST_KEY = 300
"""Of an identifier, which FanControl makes from the names of the hardware."""
_LONGEST_TEXT = 2000

type Ask = Literal[
    "status",
    "fans",
    "temperatures",
    "curves",
    "progress",
    "request-sound-test",
    "request-cooling-test",
    "request-save-curves",
    "request-switch-config",
    "withdraw-request",
    "stop-test",
]
"""All that an assistant can ask the window. There is nothing here that answers a
question about the PC or goes on in spite of a warning, and nothing may be added that
does: those are for the person."""
type Option = Literal["quietest", "balanced", "coolest"]
type Config = Literal["new", "own"]

_ASKS: tuple[Ask, ...] = get_args(Ask.__value__)
_OPTIONS: tuple[Option, ...] = get_args(Option.__value__)
_CONFIGS: tuple[Config, ...] = get_args(Config.__value__)

OTHER_VERSION = (
    "The assistant's connection is from another version of AcoustiCurve than the "
    "window. Close AcoustiCurve, restart the assistant, then open AcoustiCurve again."
)


class ProtocolError(ValueError):
    """What arrived is not what was agreed. The text is for the assistant."""


class RefusedError(Exception):
    """AcoustiCurve does not do this. The text is for the assistant and its user."""


@dataclass(frozen=True)
class Call:
    number: int
    ask: Ask
    given: Mapping[str, object] = field(default_factory=dict)
    client: str = ""
    """What the assistant's program calls itself."""


@dataclass(frozen=True)
class Answer:
    number: int
    found: Mapping[str, object]
    why: str = ""
    """Why there is none."""


@dataclass(frozen=True)
class SoundRequest:
    fans: tuple[str, ...]
    """By identifier."""


@dataclass(frozen=True)
class CoolingRequest:
    fans: tuple[str, ...]
    full: bool
    limits_c: Mapping[str, int]
    """By part, such as "CPU". Those left out stay as they are on the page."""


@dataclass(frozen=True)
class SaveRequest:
    option: Option


@dataclass(frozen=True)
class SwitchRequest:
    to: Config
    """The new curves, or back to the config that the person had before."""


type Request = SoundRequest | CoolingRequest | SaveRequest | SwitchRequest


def call_line(call: Call) -> bytes:
    return _line(
        {
            "v": VERSION,
            "id": call.number,
            "ask": call.ask,
            "given": call.given,
            "client": call.client,
        }
    )


def read_call(line: bytes) -> Call:
    if len(line) > CALL_LIMIT:
        raise ProtocolError("This is too long for a call.")
    data = _read(line)
    number, ask = data.get("id"), data.get("ask")
    given, client = data.get("given"), data.get("client")
    known = next((one for one in _ASKS if one == ask), None)
    if (
        set(data) != {"v", "id", "ask", "given", "client"}
        or known is None
        or not isinstance(client, str)
    ):
        raise ProtocolError("AcoustiCurve does not know this call.")
    return Call(_number(number), known, _object(given), client)


def answer_line(number: int, found: Mapping[str, object]) -> bytes:
    line = _line({"v": VERSION, "id": number, "found": found})
    if len(line) > ANSWER_LIMIT:
        return refusal_line(number, "The answer is too large.")
    return line


def refusal_line(number: int, why: str) -> bytes:
    return _line({"v": VERSION, "id": number, "why": why})


def read_answer(line: bytes) -> Answer:
    if len(line) > ANSWER_LIMIT:
        raise ProtocolError("The answer is too long.")
    data = _read(line)
    number, why = _number(data.get("id")), data.get("why")
    if isinstance(why, str):
        return Answer(number, {}, why)
    return Answer(number, _object(data.get("found")))


def read_request(ask: str, given: Mapping[str, object]) -> Request:
    """Exactly the agreed keys: whoever adds one believes that it does something."""
    match ask, dict(given):
        case "request-sound-test", {"fans": fans, **rest} if not rest:
            return SoundRequest(_fans(fans))
        case (
            "request-cooling-test",
            {
                "kind": "quick" | "full" as kind,
                "fans": fans,
                "limits_c": limits,
                **rest,
            },
        ) if not rest:
            return CoolingRequest(_fans(fans), kind == "full", _limits(limits))
        case "request-save-curves", {"option": wanted, **rest} if not rest:
            option = next((one for one in _OPTIONS if one == wanted), None)
            if option is not None:
                return SaveRequest(option)
        case "request-switch-config", {"to": wanted, **rest} if not rest:
            config = next((one for one in _CONFIGS if one == wanted), None)
            if config is not None:
                return SwitchRequest(config)
        case _:
            pass
    raise ProtocolError("AcoustiCurve does not know this request.")


def plain(value: object) -> object:
    """Ready for JSON, and every text on one line without characters that nobody sees.

    Names of fans and sensors come from the PC. One could otherwise look like the end of
    its field, or turn the direction of what follows it.
    """
    if isinstance(value, str):
        return _one_line(value, _LONGEST_TEXT)
    if isinstance(value, Mapping):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, Sequence):
        return [plain(item) for item in value]
    return value


def reason(error: OSError) -> str:
    """Without the path, which the error's own text has. The app's folder is often below
    that of the Windows user, so the assistant would get their name."""
    return error.strerror or "Windows gives no reason."


def short_name(text: str, longest: int = 40) -> str:
    """Of an assistant, for the window."""
    return _one_line(text, longest)


def _one_line(text: str, longest: int) -> str:
    # Only as much as can be shown, as somebody may send a lot.
    kinds = [(letter, unicodedata.category(letter)) for letter in text[: 2 * longest]]
    shown = "".join(
        " " if kind in ("Cc", "Zl", "Zp") else letter
        for letter, kind in kinds
        if kind not in ("Cf", "Cs", "Co", "Cn")
    )
    shown = " ".join(shown.split())
    return shown if len(shown) <= longest else f"{shown[: longest - 3]}..."


def _line(data: Mapping[str, object]) -> bytes:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"{text}\n".encode("utf-8", "replace")


def _read(line: bytes) -> Mapping[str, object]:
    try:
        data = _object(json.loads(line, parse_constant=_no_number))
    except (ValueError, RecursionError) as error:
        raise ProtocolError("This is no message for AcoustiCurve.") from error
    version = data.get("v")
    if version != VERSION and isinstance(version, int):
        raise ProtocolError(OTHER_VERSION)
    if type(version) is not int:
        raise ProtocolError("This is no message for AcoustiCurve.")
    return data


def _no_number(name: str) -> float:
    raise ValueError(f"{name} is not a number")


def _number(value: object) -> int:
    # True is an int in Python.
    if type(value) is not int or not 0 <= value < 2**53:
        raise ProtocolError("The message has no number.")
    return value


def _object(value: object) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise ProtocolError("This is no message for AcoustiCurve.")
    return {str(key): item for key, item in value.items()}


def _fans(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > _MOST_FANS:
        raise ProtocolError("The fans must be a list of identifiers.")
    fans = [f for f in value if isinstance(f, str) and len(f) <= _LONGEST_KEY]
    if len(fans) != len(value):
        raise ProtocolError("The fans must be a list of identifiers.")
    return tuple(dict.fromkeys(fans))


def _limits(value: object) -> Mapping[str, int]:
    if not isinstance(value, dict) or len(value) > _MOST_LIMITS:
        raise ProtocolError("The limits must be whole degrees Celsius by part.")
    limits: dict[str, int] = {}
    for part, degrees in value.items():
        if not isinstance(part, str) or type(degrees) is not int:
            raise ProtocolError("The limits must be whole degrees Celsius by part.")
        limits[part] = degrees
    return limits
