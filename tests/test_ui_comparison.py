"""What is remembered of how well the fans of now fit to a result."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Literal

import pytest
from cooling_results import CHECKED, WHOLE
from test_ui_session import EXHAUST, FakeLink, result_with

from acousticurve.fancontrol.model import Fan, Readings, Temperature
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.profile.store import Profile
from acousticurve.ui.comparison import Comparison, fit_message
from acousticurve.ui.fans import Found
from acousticurve.ui.fit import Fit

SOUND = result_with(EXHAUST).profile
UNSEEN = Fit("cannot-tell", ("Intake shows no RPM.",))
MOVING = Fit("cannot-tell")
CHECK = Fit("check", ("Exhaust runs at 900 instead of 800 RPM at 50%.",))
TEST = Fit("test", ("FanControl no longer shows Intake.",))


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
        return self.says

    def read(self, says: Fit) -> Fit | None:
        """One more reading, of which this is said."""
        self.seconds += 1
        self.says = says
        self.readings = FakeLink().read()
        self.comparison.look()
        return self.comparison.of(CHECKED, SOUND)


def test_nobody_knows_before_the_first_reading() -> None:
    now = Now()
    now.comparison.look()
    assert now.comparison.of(CHECKED, SOUND) is None
    assert now.read(Fit("fits")) == Fit("fits")
    now.found = None
    now.comparison.look()
    assert now.comparison.of(CHECKED, SOUND) is None


def test_it_is_asked_once_for_each_reading_with_all_there_is() -> None:
    now = Now()
    for _ in range(3):
        now.read(Fit("fits"))
        now.comparison.of(CHECKED, SOUND)
    assert len(now.asked) == 3
    temperatures, sound = now.asked[0]
    assert sound is SOUND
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
    again = replace(CHECKED)
    assert now.comparison.of(again, None) == Fit("fits")
    assert now.comparison.of(WHOLE, None) == Fit("fits")
    assert now.comparison.of(CHECKED, SOUND) == CHECK


def test_only_what_people_can_do_something_about_is_a_line() -> None:
    assert fit_message(None) is None
    assert fit_message(Fit("fits")) is None
    assert fit_message(MOVING) is None
    unseen = fit_message(UNSEEN)
    assert unseen is not None and unseen.mark == "unknown"
    assert "Intake shows no RPM." in unseen.text
    for fit in (CHECK, TEST):
        message = fit_message(fit)
        assert message is not None and message.mark == "problem"
        assert fit.why[0] in message.text
