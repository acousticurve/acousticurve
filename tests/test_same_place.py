"""A sound test that goes on from a check of the position: people have said that the
microphone is still in the same place."""

import math
from dataclasses import replace

import pytest
from fake_link import simulated_fan
from test_check_place import USABLE
from test_find_place import FAR, NEAR, Person
from test_soundtest import PC

from acousticurve.measure import soundtest
from acousticurve.measure.model import (
    STOPPED,
    HeardBefore,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
)
from acousticurve.measure.soundtest import estimate_range, estimate_seconds
from acousticurve.profile.store import Profile

HARDLY = 0.06
"""The fans are only heard a little."""


@pytest.fixture
def pc(monkeypatch: pytest.MonkeyPatch) -> PC:
    monkeypatch.setattr(soundtest, "_SLEPT_S", math.inf)
    return two_fans(PC([simulated_fan("Exhaust")]).percents)


def two_fans(percents: tuple[float, ...]) -> PC:
    exhaust, intake = simulated_fan("Exhaust"), simulated_fan("Intake")
    exhaust.hums_at = (50, 55)
    intake.blades = 7
    return PC([exhaust, intake], percents)


def learnt(pc: PC, person: Person | None = None) -> list[HeardBefore]:
    """What a check of the position leaves for the test."""
    person = person or Person(pc)
    found: list[HeardBefore] = []
    pc.plan = replace(pc.plan, on_heard=found.append)
    pc.sound_test(person.wishes).check_place(person.see, pc.cancelled)
    pc.cancelled.clear()
    pc.link.ended = 0
    return found


def again(pc: PC, heard: HeardBefore, person: Person | None = None) -> SoundTestResult:
    pc.plan = replace(pc.plan, heard=heard)
    person = person or Person(pc)
    result = pc.sound_test(person.wishes).run(person.see, pc.cancelled)
    assert pc.link.ended == 1
    return result


def verdicts(profile: Profile) -> list[object]:
    return [
        (
            fan.name,
            [(round(bad.low_percent), round(bad.high_percent)) for bad in fan.bad],
            [step.percent for step in fan.steps],
            [step.at_background for step in fan.steps],
            fan.notes,
            fan.alone,
        )
        for fan in profile.fans
    ]


def test_the_results_are_those_of_a_whole_test() -> None:
    every = SoundTestPlan(()).percents
    whole = two_fans(every).run().profile
    pc = two_fans(every)
    (heard,) = learnt(pc)
    short = again(pc, heard).profile
    assert verdicts(short) == verdicts(whole)
    assert short.fans[0].bad, "it hums"
    assert whole.full_speed_db is not None and short.full_speed_db is not None
    assert abs(short.full_speed_db - whole.full_speed_db) < 1
    for one, other in zip(short.fans, whole.fans, strict=True):
        for step, same in zip(one.steps, other.steps, strict=True):
            assert abs(step.level_db - same.level_db) < 2
    assert short.ended is None and short.remaining == []


def test_a_cool_pc_goes_straight_to_the_background_noise(pc: PC) -> None:
    (heard,) = learnt(pc)
    before, commands = pc.clock.now, len(pc.link.commands)
    person = Person(pc)
    result = again(pc, heard, person)
    assert person.stages[:3] == ["countdown", "room", "step"]
    first = [percent for _, _, percent in pc.link.commands[commands : commands + 4]]
    assert first == [100, 100, 0, 0], "only taken over, as FanControl always is"
    assert {"room", "full speed"} <= {*result.spectra}
    assert pc.clock.now - before < estimate_range(pc.plan)[1]


def test_a_warm_pc_is_cooled_first(pc: PC) -> None:
    (heard,) = learnt(pc)
    pc.link.cpu_c = 76
    person = Person(pc)
    again(pc, heard, person)
    assert person.stages[:4] == ["countdown", "flush", "room", "step"]


def test_it_is_told_as_shorter() -> None:
    plan = SoundTestPlan(("a", "b"))
    pc = two_fans((30, 45, 60))
    (heard,) = learnt(pc)
    short = replace(plan, heard=heard)
    assert estimate_seconds(plan) - estimate_seconds(short) >= 40
    assert estimate_range(short)[1] == estimate_range(plan)[1], "if the PC is warm"


