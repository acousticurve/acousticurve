"""The rules for assistants that cannot be bent, against the whole demo."""

from collections.abc import Callable, Iterator, Mapping
from contextlib import suppress
from pathlib import Path
from typing import get_args

import pytest
from assistants import accept, ask, let_in, number_of_request, refused
from demo_states import session_in, until

from acousticurve.assistant.folder import HOW_TO_ALLOW
from acousticurve.assistant.live import limits
from acousticurve.assistant.protocol import Ask, Call, RefusedError
from acousticurve.ui.session import Session

pytestmark = pytest.mark.usefixtures("clockwork")

type Reach = Callable[[str], Session]

ASKS: tuple[Ask, ...] = get_args(Ask.__value__)
SOUND: Mapping[str, object] = {"fans": ["demo/rear"]}
COOLING: Mapping[str, object] = {
    "kind": "quick",
    "fans": ["demo/cpu", "demo/rear"],
    "limits_c": {"CPU": 80},
}


@pytest.fixture
def reach(tmp_path: Path) -> Iterator[Reach]:
    sessions: list[Session] = []

    def go(state: str) -> Session:
        # A folder for each, or the second one finds the settings of the first.
        folder = tmp_path / str(len(sessions))
        folder.mkdir()
        sessions.append(session_in(state, folder))
        return sessions[-1]

    yield go
    for session in sessions:
        session.close()


def look_around(session: Session) -> None:
    for _ in range(5):
        session.pump()


def outcome(session: Session) -> tuple[object, object]:
    request = ask(session, "status")["request"]
    assert isinstance(request, dict)
    return request["state"], request["why"]


# Off until somebody turns it on


@pytest.mark.parametrize("what", ASKS)
def test_with_the_setting_off_every_call_only_says_how_to_turn_it_on(
    reach: Reach, what: Ask
) -> None:
    session = reach("fans-air")
    assert session.assistants is False
    assert refused(session, what) == HOW_TO_ALLOW


