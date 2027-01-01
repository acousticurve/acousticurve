"""What is remembered of how well the fans of now fit to a result."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest
from cooling_results import CHECKED, WHOLE
from test_ui_session import EXHAUST, FakeLink, result_with

from acousticurve.fancontrol.model import Fan, Readings, Temperature
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.profile.store import Profile
from acousticurve.ui.comparison import (
    ANSWER_FIRST,
    COMPARING,
    Comparison,
    fit_message,
    fit_notes,
    question,
    said_line,
    waits_for_fans,
)
from acousticurve.ui.fans import Found
from acousticurve.ui.fit import FanFit, Fit, SameFan
from acousticurve.ui.pages import Next
from acousticurve.ui.services import SavedCooling, SavedResult

SOUND = SavedResult(result_with(EXHAUST), Path("Results 1 May.json"))
MADE = datetime(2026, 5, 1, 12)
UNSEEN = Fit("cannot-tell", ("Intake shows no RPM.",))
MOVING = Fit("cannot-tell")
CHECK = Fit("check", ("Exhaust runs at 900 instead of 800 RPM at 50%.",))
TEST = Fit("test", ("FanControl no longer shows Intake.",))


def saved(result: CoolingResult) -> SavedCooling:
    return SavedCooling(result, Path("Cooling 1 May.json"), saved=MADE)


SAVED = saved(CHECKED)


def connection() -> Found:
    link = FakeLink()
    shown = link.temperatures()
    guarded = [t for t in shown if t.guarded]
    others = [t for t in shown if not t.guarded]
    return Found(link, link.fans(), [], guarded, others, [], fahrenheit=False)


class Now:
    """FanControl, and what is said of the next readings."""

    def __init__(self) -> None:
        self.found: Found | None = connection()
        self.readings: Readings | None = None
        self.says = Fit("fits")
        self.asked: list[tuple[Sequence[Temperature], Profile | None]] = []
        self.newer: bool | None = None
        self.seconds = 0.0
        self.comparison = Comparison(self.fit, self, lambda: self.seconds)

    def fit(
        self,
        result: CoolingResult,
        fans: Sequence[Fan],
        temperatures: Sequence[Temperature],
        readings: Readings,
        sound: Profile | None = None,
        sound_is_newer: bool | None = None,
    ) -> Fit:
        self.asked.append((temperatures, sound))
        self.newer = sound_is_newer
        return self.says

    def read(self, says: Fit) -> Fit | None:
        """One more reading, of which this is said."""
        self.seconds += 1
        self.says = says
        self.readings = FakeLink().read()
        self.comparison.look()
        return self.comparison.of(SAVED, SOUND)


def test_nobody_knows_before_the_first_reading() -> None:
    now = Now()
    now.comparison.look()
    assert now.comparison.of(SAVED, SOUND) is None
    assert now.read(Fit("fits")) == Fit("fits")
    now.found = None
    now.comparison.look()
    assert now.comparison.of(SAVED, SOUND) is None


def test_it_is_asked_once_for_each_reading_with_all_there_is() -> None:
    now = Now()
    for _ in range(3):
        now.read(Fit("fits"))
        now.comparison.of(SAVED, SOUND)
    assert len(now.asked) == 3
    temperatures, sound = now.asked[0]
    assert sound is SOUND.result.profile
    assert [t.identifier for t in temperatures] == [
        t.identifier for t in FakeLink().temperatures()
    ]


@pytest.mark.parametrize(
    ("said", "shown"),
    [
        ([Fit("fits"), MOVING], "fits"),
        ([Fit("fits"), UNSEEN], "fits"),
        ([MOVING, UNSEEN], "cannot-tell"),
        ([Fit("fits"), CHECK], "check"),
        ([CHECK, MOVING], "check"),
        ([CHECK, Fit("fits")], "check"),
        ([TEST, Fit("fits")], "fits"),
        ([CHECK, TEST], "test"),
        ([CHECK, TEST, Fit("fits")], "check"),
    ],
)
def test_what_was_once_seen_counts_until_it_is_known_better(
    said: list[Fit], shown: Literal["fits", "cannot-tell", "check", "test"]
) -> None:
    """A fan whose speed follows the temperatures is often at one that nobody
    measured."""
    now = Now()
    fits = [now.read(one) for one in said]
    assert fits[-1] is not None and fits[-1].answer == shown


def test_after_a_new_connection_only_a_difference_is_remembered() -> None:
    """Somebody may have opened the PC in between."""
    now = Now()
    now.read(Fit("fits"))
    now.found = connection()
    assert now.read(MOVING) == MOVING
    now.read(CHECK)
    now.found = connection()
    assert now.read(MOVING) == CHECK


def test_a_result_that_is_opened_anew_is_compared_anew() -> None:
    now = Now()
    now.read(CHECK)
    now.says = Fit("fits")
    again = saved(replace(CHECKED))
    assert now.comparison.of(again, SOUND) == Fit("fits")
    assert now.comparison.of(saved(WHOLE), SOUND) == Fit("fits")
    assert now.comparison.of(SAVED, SOUND) == CHECK


def test_only_a_difference_is_a_line() -> None:
    for fit in (None, Fit("fits"), MOVING, UNSEEN):
        assert fit_message(fit) is None
    for fit in (CHECK, TEST):
        message = fit_message(fit)
        assert message is not None and message.mark == "problem"
        assert fit.why[0] in message.text


def test_an_unfinished_test_of_other_fans_has_no_speeds_to_check() -> None:
    message = fit_message(CHECK, finished=False)
    assert message is not None
    assert "run a new test" in message.text and "Check" not in message.text


def test_notes_are_said_whatever_the_answer_is() -> None:
    for fit in (Fit("fits", notes=("One.", "Two.")), replace(CHECK, notes=("One.",))):
        assert [note.text for note in fit_notes(fit)] == [*fit.notes]


def test_an_answer_that_is_not_there_yet_is_no_permission() -> None:
    assert waits_for_fans(None, ()) == COMPARING
    assert waits_for_fans(MOVING, ()) == COMPARING
    assert waits_for_fans(MOVING, (BLIND,)) == ANSWER_FIRST
    for fit in (Fit("fits"), CHECK, TEST):
        assert waits_for_fans(fit, ()) == ""


def test_the_question_is_only_there_when_a_button_waits_for_it() -> None:
    assert question((BLIND,), None) is None
    assert question((BLIND,), Next("Create curves")) is None
    assert question((), Next("Save", COMPARING, enabled=False)) is None
    asked = question((BLIND,), Next("Save", ANSWER_FIRST, enabled=False))
    assert asked is not None
    assert asked.fact == "Are these still the same fans?"
    assert "Intake shows no RPM." in asked.text


BLIND = FanFit("/fan/1", "Intake", "cannot-tell", "Intake shows no RPM.", waits=False)
BUSY = FanFit("/fan/2", "CPU fan", "cannot-tell")


def fit_with(*fans: FanFit) -> Fit:
    return Fit("cannot-tell", tuple(f.why for f in fans if f.why), fans)


def asked_about(now: Now) -> list[str]:
    return [fan.name for fan in now.comparison.asked(SAVED)]


def test_nobody_is_asked_before_it_is_known_what_people_said_earlier() -> None:
    now = Now()
    now.read(fit_with(BLIND))
    assert asked_about(now) == []
    now.comparison.remember({})
    assert asked_about(now) == ["Intake"]


def test_a_busy_fan_is_asked_about_after_a_minute() -> None:
    now = Now()
    now.comparison.remember({})
    now.read(fit_with(BLIND, BUSY))
    assert asked_about(now) == ["Intake"]
    for _ in range(60):
        now.read(fit_with(BLIND, BUSY))
    assert asked_about(now) == ["Intake", "CPU fan"]
    now.seconds += 60
    now.read(fit_with(BLIND, BUSY))
    assert asked_about(now) == ["Intake"], "the PC slept, and may have been open"


def test_a_yes_counts_for_this_result_and_those_until_now() -> None:
    now = Now()
    now.comparison.remember({})
    now.read(fit_with(BLIND))
    assert now.comparison.answer(SAVED, same=True) == [BLIND.key]
    fit = now.comparison.of(SAVED, SOUND)
    assert fit is not None and fit.answer == "fits" and asked_about(now) == []
    newer = replace(saved(WHOLE), saved=MADE + timedelta(days=1))
    fit = now.comparison.of(newer, SOUND)
    assert fit is not None and fit.answer == "fits"
    older = replace(saved(replace(WHOLE)), saved=MADE - timedelta(days=1))
    fit = now.comparison.of(older, SOUND)
    assert fit is not None and fit.answer == "cannot-tell", "maybe another fan then"
    later = replace(saved(replace(WHOLE)), saved=datetime.now() + timedelta(days=1))
    fit = now.comparison.of(later, SOUND)
    assert fit is not None and fit.answer == "cannot-tell"


def test_a_yes_from_an_earlier_start_is_not_asked_for_again() -> None:
    now = Now()
    now.comparison.remember({BLIND.key: SameFan(MADE, MADE + timedelta(days=1))})
    fit = now.read(fit_with(BLIND))
    assert fit is not None and fit.answer == "fits" and asked_about(now) == []


def test_a_difference_counts_more_than_a_yes() -> None:
    now = Now()
    now.comparison.remember({BLIND.key: SameFan(MADE, MADE + timedelta(days=1))})
    other = replace(BLIND, answer="check", why="Intake runs at 900 RPM.")
    fit = now.read(Fit("check", (other.why,), (other,)))
    assert fit is not None and fit.answer == "check"
    assert now.comparison.to_forget() == {BLIND.key}
    assert now.comparison.to_forget() == set()


def test_a_no_is_a_difference() -> None:
    now = Now()
    now.comparison.remember({})
    now.read(fit_with(BLIND))
    now.comparison.answer(SAVED, same=False)
    fit = now.comparison.of(SAVED, SOUND)
    assert fit is not None and fit.answer == "check" and asked_about(now) == []
    assert "Intake" in fit.why[0]


def test_people_take_back_what_they_said() -> None:
    now = Now()
    said = MADE + timedelta(days=1)
    earlier = {BLIND.key: SameFan(MADE, said)}
    now.comparison.remember(earlier)
    fit = now.read(fit_with(BLIND))
    assert said_line(fit, said.date()) == (
        "You said today that Intake is still the same fan."
    )
    assert "on 2 May" in said_line(fit, date(2026, 6, 1))
    now.comparison.answer(SAVED, same=False)
    fit = now.comparison.of(SAVED, SOUND)
    assert fit is not None and fit.answer == "check" and said_line(fit, MADE) == ""
    assert now.comparison.to_forget() == {BLIND.key}
    now.comparison.remember(earlier)  # read before it was forgotten there
    other = replace(saved(WHOLE), saved=MADE + timedelta(hours=1))
    fit = now.comparison.of(other, SOUND)
    assert fit is not None and fit.answer == "cannot-tell"


def test_it_is_said_which_of_the_two_tests_is_newer() -> None:
    now = Now()
    now.read(Fit("fits"))
    assert now.newer is not True
    now.seconds += 1
    heard = SavedResult(result_with(EXHAUST), Path())
    now.comparison.of(SAVED, heard, just_heard=True)
    assert now.newer is True


def test_another_sound_test_is_compared_anew() -> None:
    now = Now()
    now.read(CHECK)
    now.says = Fit("fits")
    other = SavedResult(result_with(EXHAUST), Path("Results 2 May.json"))
    assert now.comparison.of(SAVED, other) == Fit("fits")
