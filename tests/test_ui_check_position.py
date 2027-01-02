"""Check position on the Microphone page: the first part of the sound test alone."""

from dataclasses import replace

import pytest
from test_ui_session import (
    BACK,
    EXHAUST,
    GOOD_PLACE,
    USB,
    WEBCAM,
    Rig,
    result_with,
    rig,
)

from acousticurve.assistant import live
from acousticurve.fancontrol.model import FanControlError
from acousticurve.measure.model import STOPPED, Place, Progress, SoundTestError
from acousticurve.measure.soundtest import KEEPS_CHANGING, CheckedPlace
from acousticurve.ui.checking import LiveCheck
from acousticurve.ui.live import LiveFrame, LiveView
from acousticurve.ui.pages import Next, PositionCheck

__all__ = ["rig"]

USABLE = CheckedPlace(
    replace(
        GOOD_PLACE.placement,
        verdict="usable",
        stands_out_db=8.0,
        findings=("fans too quiet",),
    ),
    STOPPED,
)


def panel(rig: Rig) -> PositionCheck:
    check = rig.session.microphone_page().check
    assert check is not None
    return check


def begin(rig: Rig) -> None:
    rig.session.show("microphone")
    rig.session.check_position()
    rig.until(lambda: panel(rig).title == "Checking your microphone")


def end(rig: Rig, found: CheckedPlace | Exception = GOOD_PLACE) -> None:
    rig.checked = found
    rig.release.set()
    rig.until(lambda: not rig.session.testing)


def said(rig: Rig) -> str:
    return " ".join(f"{m.fact} {m.text}".strip() for m in panel(rig).messages)


def test_says_before_the_press_what_will_happen(rig: Rig) -> None:
    rig.ready()
    rig.session.show("microphone")
    check = panel(rig)
    assert not check.running and check.messages == ()
    assert check.next.label == "Check position" and check.next.enabled
    assert check.text == (
        "The 2 selected fans run at full speed, then stop while the background noise "
        "is recorded. You can move the microphone while the fans run. This takes about "
        "1 to 2 minutes. Your fan settings are restored afterwards. Save changes in "
        "FanControl first, or they are lost. You can skip this, as the sound test "
        "checks the position too."
    )
    rig.session.tick("b", False)
    assert panel(rig).text.startswith("The selected fan runs at full speed, then stops")


def test_the_sound_test_stays_the_main_button(rig: Rig) -> None:
    rig.ready()
    rig.session.show("microphone")
    page = rig.session.microphone_page()
    assert page.next == Next("Continue to the sound test")
    rig.session.show_next()
    assert rig.session.page == "test"


def test_what_keeps_a_test_from_starting_keeps_the_check_too(rig: Rig) -> None:
    rig.connected(answer=False)
    rig.listen()
    rig.session.show("microphone")
    why = "Answer the question about water cooling on the Fans page first."
    there = Next("Go to the Fans page", why)
    assert panel(rig).next == rig.session.microphone_page().next == there
    rig.session.check_position()
    assert rig.session.page == "fans" and rig.checks == 0
    rig.session.answer_water("no")
    rig.session.show("microphone")
    assert panel(rig).next.enabled and panel(rig).next.label == "Check position"


def test_without_selected_fans_it_leads_to_them(rig: Rig) -> None:
    rig.ready()
    rig.session.tick("a", False)
    rig.session.tick("b", False)
    rig.session.show("microphone")
    assert panel(rig).next == Next(
        "Go to the Fans page", "Select at least one fan on the Fans page first."
    )
    rig.session.show_next()
    assert rig.session.page == "fans"


def test_without_fancontrol_it_leads_to_start(rig: Rig) -> None:
    rig.connect_error = FanControlError("FanControl is not answering.")
    rig.session.start()
    rig.session.show("microphone")
    looking = panel(rig).next
    assert (looking.note, looking.enabled) == ("Looking for FanControl...", False)
    assert rig.session.microphone_page().next.label == "Continue to the sound test"
    rig.until(lambda: rig.session.status().lamp == "lost")
    there = Next("Go to the Start page", "Start FanControl first.")
    assert panel(rig).next == rig.session.microphone_page().next == there
    rig.session.check_position()
    assert rig.session.page == "start"


def test_too_warm_says_how_warm_and_gets_ready_by_itself(rig: Rig) -> None:
    rig.ready()
    rig.session.show("microphone")
    rig.link.cpu_c = 84
    rig.read(2)
    warm = panel(rig).next
    assert (warm.label, warm.enabled) == ("Check position", False)
    assert warm.note.startswith("The CPU is at 84 °C. You can start once the CPU is")
    assert rig.session.microphone_page().next.enabled, "as the Fans page does"
    rig.session.check_position()
    assert not rig.session.testing and rig.checks == 0
    rig.link.cpu_c = 82
    rig.read(2)
    assert "82 °C" in panel(rig).next.note
    rig.link.cpu_c = 50
    rig.read(2)
    assert panel(rig).next == Next("Check position")


