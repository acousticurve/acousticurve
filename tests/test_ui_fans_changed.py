"""Results and curves of fans that are not those of now: only to look at."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from assistants import accept, ask, let_in, number_of_request, refused
from cooling_rig import CHECKED, HALF, WHOLE, CoolingRig

from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.ui.comparison import ANSWER_FIRST, COMPARING
from acousticurve.ui.fit import FanFit, Fit
from acousticurve.ui.pages import CurvesPage, Next

CHECK = Fit("check", ("Exhaust runs at 900 instead of 800 RPM at 50%.",))
TEST = Fit("test", ("FanControl no longer shows Intake.",))
MOVING = Fit("cannot-tell")
NO_RPM = FanFit("b", "Intake", "cannot-tell", "Intake shows no RPM.", waits=False)
UNSEEN = Fit("cannot-tell", (NO_RPM.why,), (NO_RPM,))


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[CoolingRig]:
    rig = CoolingRig(tmp_path)
    yield rig
    rig.let_go.set()
    rig.session.close()


def curves(rig: CoolingRig) -> CurvesPage:
    rig.session.show("curves")
    rig.until(lambda: rig.session.curves_page().state != "making")
    return rig.session.curves_page()


def says(rig: CoolingRig, fit: Fit) -> None:
    """From the next reading on."""
    rig.fit = fit
    rig.read(2)


def said(rig: CoolingRig, text: str) -> bool:
    session = rig.session
    return all(
        any(text in m.text for m in page.messages)
        for page in (session.cooling_page(), session.curves_page())
    )


def test_a_result_of_the_same_fans_is_as_before(rig: CoolingRig) -> None:
    rig.with_cooling(CHECKED)
    assert rig.session.cooling_page().next == Next("Create curves")
    assert curves(rig).next == Next("Save as a new config")
    assert {id(one.result) for one in rig.compared} == {id(CHECKED)}


def test_curves_wait_until_every_fan_was_compared(rig: CoolingRig) -> None:
    """Also those that an assistant asks for."""
    rig.fit = MOVING
    rig.with_cooling(CHECKED)
    session = rig.session
    assert session.cooling_page().next == Next("Create curves"), "to look at them"
    page = curves(rig)
    assert page.next == Next("Save as a new config", COMPARING, enabled=False)
    assert page.fans and page.same_fans is None
    assert "still comparing" in session.why_not_save()
    let_in(session)
    assert "still comparing" in refused(session, "request-save-curves")
    session.save_curves()
    session.show_next()
    session.pump()
    assert rig.asked.saved == 0
    says(rig, Fit("fits"))
    assert session.curves_page().next == Next("Save as a new config")
    assert session.why_not_save() == ""


def test_so_does_the_switch_to_them(rig: CoolingRig) -> None:
    rig.with_cooling(CHECKED)
    session = rig.session
    curves(rig)
    session.show_next()
    rig.until(lambda: session.curves_page().state == "saved")
    before, rig.fit = session.found, MOVING
    session.connect()
    rig.until(lambda: session.found is not None and session.found is not before)
    rig.read(2)
    following = session.curves_page().next
    assert following == Next("Switch to it now", COMPARING, enabled=False)
    assert "still comparing" in session.why_not_switch()
    session.use_new_curves()
    session.show_next()
    session.pump()
    assert rig.asked.used == 0


@pytest.mark.parametrize("result", [HALF, WHOLE])
def test_a_test_goes_on_only_with_fans_that_were_compared(
    rig: CoolingRig, result: CoolingResult
) -> None:
    rig.fit = MOVING
    rig.with_cooling(result)
    session = rig.session
    session.show("cooling")
    following = session.cooling_page().next
    assert (following.enabled, following.note) == (False, COMPARING)
    session.show_next()
    session.pump()
    assert not session.testing
    says(rig, Fit("fits"))
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[0].earlier is not None


def test_a_new_test_does_not_wait_for_it(rig: CoolingRig) -> None:
    rig.fit = MOVING
    rig.with_cooling(CHECKED)
    rig.session.begin_cooling_afresh()
    assert rig.session.cooling_page().next.enabled


def test_people_are_asked_about_a_fan_without_rpm(rig: CoolingRig) -> None:
    rig.fit = UNSEEN
    rig.with_cooling(CHECKED)
    session = rig.session
    assert session.cooling_page().same_fans is None, "nothing there waits for it"
    page = curves(rig)
    assert page.next == Next("Save as a new config", ANSWER_FIRST, enabled=False)
    assert page.same_fans is not None
    assert "Intake shows no RPM." in page.same_fans.text
    session.show_next()
    session.pump()
    assert rig.asked.saved == 0
    session.answer_same_fans(True)
    page = session.curves_page()
    assert page.same_fans is None and page.next == Next("Save as a new config")
    rig.until(lambda: dict(rig.library.same_fans()) != {})
    assert [*rig.library.same_fans()] == [("b", "Intake")]


def test_an_assistant_cannot_answer_for_people(rig: CoolingRig) -> None:
    rig.fit = UNSEEN
    rig.with_cooling(CHECKED)
    let_in(rig.session)
    curves(rig)
    said_no = refused(rig.session, "request-save-curves")
    assert "a person has to answer" in said_no and "Intake shows no RPM." in said_no


def test_a_fan_that_people_changed_needs_a_check(rig: CoolingRig) -> None:
    rig.fit = UNSEEN
    rig.with_cooling(CHECKED)
    session = rig.session
    curves(rig)
    session.answer_same_fans(False)
    page = session.curves_page()
    assert page.same_fans is None
    assert page.next is not None and page.next.label == "Check the new speeds"
    assert page.next.enabled
    assert any("Intake is another fan now" in m.text for m in page.messages)
    assert "another fan" in session.why_not_save()
    session.pump()
    assert dict(rig.library.same_fans()) == {}, "the next start asks again"


@pytest.mark.parametrize("same", [True, False])
def test_an_unfinished_test_asks_on_its_own_page(rig: CoolingRig, same: bool) -> None:
    rig.fit = UNSEEN
    rig.with_cooling(HALF)
    session = rig.session
    session.show("cooling")
    rig.until(lambda: session.cooling_page().same_fans is not None)
    assert session.cooling_page().next.note == ANSWER_FIRST
    session.answer_same_fans(same)
    page = session.cooling_page()
    assert page.same_fans is None and page.next.enabled
    assert page.next.label == ("Continue the test" if same else "Start a new test")


def test_the_page_with_only_the_limits_asks_too(rig: CoolingRig) -> None:
    """Its button would begin the check."""
    rig.fit = UNSEEN
    rig.with_cooling(CHECKED)
    session = rig.session
    session.show("cooling")
    session.change_cooling_limits()
    page = session.cooling_page()
    assert page.state == "before" and page.next.note == ANSWER_FIRST
    assert page.same_fans is not None


def test_what_was_noticed_besides_is_a_line(rig: CoolingRig) -> None:
    note = "No curve watches Portable SSD yet."
    rig.fit = Fit("fits", notes=(note,))
    rig.with_cooling(CHECKED)
    assert rig.session.cooling_page().next == Next("Create curves")
    assert curves(rig).next == Next("Save as a new config")
    assert said(rig, note)


def test_another_rpm_leads_to_a_check_of_the_new_speeds(rig: CoolingRig) -> None:
    rig.fit = CHECK
    rig.with_cooling(CHECKED)
    session = rig.session
    following = session.cooling_page().next
    assert (following.label, following.enabled) == ("Check the new speeds", True)
    page = curves(rig)
    assert page.fans, "people can look at them"
    assert page.next == following
    assert said(rig, "900 instead of 800 RPM")
    assert "save" in session.why_not_save() and "900 instead" in session.why_not_save()
    session.save_curves()
    assert rig.asked.saved == 0
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[0].earlier is not None
    assert rig.setups[0].earlier.steps == CHECKED.steps
    assert not rig.setups[0].earlier.checked


def test_a_stopped_check_still_says_that_a_fan_is_another_one(rig: CoolingRig) -> None:
    """Its curves are there, but nobody may use them yet."""
    rig.fit = CHECK
    rig.with_cooling(CHECKED)
    session = rig.session
    session.show("cooling")
    session.show_next()
    rig.until(lambda: session.testing)
    rig.end_cooling(None, "You stopped the test.")
    rig.read(2)
    page = session.cooling_page()
    assert page.next.label == "Check the new speeds"
    texts = [f"{m.fact} {m.text}" for m in page.messages]
    assert any("900 instead of 800 RPM" in text for text in texts)
    assert not any("still there" in text for text in texts)


def test_so_does_the_button_of_the_cooling_page(rig: CoolingRig) -> None:
    rig.fit = CHECK
    rig.with_cooling(CHECKED)
    rig.session.show("cooling")
    rig.session.show_next()
    rig.until(lambda: rig.session.testing)
    assert rig.setups[0].earlier is not None


@pytest.mark.parametrize(
    ("result", "fit"), [(CHECKED, TEST), (WHOLE, TEST), (HALF, TEST), (HALF, CHECK)]
)
def test_other_fans_lead_to_a_new_test(
    rig: CoolingRig, result: CoolingResult, fit: Fit
) -> None:
    """Nor does a test go on that began with another fan."""
    rig.fit = fit
    rig.with_cooling(result)
    session = rig.session
    session.show("cooling")
    page = session.cooling_page()
    assert page.next == Next("Start a new test")
    assert not page.can_change_limits
    session.change_cooling_limits()
    assert session.cooling_page().title == page.title
    following = curves(rig).next
    assert following is not None and following.label == "Go to the cooling test"
    assert not session.curves_page().can_change_limits
    assert session.why_not_save() != ""
    session.show_next()
    assert session.page == "cooling" and session.cooling_page().state == "after"
    session.show_next()
    assert session.cooling_page().state == "before"
    rig.until(lambda: session.cooling_page().next.enabled)
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[0].earlier is None


def test_fans_are_compared_with_the_sound_test_that_is_open(rig: CoolingRig) -> None:
    """The curves are made with it, whichever one the result began with."""
    rig.with_cooling(replace(CHECKED, sound_file="Results 1 December.json"))
    assert rig.compared[-1].sound is rig.session.sound


@pytest.mark.parametrize("fit", [CHECK, TEST])
def test_fans_can_be_changed_while_the_window_stays_open(
    rig: CoolingRig, fit: Fit
) -> None:
    """Such as while the PC sleeps after the test."""
    rig.with_sound()
    rig.begin_cooling()
    rig.end_cooling(CHECKED)
    assert curves(rig).next == Next("Save as a new config")
    says(rig, fit)
    following = curves(rig).next
    assert following is not None and following.label != "Save as a new config"
    assert rig.session.why_not_save() != ""
    assert rig.asked.saved == 0


def test_what_was_measured_in_this_window_waits_for_nothing(rig: CoolingRig) -> None:
    for fit in (MOVING, UNSEEN):
        rig.fit = fit
        if rig.session.cooling_result is None:
            rig.with_sound()
            rig.begin_cooling()
            rig.end_cooling(CHECKED)
        rig.read(2)
        assert rig.session.cooling_page().next == Next("Create curves")
        page = curves(rig)
        assert page.next == Next("Save as a new config") and page.same_fans is None
        assert rig.session.why_not_save() == ""


def test_curves_that_are_saved_already_are_not_used_for_other_fans(
    rig: CoolingRig,
) -> None:
    rig.with_cooling(CHECKED)
    session = rig.session
    curves(rig)
    session.show_next()
    rig.until(lambda: session.curves_page().state == "saved")
    says(rig, CHECK)
    following = session.curves_page().next
    assert following is not None and following.label == "Check the new speeds"
    assert "900 instead" in session.why_not_switch()
    session.use_new_curves()
    session.pump()
    assert rig.asked.used == 0


def test_the_rule_is_the_same_for_assistants(rig: CoolingRig) -> None:
    rig.fit = CHECK
    rig.with_cooling(CHECKED)
    let_in(rig.session)
    curves(rig)
    assert "900 instead of 800 RPM" in refused(rig.session, "request-save-curves")
    assert rig.session.desk.shown().request is None


def test_a_request_that_is_open_waits_when_a_fan_turns_out_different(
    rig: CoolingRig,
) -> None:
    rig.with_cooling(CHECKED)
    session = rig.session
    let_in(session)
    curves(rig)
    ask(session, "request-save-curves")
    says(rig, CHECK)
    request = session.desk.shown().request
    assert request is not None and not request.accept.enabled
    assert "900 instead" in request.accept.note
    accept(session)
    assert number_of_request(session) == request.number
    assert rig.asked.saved == 0


def test_an_assistant_sees_why(rig: CoolingRig) -> None:
    rig.fit = TEST
    rig.with_cooling(CHECKED)
    let_in(rig.session)
    cooling = ask(rig.session, "status")["cooling_test"]
    assert isinstance(cooling, dict)
    assert cooling["fans_since_this_test"] == (
        "Your fans or temperatures have changed since this test. FanControl no longer "
        "shows Intake. You can look at the result. For new curves, run a new test."
    )


def test_going_back_to_the_own_config_is_always_possible(rig: CoolingRig) -> None:
    rig.with_cooling(CHECKED)
    session = rig.session
    curves(rig)
    session.show_next()
    rig.until(lambda: session.curves_page().state == "saved")
    session.show_next()
    rig.until(lambda: session.curves_page().state == "in-use")
    says(rig, TEST)
    page = session.curves_page()
    assert page.messages[0].mark == "problem"
    assert any("To go back, load Mine" in m.text for m in page.messages)
    assert session.why_not_go_back() == ""
