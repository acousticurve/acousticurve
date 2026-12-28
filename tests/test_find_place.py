"""The guide to a better place for the microphone, inside a whole sound test."""

from collections.abc import Callable
from queue import SimpleQueue

import pytest
from fake_link import simulated_fan
from test_soundtest import PC

from acousticurve.measure.model import Place, Progress, SoundTestError, Wish

FAR, NEAR = 0.01, 1.0
"""How loud the fans are there, for FakeMicrophone.near."""


class Person:
    """Sits at the PC while it tests, and does something once the guide is open."""

    def __init__(self, pc: PC, *acts: Callable[[], None]) -> None:
        self.wishes: SimpleQueue[Wish] = SimpleQueue()
        self.pc = pc
        self.acts = list(acts)
        self.shown: list[Place] = []
        self.fans: list[float] = []
        """How fast the first fan was asked to run while the guide was open."""
        self.opened = 0
        self.found = ""
        self.stages: list[str] = []

    def see(self, progress: Progress) -> None:
        if self.stages[-1:] != [progress.stage]:
            self.stages.append(progress.stage)
            self.opened += progress.stage == "place"
            if progress.stage == "place" and self.acts:
                self.acts.pop(0)()
        if progress.place is not None:
            self.found = progress.detail
            self.shown.append(progress.place)
            self.fans.append(self.pc.link.read().percent["/exhaust"] or 0)


def outcome_of(pc: PC, person: Person) -> str:
    """How it ended; empty for a whole test."""
    test = pc.sound_test(person.wishes)
    try:
        test.run(person.see, pc.cancelled)
    except SoundTestError as error:
        assert pc.link.ended == 1
        return str(error)
    return ""


@pytest.fixture
def pc() -> PC:
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    pc.microphone.near = FAR
    return pc


def test_a_good_place_shows_no_guide(pc: PC) -> None:
    pc.microphone.near = NEAR
    person = Person(pc)
    assert outcome_of(pc, person) == ""
    assert person.opened == 0


def test_after_moving_closer_the_test_goes_on_by_itself(pc: PC) -> None:
    def move() -> None:
        pc.microphone.near = NEAR
        person.wishes.put("check")

    person = Person(pc, move)
    assert outcome_of(pc, person) == ""
    assert person.opened == 1
    first = person.stages.index("place")
    assert person.stages[first : first + 4] == ["place", "microphone", "room", "step"]


def test_the_fans_run_at_full_speed_while_people_look(pc: PC) -> None:
    def stop_soon() -> None:
        pc.microphone.after(24, pc.cancelled.set)

    person = Person(pc, stop_soon)
    assert outcome_of(pc, person) == "You stopped the test."
    assert set(person.fans[12:]) == {100}


def test_the_bar_follows_the_microphone(pc: PC) -> None:
    def move() -> None:
        pc.microphone.near = NEAR

    def approach() -> None:
        pc.microphone.after(16, move)
        pc.microphone.after(48, pc.cancelled.set)

    person = Person(pc, approach)
    outcome_of(pc, person)
    assert not person.shown[15].good and person.shown[-1].good
    assert person.shown[-1].share > person.shown[15].share + 0.3


def test_a_place_that_is_no_better_opens_the_guide_again(pc: PC) -> None:
    def check() -> None:
        person.wishes.put("check")

    person = Person(pc, check, check, pc.cancelled.set)
    assert outcome_of(pc, person) == "You stopped the test."
    assert person.opened == 3


def test_going_on_anyway_where_the_fans_are_heard_a_little(pc: PC) -> None:
    pc.microphone.near = 0.06

    def go_on() -> None:
        person.wishes.put("go on")

    person = Person(pc, go_on)
    assert outcome_of(pc, person) == ""
    assert person.opened == 1 and person.shown[0].can_go_on


def test_a_press_from_before_does_not_count(pc: PC) -> None:
    person = Person(pc, pc.cancelled.set)
    person.wishes.put("check")
    assert outcome_of(pc, person) == "You stopped the test."
    assert person.opened == 1


def test_after_ten_minutes_the_fans_go_back(pc: PC) -> None:
    def wait() -> None:
        pc.clock.now += 590

    person = Person(pc, wait)
    text = outcome_of(pc, person)
    assert text.startswith("The microphone heard almost no difference.")
    assert text.endswith("The test waited 10 minutes for a better place.")


def test_says_how_long_the_fans_will_run_like_this(pc: PC) -> None:
    def wait() -> None:
        pc.clock.now += 400

    person = Person(pc, wait)
    assert outcome_of(pc, person) != ""
    minutes = [place.minutes_left for place in person.shown]
    assert minutes[0] == 10 and minutes[1] == 4 and minutes[-1] == 1
    assert minutes == sorted(minutes, reverse=True)


def test_checking_again_and_again_ends_after_ten_minutes_too(pc: PC) -> None:
    def check() -> None:
        person.wishes.put("check")

    person = Person(pc, *[check] * 100)
    started = pc.clock.now
    assert "waited 10 minutes" in outcome_of(pc, person)
    assert pc.clock.now - started < 15 * 60


def test_what_the_last_check_found_is_said_as_such(pc: PC) -> None:
    pc.microphone.near = 0.06
    person = Person(pc, pc.cancelled.set)
    outcome_of(pc, person)
    assert person.found.startswith(
        "At the last check, the fans stood out from your room by "
    )
    assert person.found.endswith("Good is 15 dB or more.")


def test_without_anybody_to_press_it_ends_as_before(pc: PC) -> None:
    ended = pc.failure()
    assert str(ended).startswith("The microphone heard almost no difference.")
    assert ended.by_microphone
    assert not any(p.stage == "place" for p in pc.progress)
    assert ended.result is not None
    assert set(ended.result.spectra) == {"full speed", "room"}


def test_a_fancontrol_that_hangs_ends_the_guide_too(pc: PC) -> None:
    def hang() -> None:
        pc.link.frozen = True

    person = Person(pc, hang)
    assert outcome_of(pc, person) == "FanControl has stopped responding."