def test_without_a_cpu_temperature_it_leads_to_where_the_help_is(rig: Rig) -> None:
    rig.ready()
    rig.session.show("microphone")
    rig.link.cpu_c = None
    rig.read(2)
    assert panel(rig).next == Next(
        "Go to the Start page", "The test needs a CPU temperature."
    )
    rig.session.check_position()
    assert rig.session.page == "start" and rig.checks == 0


def test_without_a_microphone_that_listens_it_cannot_start(rig: Rig) -> None:
    rig.connected()
    rig.session.show("microphone")
    assert panel(rig).next == Next("Check position", "Start listening first.", False)
    rig.session.check_position()
    assert rig.checks == 0 and rig.session.page == "microphone"


def test_while_it_runs_the_microphone_page_shows_it(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    session = rig.session
    assert session.testing and session.page == "microphone"
    assert panel(rig).running and panel(rig).text == "Loud."
    assert session.status().text == "Under test"
    step = next(s for s in session.rail() if s.page == "microphone")
    assert step.running and step.enabled
    assert not any(s.enabled for s in session.rail() if s.page != "microphone")
    assert not session.test_page().running
    session.show_next()
    session.show("fans")
    session.start_test()
    session.check_position()
    session.choose_device(1)
    assert session.page == "microphone" and rig.checks == 1
    session.show("live")
    assert session.page == "live"
    end(rig)
    assert session.page == "microphone" and panel(rig).fresh
    session.show("fans")
    session.show("microphone")
    assert not panel(rig).fresh and panel(rig).messages


def test_says_what_was_found(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    end(rig)
    assert panel(rig).messages[0].mark == "good"
    assert said(rig) == (
        "Good position. The fans are 20 dB louder than the background noise. " + BACK
    )
    assert panel(rig).next.label == "Check again" and panel(rig).next.enabled
    assert rig.session.microphone_page().state == "on", "it goes on listening"


def test_a_position_that_is_only_usable_says_what_to_do(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    end(rig, USABLE)
    assert panel(rig).messages[0].mark == "unknown"
    assert said(rig).startswith(
        "Usable, but not ideal. You can run the sound test here. At the last check, "
        "the fans were 8 dB louder than the background noise. Quieter fans may come "
        'out as "Inconclusive". Move the webcam closer to the PC.'
    )
    assert STOPPED not in said(rig)


def test_every_reason_is_listed_and_air_is_the_first(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    place = replace(
        USABLE.placement,
        stands_out_db=22.8,
        findings=("perhaps air", "too loud", "uneven sound"),
    )
    end(rig, CheckedPlace(place))
    first, air, loud, uneven, back = panel(rig).messages
    assert first.fact == "Usable, but not ideal." and "23 dB louder" in first.text
    assert air.text.endswith("out of the airflow, then check again.")
    assert "too loud for the microphone at times" in loud.text
    assert "intermittent" in uneven.text and "volume" not in said(rig)
    assert back.text.startswith("Your fan settings are restored.")


def test_a_bad_position_is_a_problem(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    bad = replace(USABLE.placement, verdict="not usable", stands_out_db=2.0)
    end(rig, CheckedPlace(bad, "The check ends by itself after 10 minutes."))
    assert panel(rig).messages[0].mark == "problem"
    assert "after 10 minutes" in said(rig)


def test_the_bar_and_the_hints_are_on_the_page(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    place = Place("Move it closer.", 0.3, False, False, "", 10)
    rig.on_progress(
        Progress(
            "place",
            "The fans are too quiet at this position",
            2,
            3,
            "8 dB",
            place=place,
        )
    )
    rig.until(lambda: panel(rig).place is not None)
    shown = panel(rig).place
    assert shown is not None and shown.advice == "Move it closer."
    assert shown.waits == (
        "The selected fans run at full speed on purpose while you move the "
        "microphone, for 10 more minutes at most."
    )
    assert rig.session.test_page().place is None
    rig.session.check_place()
    assert rig.plan is not None and rig.plan.wishes is not None
    assert rig.plan.wishes.get() == "check"
    rig.session.stop_test()
    rig.until(lambda: not rig.session.testing)


def test_says_that_the_microphone_may_be_elsewhere_by_now(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    end(rig, replace(GOOD_PLACE, kept_changing=True))
    assert KEEPS_CHANGING in said(rig)


@pytest.mark.parametrize("change", ["device", "kind"])
def test_what_was_found_goes_with_the_microphone(rig: Rig, change: str) -> None:
    rig.devices = [WEBCAM, USB]
    rig.ready()
    begin(rig)
    end(rig)
    assert panel(rig).messages
    if change == "device":
        rig.session.choose_device(1)
        rig.until(lambda: rig.session.microphone_page().state == "on")
    else:
        rig.session.choose_kind("headset")
    assert panel(rig).messages == () and panel(rig).next.label == "Check position"
    rig.session.choose_kind("webcam")
    rig.session.choose_device(0)
    assert panel(rig).messages == (), "it does not come back"


def test_choosing_the_same_type_again_changes_nothing(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    end(rig)
    kind = rig.session.microphone_page().kind
    assert kind is not None
    rig.session.choose_kind(kind)
    assert panel(rig).messages


def test_it_can_be_stopped_at_any_time(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    rig.hangs = True
    rig.session.stop_test()
    rig.session.pump()
    assert panel(rig).stopping and panel(rig).title == "Stopping"
    rig.hangs = False
    rig.until(lambda: not rig.session.testing)
    assert rig.link.ends == 1
    assert said(rig) == f"You stopped the check before it had a result. {BACK}"


def test_why_it_ended_early_is_said(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    end(rig, SoundTestError("The test stopped because the CPU got too hot."))
    assert panel(rig).messages[0].mark == "problem"
    assert said(rig).startswith("The check ended early. The test stopped because the")


def test_an_error_nobody_expected_gives_the_fans_back(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    end(rig, ZeroDivisionError("oh"))
    assert rig.link.ends >= 1
    assert "The check stopped because of an error: oh." in said(rig)


def test_fans_that_do_not_come_back_are_said_there(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    rig.link.never_ends = True
    rig.connect_error = FanControlError("No.")
    end(rig, SoundTestError("Your fans are still on the test.", fans_back=False))
    assert rig.session.fans_left is not None
    assert "Your fans are still using the test config." in said(rig)
    assert "restored." not in said(rig)
    rig.link.never_ends = False
    rig.connect_error = None
    rig.ahead_s += 60
    rig.until(lambda: rig.session.fans_left is None)
    assert "Your fan settings are restored." in said(rig)


def test_closing_the_window_gives_the_fans_back(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    rig.session.ask_to_close()
    rig.until(lambda: rig.session.can_close)
    assert rig.link.ends == 1


def test_it_writes_no_result_and_replaces_none(rig: Rig) -> None:
    rig.begin_test()
    rig.finish(result_with(EXHAUST))
    rig.until(lambda: bool(rig.session.results_page().saved))
    before = rig.session.results_page(), list(rig.saved)
    rig.session.start_microphone()
    rig.until(lambda: rig.session.microphone_page().state == "on")
    rig.hear(0.01)
    rig.until(lambda: panel(rig).next.enabled)
    begin(rig)
    end(rig)
    assert (rig.session.results_page(), rig.saved) == before
    assert rig.session.left_to_test() == ()


def test_the_remaining_fans_can_still_be_tested_after_it(rig: Rig) -> None:
    """People are sent here when the microphone ended a test."""
    rig.ready()
    rig.session.show("test")
    rig.session.start_test()
    half = result_with(EXHAUST, remaining=["b"])
    profile = replace(half.profile, ended="It is gone.", ended_by="microphone")
    rig.finish(SoundTestError("It is gone.", replace(half, profile=profile)))
    rig.session.show_next()
    assert rig.session.page == "microphone"
    label = rig.session.microphone_page().next.label
    assert "remaining" in label
    begin(rig)
    end(rig)
    assert rig.session.microphone_page().next.label == label


def test_a_sound_test_right_after_it_and_the_other_way_round(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    end(rig)
    rig.session.show("test")
    rig.session.start_test()
    rig.until(lambda: "Exhaust" in rig.session.test_page().title)
    rig.finish(result_with(EXHAUST))
    rig.until(lambda: len(rig.saved) == 1)  # on a thread of its own
    assert rig.link.ends >= 1


def test_it_ends_a_look_for_a_newer_version(rig: Rig) -> None:
    rig.ready()
    rig.answers.clear()
    rig.session.check_for_update()
    rig.until(lambda: rig.looks == 1)
    begin(rig)
    rig.until(lambda: rig.looks_ended == 1)
    end(rig)


def test_assistants_see_what_runs_and_cannot_start_it(rig: Rig) -> None:
    rig.ready()
    begin(rig)
    now = live.progress(rig.session)
    assert now["test_running"] == "position check"
    assert now["now"] == "Checking your microphone"
    assert live.status(rig.session)["test_running"] == "position check"
    place = Place("Move it closer.", 0.3, False, False, "", 10)
    rig.on_progress(
        Progress(
            "place",
            "The fans are too quiet at this position",
            2,
            3,
            "8 dB",
            place=place,
        )
    )
    rig.until(lambda: panel(rig).place is not None)
    now = live.progress(rig.session)
    assert now["now"] == "The fans are too quiet at this position"
    assert "Move it closer." in str(now["messages"])
    assert "on purpose" in str(now["messages"])
    (question,) = live.open_questions(rig.session)
    assert question["page"] == "Microphone"
    assert question["question"] == (
        "The fans are too quiet at this position. Move the microphone?"
    )
    end(rig)
    assert live.progress(rig.session)["test_running"] == "none"


def test_an_error_while_listening_along_does_not_end_the_spectrum(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[int] = []

    def breaks(self: LiveCheck, view: LiveView, frame: LiveFrame) -> None:
        calls.append(1)
        raise ValueError("no")

    rig.ready()
    monkeypatch.setattr(LiveCheck, "hear", breaks)
    begin(rig)
    rig.until(lambda: len(calls) > 2)
    first = rig.session.live_page().now
    rig.until(lambda: rig.session.live_page().now is not first)
    end(rig)
    told = [r for r in caplog.records if "live spectrum" in r.message]
    assert len(told) == 1, "not ten times a second"
    caplog.clear()
