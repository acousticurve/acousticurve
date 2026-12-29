"""What may go over the pipe. Everything that arrives there is untrusted."""

import json

import pytest

from acousticurve.assistant.protocol import (
    ANSWER_LIMIT,
    CALL_LIMIT,
    Call,
    CoolingRequest,
    ProtocolError,
    SaveRequest,
    SoundRequest,
    SwitchRequest,
    answer_line,
    call_line,
    plain,
    read_answer,
    read_call,
    read_request,
    refusal_line,
)


def line(**changed: object) -> bytes:
    given: dict[str, object] = {}
    call = {"v": 1, "id": 7, "ask": "status", "given": given, "client": "Some client"}
    return json.dumps(call | changed).encode()


def test_a_call_arrives_as_it_was_sent() -> None:
    call = Call(3, "request-sound-test", {"fans": ["a"]}, "Some client")
    sent = call_line(call)
    assert sent.endswith(b"\n") and sent.count(b"\n") == 1
    assert read_call(sent) == call


def test_an_answer_arrives_as_it_was_sent() -> None:
    sent = answer_line(3, {"fans": [{"name": "Gehäuse\nhinten"}]})
    assert sent.count(b"\n") == 1
    found = read_answer(sent)
    assert (found.number, found.why) == (3, "")
    assert found.found == {"fans": [{"name": "Gehäuse\nhinten"}]}
    refused = read_answer(refusal_line(4, "Not now."))
    assert (refused.number, refused.why, refused.found) == (4, "Not now.", {})


@pytest.mark.parametrize(
    "broken",
    [
        b"",
        b"{",
        b"[]",
        b'"status"',
        b"\xff\xfe",
        b"[" * 60_000,
        b'{"v":' + b"9" * 6_000 + b"}",
        line(v=1, id="7"),
        line(id=True),
        line(id=-1),
        line(given=[]),
        line(client=5),
        line(ask="answer-water"),
        line(ask=["status"]),
        line(id=float("nan")),
        line(more="something"),
        b"x" * (CALL_LIMIT + 1),
    ],
)
def test_what_is_no_call_is_refused(broken: bytes) -> None:
    with pytest.raises(ProtocolError):
        read_call(broken)


def test_another_version_says_what_to_do() -> None:
    with pytest.raises(ProtocolError, match="another version of AcoustiCurve"):
        read_call(line(v=2))


def test_an_answer_that_is_too_long_is_refused_and_not_sent() -> None:
    sent = answer_line(1, {"text": "x" * ANSWER_LIMIT})
    assert len(sent) < 1000
    assert "too large" in read_answer(sent).why


@pytest.mark.parametrize("broken", [b"{", b"[]", b'{"v":1}', b'{"v":1,"id":1}'])
def test_what_is_no_answer_is_refused(broken: bytes) -> None:
    with pytest.raises(ProtocolError):
        read_answer(broken)


def test_requests_have_types() -> None:
    assert read_request("request-sound-test", {"fans": ["a", "b"]}) == SoundRequest(
        ("a", "b")
    )
    assert read_request(
        "request-cooling-test",
        {"kind": "quick", "fans": ["a"], "limits_c": {"CPU": 80}},
    ) == CoolingRequest(("a",), full=False, limits_c={"CPU": 80})
    assert read_request(
        "request-cooling-test", {"kind": "full", "fans": [], "limits_c": {}}
    ) == CoolingRequest((), full=True, limits_c={})
    assert read_request("request-save-curves", {"option": "coolest"}) == SaveRequest(
        "coolest"
    )
    assert read_request("request-switch-config", {"to": "own"}) == SwitchRequest("own")


@pytest.mark.parametrize(
    ("ask", "given"),
    [
        ("request-sound-test", {}),
        ("request-sound-test", {"fans": "a"}),
        ("request-sound-test", {"fans": [1]}),
        ("request-sound-test", {"fans": ["a"] * 65}),
        ("request-sound-test", {"fans": ["a"], "go_on_anyway": True}),
        ("request-sound-test", {"fans": ["a"], "water_cooled": False}),
        ("request-cooling-test", {"kind": "short", "fans": ["a"], "limits_c": {}}),
        ("request-cooling-test", {"kind": "full", "fans": ["a"]}),
        (
            "request-cooling-test",
            {"kind": "full", "fans": ["a"], "limits_c": {"CPU": "80"}},
        ),
        (
            "request-cooling-test",
            {"kind": "full", "fans": ["a"], "limits_c": {"CPU": True}},
        ),
        (
            "request-cooling-test",
            {"kind": "full", "fans": ["a"], "limits_c": {"CPU": 79.5}},
        ),
        ("request-save-curves", {"option": "loudest"}),
        ("request-switch-config", {"to": "Quiet.json"}),
        ("status", {}),
    ],
)
def test_a_request_with_anything_else_is_refused(
    ask: str, given: dict[str, object]
) -> None:
    with pytest.raises(ProtocolError):
        read_request(ask, given)


def test_names_lose_what_could_change_the_text_around_them() -> None:
    name = "Rear\r\n\u202egnp.exe\u2069 \x1b[31mfan\x00"
    assert plain({"name": name, "list": (name,), "rpm": 5.0, "no": None}) == {
        "name": "Rear gnp.exe [31mfan",
        "list": ["Rear gnp.exe [31mfan"],
        "rpm": 5.0,
        "no": None,
    }
    assert plain("مروحة 机箱风扇") == "مروحة 机箱风扇"
    long = plain("x" * 5000)
    assert isinstance(long, str) and len(long) == 2000 and long.endswith("...")