def test_the_background_is_recorded_again(pc: PC) -> None:
    (heard,) = learnt(pc)
    quiet = again(pc, heard).profile.room_db
    pc.link.ended = 0
    pc.microphone.room = 2
    louder = again(pc, heard).profile.room_db
    assert quiet is not None and louder is not None
    assert 4 < louder - quiet < 8


def test_a_louder_background_opens_the_guide_with_the_reason(pc: PC) -> None:
    (heard,) = learnt(pc)
    pc.microphone.room = 30

    def switch_it_off() -> None:
        pc.microphone.room = 1
        person.wishes.put("check")

    person = Person(pc, switch_it_off)
    result = again(pc, heard, person)
    assert person.opened == 1 and len(result.profile.fans) == 2
    assert person.reasons[0].startswith(
        "The background noise is louder than when the position was checked."
    )


def test_an_accepted_position_does_not_open_the_guide_again(pc: PC) -> None:
    pc.microphone.near = HARDLY

    def go_on() -> None:
        person.wishes.put("go on")

    person = Person(pc, go_on)
    found: list[HeardBefore] = []
    pc.plan = replace(pc.plan, on_heard=found.append)
    pc.sound_test(person.wishes).run(person.see, pc.cancelled)
    assert person.opened == 1 and len(found) == 1 and not found[0].usable
    pc.link.ended = 0
    second = Person(pc)
    again(pc, found[0], second)
    assert second.opened == 0


def test_an_accepted_position_that_hears_nothing_now_does(pc: PC) -> None:
    pc.microphone.near = HARDLY
    person = Person(pc)
    person.acts = [lambda: person.wishes.put("go on")]
    found: list[HeardBefore] = []
    pc.plan = replace(pc.plan, on_heard=found.append)
    pc.sound_test(person.wishes).run(person.see, pc.cancelled)
    pc.link.ended = 0
    pc.microphone.room = 30
    second = Person(pc, pc.cancelled.set)
    with pytest.raises(SoundTestError, match=STOPPED):
        again(pc, found[0], second)
    assert second.opened == 1


def test_a_usable_position_counts_although_people_stopped_the_check(pc: PC) -> None:
    pc.microphone.near = USABLE
    (heard,) = learnt(pc, Person(pc, pc.cancelled.set))
    assert heard.usable
    person = Person(pc)
    again(pc, heard, person)
    assert person.opened == 0


def test_a_bad_position_leaves_nothing(pc: PC) -> None:
    pc.microphone.near = FAR
    assert learnt(pc, Person(pc, pc.cancelled.set)) == []


def test_only_the_last_position_counts(pc: PC) -> None:
    pc.microphone.near = USABLE

    def move() -> None:
        pc.microphone.near = NEAR
        person.wishes.put("check")

    person = Person(pc, move)
    (heard,) = learnt(pc, person)
    at_first = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    at_first.microphone.near = USABLE
    (weaker,) = learnt(at_first, Person(at_first, at_first.cancelled.set))
    level = heard.recording.loudness.level_db
    assert level > weaker.recording.loudness.level_db + 6


def test_what_follows_the_fans_is_taken_over(pc: PC) -> None:
    """Such as a fan on a splitter that FanControl shows by itself. It moves along with
    the tested one, which is no disturbance."""
    other = simulated_fan("Second exhaust")
    pc.link.card = other

    def follow(fan: str, percent: float) -> float:
        if fan == "/exhaust":
            other.percent = percent
        return percent

    pc.link.guard = follow
    (heard,) = learnt(pc)
    assert heard.linked == {"Second exhaust"}
    for fan in again(pc, heard).profile.fans:
        assert not any("changed speed" in note for note in fan.notes)
    pc.link.ended = 0
    unknown = again(pc, replace(heard, linked=frozenset())).profile.fans
    assert any("changed speed" in note for fan in unknown for note in fan.notes)


def test_a_stop_gives_the_fans_back_there_too(pc: PC) -> None:
    (heard,) = learnt(pc)
    pc.microphone.after(0, pc.cancelled.set)
    pc.plan = replace(pc.plan, heard=heard)
    assert pc.fails() == STOPPED


def test_without_what_was_heard_the_test_begins_as_ever(pc: PC) -> None:
    person = Person(pc)
    pc.sound_test(person.wishes).run(person.see, pc.cancelled)
    assert person.stages[:4] == ["countdown", "microphone", "flush", "room"]
