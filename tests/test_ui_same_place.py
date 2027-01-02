"""Before a sound test: whether the microphone is still where it was at the check."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from test_ui_check_position import begin, end
from test_ui_session import (
    CALIBRATION,
    EXHAUST,
    INTAKE,
    UMIK,
    USB,
    WEBCAM,
    Rig,
    result_with,
    rig,
)

from acousticurve.analysis import record
from acousticurve.assistant import live
from acousticurve.audio.devices import InputDevice
from acousticurve.measure.disturbance import Surroundings
from acousticurve.measure.model import HeardBefore
from acousticurve.ui.pages import Message

__all__ = ["rig"]

NOISE = np.random.default_rng(1).normal(size=16000) * 0.01
HEARD = HeardBefore(
    record(NOISE, 8000),
    Surroundings(),
    NOISE,
    NOISE,
    8000,
    frozenset(),
    (),
    usable=True,
)


@pytest.fixture
def checked(rig: Rig) -> Rig:
    """After a check with a good position, on the page of the sound test."""
    rig.devices = [WEBCAM, USB]
    rig.heard = HEARD
    rig.ready()
    begin(rig)
    end(rig)
    rig.session.show("test")
    return rig


def question(rig: Rig) -> Message | None:
    return rig.session.test_page().same_place


def begun(rig: Rig) -> HeardBefore | None:
    """What the test that runs has to go on from."""
    rig.until(
        lambda: rig.plan is not None and "Exhaust" in rig.session.test_page().title
    )
    assert rig.plan is not None
    return rig.plan.heard


def test_it_asks_before_the_test_and_waits_for_the_answer(checked: Rig) -> None:
    assert question(checked) is None
    checked.session.show_next()
    asked = question(checked)
    assert asked is not None
    assert (
        asked.fact == "Are the microphone's position and input volume still the same?"
    )
    checked.session.show_next()
    checked.session.pump()
    assert not checked.session.testing and question(checked) is not None
    assert "still the same?" in str(live.open_questions(checked.session))


def test_after_a_yes_the_check_is_not_repeated(checked: Rig) -> None:
    checked.session.show_next()
    checked.session.answer_same_place(True)
    assert checked.session.testing and question(checked) is None
    assert begun(checked) is HEARD


def test_after_a_no_the_test_begins_as_ever(checked: Rig) -> None:
    checked.session.show_next()
    checked.session.answer_same_place(False)
    assert begun(checked) is None


def test_an_answer_without_a_question_starts_nothing(checked: Rig) -> None:
    checked.session.answer_same_place(True)
    assert not checked.session.testing


def test_leaving_the_page_takes_the_question_back(checked: Rig) -> None:
    checked.session.show_next()
    checked.session.show("fans")
    checked.session.show("test")
    assert question(checked) is None and not checked.session.testing


def without_a_word(rig: Rig) -> None:
    assert not any("if needed" in s.title for s in rig.session.test_page().steps)
    rig.session.show("test")
    rig.session.show_next()
    assert question(rig) is None
    assert begun(rig) is None


def other_device(rig: Rig) -> None:
    rig.session.choose_device(1)


def other_fans(rig: Rig) -> None:
    rig.session.tick("b", False)


def other_kind(rig: Rig) -> None:
    rig.session.choose_kind("headset")


def other_volume(rig: Rig) -> None:
    rig.session.confirm_volume(True)


def other_connection(rig: Rig) -> None:
    rig.session.connect()
    rig.until(lambda: "°C" in rig.session.status().detail)


def sleep(rig: Rig) -> None:
    rig.ahead_s += 120
    rig.session.pump()


def unplugged(rig: Rig) -> None:
    rig.opened[-1].lost = "It is gone."
    rig.session.pump()
    rig.until(lambda: rig.session.microphone_page().state == "off")
    rig.session.start_microphone()


@pytest.mark.parametrize(
    "change",
    [
        other_device,
        other_fans,
        other_kind,
        other_volume,
        other_connection,
        sleep,
        unplugged,
    ],
)
def test_after_any_change_it_checks_without_a_word(
    checked: Rig, change: Callable[[Rig], None]
) -> None:
    change(checked)
    checked.until(lambda: checked.session.microphone_page().state == "on")
    checked.hear(0.01)
    checked.until(lambda: checked.session.test_page().next.enabled)
    without_a_word(checked)


@pytest.mark.parametrize("change", [other_fans, other_kind, other_volume, sleep])
def test_a_change_after_the_question_counts_too(
    checked: Rig, change: Callable[[Rig], None]
) -> None:
    checked.session.show_next()
    change(checked)
    checked.until(lambda: checked.session.test_page().next.enabled)
    checked.session.answer_same_place(True)
    assert begun(checked) is None


def plugged(rig: Rig, *devices: InputDevice) -> None:
    looks, rig.devices = rig.refreshed, [*devices]
    rig.devices_changed(True)
    rig.until(lambda: rig.refreshed > looks)
    rig.until(lambda: len(rig.session.microphone_page().real) == len(devices))


@pytest.mark.parametrize("went", [False, True])
def test_only_another_device_may_come_meanwhile(checked: Rig, went: bool) -> None:
    """All numbers change with it. But if the microphone itself was away, it is not in
    the same place for sure."""
    checked.session.stop_microphone()
    checked.until(lambda: checked.session.microphone_page().state == "off")
    if went:
        plugged(checked, USB)
    plugged(checked, UMIK, USB, replace(WEBCAM, index=9))
    checked.session.start_microphone()
    checked.until(lambda: checked.session.microphone_page().state == "on")
    checked.hear(0.01)
    checked.until(lambda: checked.session.test_page().next.enabled)
    checked.session.show_next()
    assert (question(checked) is None) == went


def test_another_microphone_may_come_while_this_one_listens(checked: Rig) -> None:
    checked.session.show("microphone")
    plugged(checked, UMIK, replace(WEBCAM, index=9))
    checked.until(lambda: not checked.opened[-1].stopped)
    checked.hear(0.01)
    checked.session.show("test")
    checked.until(lambda: checked.session.test_page().next.enabled)
    checked.session.show_next()
    assert question(checked) is not None


def test_another_calibration_file_is_a_change(checked: Rig, tmp_path: Path) -> None:
    checked.session.choose_kind("measurement")
    checked.until(lambda: checked.session.test_page().next.enabled)
    begin(checked)
    end(checked)
    file = tmp_path / "mic.txt"
    file.write_text(CALIBRATION)
    checked.session.load_calibration(file)
    checked.hear(0.01)
    checked.until(lambda: checked.session.test_page().next.enabled)
    without_a_word(checked)


def test_a_check_without_a_usable_position_forgets_the_one_before(checked: Rig) -> None:
    checked.heard = None
    begin(checked)
    end(checked)
    without_a_word(checked)


def test_what_keeps_a_test_from_starting_still_does(checked: Rig) -> None:
    checked.session.show_next()
    checked.link.cpu_c = 84
    checked.read(2)
    assert question(checked) is None
    checked.session.answer_same_place(True)
    assert not checked.session.testing


def test_a_yes_before_the_first_look_after_a_sleep_does_not_count(checked: Rig) -> None:
    """The press can arrive before the window has looked at the clock again."""
    checked.session.show_next()
    checked.ahead_s += 120
    checked.session.answer_same_place(True)
    assert begun(checked) is None


def test_a_press_before_the_first_look_after_a_sleep_asks_nothing(checked: Rig) -> None:
    checked.ahead_s += 120
    checked.session.show_next()
    assert question(checked) is None and begun(checked) is None


def test_the_steps_say_what_really_happens(checked: Rig) -> None:
    page = checked.session.test_page()
    assert page.steps[0].title == "Selected fans run at full speed, if needed"
    assert "position or volume" in page.steps[0].text
    assert "PC is warm" in page.steps[0].text


def test_the_next_test_asks_too_after_a_sound_test(rig: Rig) -> None:
    rig.heard = HEARD
    rig.begin_test()
    rig.finish(result_with(EXHAUST, INTAKE))
    rig.until(lambda: rig.session.microphone_page().state == "off")
    rig.session.start_microphone()
    rig.until(lambda: rig.session.microphone_page().state == "on")
    rig.hear(0.01)
    rig.until(lambda: rig.session.test_page().next.enabled)
    rig.session.show("test")
    rig.session.show_next()
    assert question(rig) is not None


def test_no_other_way_of_starting_skips_the_check(checked: Rig) -> None:
    """Such as what an assistant asked for and a person accepted."""
    checked.session.start_test_of(["a", "b"])
    assert begun(checked) is None


def test_a_request_of_an_assistant_does_not_mention_it(checked: Rig) -> None:
    page = checked.session.sound_test_of(["a", "b"])
    assert "if needed" not in page.steps[0].title


def test_nothing_of_it_is_kept_for_another_run_of_the_app(
    checked: Rig, tmp_path: Path
) -> None:
    checked.session.close()
    again = Rig(tmp_path)
    again.heard = HEARD
    again.devices = [WEBCAM, USB]
    again.ready()
    again.session.show("test")
    try:
        without_a_word(again)
    finally:
        again.session.close()