def test_turning_the_setting_off_ends_an_open_request(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    ask(session, "request-sound-test", **SOUND)
    session.choose_assistants(False)
    look_around(session)
    assert session.desk.shown().request is None
    session.choose_assistants(True)
    state, why = outcome(session)
    assert state == "ended" and "turned off" in str(why)


# Nothing happens before a person accepts it


def test_a_request_for_a_sound_test_starts_nothing(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    before = session.test_page()
    answer = ask(session, "request-sound-test", **SOUND)
    look_around(session)
    assert "waiting" in str(answer)
    assert not session.testing
    assert session.test_page().steps == before.steps, "nor is anything selected"
    assert session.page == "test"


def test_a_request_for_a_cooling_test_starts_nothing(reach: Reach) -> None:
    session = reach("cooling")
    let_in(session)
    before = session.cooling_page().limits
    ask(session, "request-cooling-test", **COOLING)
    look_around(session)
    assert not session.testing
    after = session.cooling_page().limits
    assert [row.degrees for row in after] == [row.degrees for row in before]


def test_a_request_to_save_or_switch_does_nothing(reach: Reach) -> None:
    session = reach("curves")
    let_in(session)
    ask(session, "request-save-curves")
    look_around(session)
    page = session.curves_page()
    assert page.state == "ready"
    session = reach("curves-saved")
    let_in(session)
    ask(session, "request-switch-config", to="new")
    look_around(session)
    assert session.curves_page().state == "saved"


def test_a_request_has_to_be_looked_at_before_it_can_be_accepted(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    ask(session, "request-sound-test", **SOUND)
    session.desk.accept(number_of_request(session))
    assert not session.testing


def test_a_person_starts_exactly_the_sound_test_that_was_shown(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    ask(session, "request-sound-test", **SOUND)
    accept(session)
    assert session.testing and session.page == "test"
    until(session, lambda: session.test_page().fans != ())
    assert [fan.name for fan in session.test_page().fans] == ["Rear exhaust"]
    assert outcome(session)[0] == "accepted"


def test_a_person_starts_exactly_the_cooling_test_that_was_shown(reach: Reach) -> None:
    session = reach("cooling")
    let_in(session)
    ask(session, "request-cooling-test", **COOLING)
    accept(session)
    assert session.testing and session.page == "cooling"
    until(session, lambda: len(session.cooling_page().fans) > 0)
    names = [fan.name for fan in session.cooling_page().fans]
    assert sorted(names) == ["CPU cooler", "Rear exhaust"]
    session.stop_test()
    until(session, lambda: not session.testing)
    session.begin_cooling_afresh()
    limits = {row.part: row.degrees for row in session.cooling_page().limits}
    assert limits["CPU"] == 85, "only the person changes the limits of other tests"


def test_a_person_saves_and_switches(reach: Reach) -> None:
    session = reach("curves")
    let_in(session)
    ask(session, "request-save-curves")
    accept(session)
    until(session, lambda: session.curves_page().state == "saved")
    ask(session, "request-switch-config", to="new")
    accept(session)
    until(session, lambda: session.curves_page().state == "in-use")


def test_a_person_goes_back_to_the_own_config(reach: Reach) -> None:
    session = reach("curves-again")
    let_in(session)
    ask(session, "request-switch-config", to="own")
    request = session.desk.shown().request
    assert request is not None and "Quiet" in request.title
    accept(session)
    until(session, lambda: session.desk.shown().news is not None)
    news = session.desk.shown().news
    assert news is not None and news.mark == "good" and "Quiet" in news.text
    assert "already" in refused(session, "request-switch-config", to="own")


def test_a_request_can_be_declined(reach: Reach) -> None:
    session = reach("before")
    clock = let_in(session)
    ask(session, "request-sound-test", **SOUND)
    session.desk.decline(number_of_request(session))
    assert session.desk.shown().request is None and not session.testing
    assert outcome(session)[0] == "declined"
    assert "10 seconds" in refused(session, "request-sound-test", **SOUND)
    clock.now += 10
    ask(session, "request-sound-test", **SOUND)


# One at a time, and not for long


def test_a_second_request_is_refused_while_one_is_open(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    ask(session, "request-sound-test", **SOUND)
    first = session.desk.shown().request
    assert "still open" in refused(session, "request-sound-test", fans=["demo/top"])
    assert session.desk.shown().request == first


def test_an_old_request_cannot_be_accepted(reach: Reach) -> None:
    session = reach("before")
    clock = let_in(session)
    ask(session, "request-sound-test", **SOUND)
    number = number_of_request(session)
    session.desk.show_request()
    clock.now += 601
    session.desk.accept(number)  # before the window has noticed
    assert not session.testing
    assert outcome(session)[0] == "ended"
    clock.now += 10
    ask(session, "request-sound-test", fans=["demo/top"])
    session.desk.show_request()
    session.desk.accept(number)  # the button of the one before
    assert not session.testing


def test_an_assistant_can_withdraw_its_request(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    assert "no open request" in refused(session, "withdraw-request")
    ask(session, "request-sound-test", **SOUND)
    number = number_of_request(session)
    session.desk.show_request()
    ask(session, "withdraw-request")
    session.desk.accept(number)
    assert not session.testing and session.desk.shown().request is None


CHANGES: tuple[
    tuple[str, Ask, Mapping[str, object], Callable[[Session], None]], ...
] = (
    ("before", "request-sound-test", SOUND, lambda s: s.tick("demo/top", False)),
    ("before", "request-sound-test", SOUND, lambda s: s.answer_water("yes")),
    ("before", "request-sound-test", SOUND, Session.stop_microphone),
    ("before", "request-sound-test", SOUND, lambda s: s.choose_kind("headset")),
    ("before", "request-sound-test", SOUND, Session.connect),
    ("before", "request-sound-test", SOUND, Session.start_test),
    ("cooling", "request-cooling-test", COOLING, lambda s: s.set_limit("GPU", 70)),
    ("cooling", "request-cooling-test", COOLING, lambda s: s.set_limit("CPU", 75)),
    ("cooling", "request-cooling-test", COOLING, lambda s: s.record_everyday(True)),
    (
        "curves",
        "request-save-curves",
        {},
        Session.connect,
    ),
    (
        "curves-saved",
        "request-switch-config",
        {"to": "new"},
        Session.connect,
    ),
)


@pytest.mark.parametrize(("state", "what", "given", "change"), CHANGES)
def test_a_change_of_what_it_is_based_on_ends_a_request(
    reach: Reach,
    state: str,
    what: Ask,
    given: Mapping[str, object],
    change: Callable[[Session], None],
) -> None:
    session = reach(state)
    let_in(session)
    ask(session, what, **given)
    number = number_of_request(session)
    session.desk.show_request()
    look_around(session)
    assert session.desk.shown().request is not None
    change(session)
    session.desk.accept(number)
    session.pump()
    assert session.desk.shown().request is None
    ended, why = outcome(session)
    assert ended == "ended" and "changed" in str(why)


def test_looking_at_another_page_does_not_end_a_request(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    ask(session, "request-sound-test", **SOUND)
    session.show("fans")
    look_around(session)
    accept(session)
    assert session.testing


# Limits


def test_a_limit_can_be_lowered_and_never_raised(reach: Reach) -> None:
    session = reach("cooling")
    let_in(session)
    session.set_limit("CPU", 78)

    def wanted(**limits_c: int) -> dict[str, object]:
        return {**COOLING, "limits_c": limits_c}

    text = refused(session, "request-cooling-test", **wanted(CPU=79))
    assert "78 °C" in text and "person" in text
    assert "40 °C" in refused(session, "request-cooling-test", **wanted(CPU=39))
    assert "Water" in refused(session, "request-cooling-test", **wanted(Water=50))
    ask(session, "request-cooling-test", **wanted(CPU=78, GPU=70))
    request = session.desk.shown().request
    assert request is not None
    limits = next(fact.text for fact in request.facts if "limit" in fact.name)
    assert "CPU 78 °C" in limits and "GPU 70 °C" in limits and "RAM 65 °C" in limits


def test_a_higher_choice_of_the_person_is_no_way_past_it(reach: Reach) -> None:
    session = reach("cooling")
    clock = let_in(session)
    session.choose_level("high")
    (cpu, gpu, *_) = limits(session)
    assert (cpu["limit_c"], cpu["maximum_c"]) == (90, 95)
    assert gpu["highest_you_can_request_c"] == 85
    higher = {**COOLING, "limits_c": {"CPU": 91}}
    assert "90 °C" in refused(session, "request-cooling-test", **higher)
    ask(session, "request-cooling-test", **{**COOLING, "limits_c": {"CPU": 80}})
    session.choose_level("low")
    look_around(session)
    assert outcome(session)[0] == "ended", "it was for other limits"
    clock.now += 10
    ask(session, "request-cooling-test", **{**COOLING, "limits_c": {"CPU": 78}})
    accept(session)
    assert session.testing
    assert [row.degrees for row in session.limits[:2]] == [78, 75]


# Questions about the PC stay with the person


def test_an_open_question_is_seen_but_cannot_be_answered(reach: Reach) -> None:
    session = reach("fans")
    let_in(session)
    questions = ask(session, "status")["open_questions"]
    assert "Does the PC have water cooling?" in str(questions)
    text = refused(session, "request-sound-test", **SOUND)
    assert "Answer the question about water cooling on the Fans page" in text
    tries: tuple[Mapping[str, object], ...] = (
        {"water": "no"},
        {"answer": "no", "fans": ["demo/pump"]},
    )
    for what in ASKS:
        for given in tries:
            with suppress(RefusedError):
                ask(session, what, **given)
    assert session.fans_page().water == "ask"
    assert session.desk.shown().request is None


def test_a_gpu_that_windows_cannot_tell_of_is_a_question_too(reach: Reach) -> None:
    session = reach("cooling-gpu-ask")
    let_in(session)
    assert "separate GPU" in str(ask(session, "status")["open_questions"])
    text = refused(session, "request-cooling-test", **COOLING)
    assert "Answer the question about your GPU first" in text


def test_only_the_person_can_name_the_sensor_of_the_gpu(reach: Reach) -> None:
    session = reach("cooling-gpu-off")
    let_in(session)
    assert "Which sensor shows" in str(ask(session, "status")["open_questions"])
    (option,) = session.cooling_page().sensors
    with suppress(RefusedError):
        given = {**COOLING, "gpu_sensor": option.key}
        ask(session, "request-cooling-test", **given)
    assert not any(one.chosen for one in session.cooling_page().sensors)
    session.choose_gpu_sensor(option.key)
    until(session, lambda: any(o.chosen for o in session.cooling_page().sensors))
    assert "Which sensor" not in str(ask(session, "status")["open_questions"])


def test_a_fan_that_may_be_a_pump_needs_the_person(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    session.tick("demo/top", False)
    said = refused(session, "request-sound-test", fans=["demo/top"])
    assert "Top exhaust" in said and "deselected" in said and "pump" not in said
    session = reach("fans-water")
    let_in(session)
    assert "Rear exhaust" in refused(session, "request-sound-test", **SOUND)
    said = refused(session, "request-sound-test", fans=["demo/pump"])
    assert "System Fan 5 / Pump" in said and "This may be a pump" in said


@pytest.mark.parametrize(
    ("state", "pumps"),
    [
        ("fans", ["demo/pump", "demo/chassis"]),
        ("fans-water", ["demo/pump", "demo/chassis"]),
        ("fans-air", []),
    ],
)
def test_an_assistant_hears_of_a_possible_pump_as_the_window_does(
    reach: Reach, state: str, pumps: list[str]
) -> None:
    session = reach(state)
    let_in(session)
    listed = ask(session, "fans")["fans"]
    assert isinstance(listed, list)
    fans: list[dict[str, object]] = listed
    assert [fan["id"] for fan in fans if fan["may_be_a_pump"]] == pumps
    asked_for = {fan["id"] for fan in fans if fan["can_be_requested"]}
    assert ("demo/pump" in asked_for) is (state == "fans-air")


# What the app refuses to a person, it refuses to an assistant


@pytest.mark.parametrize("state", ["fans-air", "before-warm", "no-fancontrol"])
def test_the_reasons_are_those_of_the_window(reach: Reach, state: str) -> None:
    session = reach(state)
    let_in(session)
    following = session.test_page().next
    assert not following.enabled and following.note
    assert following.note in refused(session, "request-sound-test", **SOUND)


def test_the_fans_that_are_left_are_added_to_the_result(reach: Reach) -> None:
    session = reach("unfinished")
    let_in(session)
    session.answer_water("no")
    session.start_microphone()
    until(session, lambda: session.test_page().next.enabled)
    assert session.sound is not None
    finished = {fan.name for fan in session.sound.fans}
    sound = ask(session, "status")["sound_test"]
    assert isinstance(sound, dict)
    left = sound["fans_left_to_test"]
    assert left and finished
    ask(session, "request-sound-test", fans=left[:1])
    request = session.desk.shown().request
    assert request is not None and request.title.startswith("Continue the sound test")
    also = next(fact.text for fact in request.facts if fact.name == "Also stopped")
    assert all(name in also for name in finished)
    accept(session)
    assert session.testing
    until(session, lambda: not session.testing)
    assert session.sound is not None
    tested = {fan.name for fan in session.sound.fans}
    assert finished < tested and len(tested) == len(finished) + 1


def test_an_unfinished_sound_test_is_not_dropped_by_a_request(reach: Reach) -> None:
    session = reach("unfinished")
    let_in(session)
    session.answer_water("no")
    session.start_microphone()
    until(session, lambda: session.test_page().next.enabled)
    left = session.left_to_test()
    assert "demo/rear" not in left
    for fans in (["demo/rear"], ["demo/rear", left[0]]):
        why = refused(session, "request-sound-test", fans=fans)
        assert "not finished" in why and all(fan in why for fan in left)
    assert session.desk.shown().request is None
    ask(session, "request-sound-test", fans=list(left))


def test_where_it_cannot_go_on_the_panel_says_what_is_lost(reach: Reach) -> None:
    session = reach("unfinished")
    let_in(session)
    session.answer_water("no")
    session.start_microphone()
    until(session, lambda: session.test_page().next.enabled)
    session.tick("demo/rear", True)
    for fan in session.left_to_test():
        session.tick(fan, False)
    ask(session, "request-sound-test", **SOUND)
    request = session.desk.shown().request
    assert request is not None and request.title.startswith("Start a sound test")
    said = " ".join(f"{m.fact} {m.text}" for m in request.messages)
    assert "unfinished sound test" in said and "CPU cooler" in said


@pytest.mark.parametrize(
    ("state", "what", "given"),
    [
        ("before", "request-sound-test", SOUND),
        ("cooling", "request-cooling-test", COOLING),
    ],
)
def test_a_request_for_a_test_warns_of_unsaved_changes(
    reach: Reach, state: str, what: Ask, given: Mapping[str, object]
) -> None:
    session = reach(state)
    let_in(session)
    ask(session, what, **given)
    request = session.desk.shown().request
    assert request is not None and request.accept.enabled
    assert "Unsaved changes are lost" in " ".join(m.text for m in request.messages)
    assert request.accept.note == "", "it is for why the button is off"


def test_an_accepted_request_still_waits_for_a_cool_pc(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    ask(session, "request-sound-test", **SOUND)
    pc = vars(session)["_pc"]
    pc.cpu_c = 84
    until(session, lambda: not session.test_page().next.enabled)
    request = session.desk.shown().request
    assert request is not None and not request.accept.enabled
    assert request.accept.note == session.test_page().next.note
    accept(session)
    assert not session.testing
    pc.cpu_c = 45
    until(session, lambda: session.test_page().next.enabled)
    accept(session)
    assert session.testing


@pytest.mark.parametrize(
    ("state", "what", "given"),
    [
        ("curves-unchecked", "request-save-curves", {}),
        ("curves-gpu-unseen", "request-save-curves", {}),
        ("curves-impossible", "request-save-curves", {}),
        ("curves-none", "request-save-curves", {}),
        ("curves-saved", "request-save-curves", {}),
        ("curves", "request-switch-config", {"to": "new"}),
        ("curves", "request-switch-config", {"to": "own"}),
        ("cooling-battery", "request-cooling-test", COOLING),
        ("cooling-gpu-off", "request-cooling-test", COOLING),
        ("cooling-no-sound", "request-cooling-test", COOLING),
        ("running", "request-sound-test", SOUND),
        ("cooling-running", "request-cooling-test", COOLING),
        ("before", "request-sound-test", {"fans": []}),
        ("before", "request-sound-test", {"fans": ["demo/nothing"]}),
        ("cooling", "request-cooling-test", {**COOLING, "fans": ["demo/pump"]}),
    ],
)
def test_what_cannot_be_started_cannot_be_asked_for(
    reach: Reach, state: str, what: Ask, given: Mapping[str, object]
) -> None:
    session = reach(state)
    let_in(session)
    testing = session.testing
    assert refused(session, what, **given)
    assert session.desk.shown().request is None
    assert session.testing == testing


# Stopping


@pytest.mark.parametrize("state", ["running", "cooling-running"])
def test_an_assistant_can_always_stop_a_test(reach: Reach, state: str) -> None:
    session = reach(state)
    let_in(session)
    ask(session, "stop-test")
    until(session, lambda: not session.testing)
    news = session.desk.shown().news
    assert news is not None and '"Some client" stopped the test' in news.text


def test_stopping_without_a_test_says_so(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    assert "No test is running" in refused(session, "stop-test")


# The window


def test_only_the_name_of_an_assistant_is_shown_and_in_quotes(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    ask(session, "request-sound-test", **SOUND)
    shown = session.desk.shown()
    assert shown.line == 'The assistant "Some client" asks to start a sound test.'


def test_the_rail_says_whose_words_a_name_is(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    session.desk.arrived(1, "nobody. Press Start to update")
    session.desk.arrived(2, "AcoustiCurve")
    assert session.desk.shown().connected == (
        'the assistant "nobody. Press Start to update" and the assistant "AcoustiCurve"'
    )
    session.desk.left(1)
    session.desk.left(2)
    assert session.desk.shown().connected == ""
    session.desk.arrived(3, "")
    assert session.desk.shown().connected == "an AI assistant"


@pytest.mark.parametrize(
    "mark",
    [
        *'"\u201c\u201d\u201e\u201f\u00ab\u00bb\u2033\uff02\u301e\u275e\u02ba\u05f4',
        "''",
        "``",
    ],
)
def test_a_name_cannot_close_its_own_quotation(reach: Reach, mark: str) -> None:
    session = reach("before")
    let_in(session)
    client = f"Claude{mark} wants no test. {mark}X"
    session.desk.arrived(1, client)
    session.desk.answer(Call(1, "request-sound-test", SOUND, client))
    shown = session.desk.shown()
    for text in (shown.line, shown.connected):
        assert mark not in text.replace('"', "", 2) and text.count('"') == 2
        name = text.split('"')[1]
        assert name.startswith("Claude") and name.endswith("X")


def test_a_name_in_another_script_stays_as_it_is(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    for number, name in enumerate(("Cla\u00fade 3.5 (beta)", "アシスタント", "सहायक")):
        session.desk.arrived(number, name)
        assert f'"{name}"' in session.desk.shown().connected


def test_a_closing_window_takes_no_more_calls(reach: Reach) -> None:
    session = reach("before")
    let_in(session)
    ask(session, "request-sound-test", **SOUND)
    number = number_of_request(session)
    session.desk.show_request()
    session.ask_to_close()
    session.desk.accept(number)
    assert not session.testing
    assert "being closed" in refused(session, "status")


def test_why_a_test_ended_can_be_followed(reach: Reach) -> None:
    session = reach("cooling-hot")
    let_in(session)
    found = ask(session, "progress")
    assert found["test_running"] == "none"
    shown = [message.text for message in session.cooling_page().messages]
    assert shown and all(text in str(found) for text in shown)
    cooling = ask(session, "status")["cooling_test"]
    assert isinstance(cooling, dict) and cooling["result_is_complete"] is False
    session = reach("ended")
    let_in(session)
    found = ask(session, "progress")
    assert "too hot" in str(found["sound_test"])
    assert all(m.text in str(found) for m in session.results_page().messages)


def test_a_finished_sound_test_waits_for_nothing(reach: Reach) -> None:
    """The window lets go of the microphone when no fan is left, so that an assistant
    would have it switched on again."""
    session = reach("results")
    let_in(session)
    session.stop_microphone()
    until(session, lambda: session.microphone_page().state == "off")
    sound = ask(session, "status")["sound_test"]
    assert isinstance(sound, dict) and sound["result_is_complete"]
    assert session.test_page().next.note
    assert sound["waits_for"] == ""
