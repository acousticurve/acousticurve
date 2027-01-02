"""Checking the microphone's position alone: the first part of a sound test, with the
same protection, and without a result."""

import math
from collections.abc import Callable

import pytest
from fake_link import FakeMicrophone, Heat, simulated_fan
from test_find_place import FAR, Person
from test_soundtest import PC

from acousticurve.analysis import Recording
from acousticurve.audio.capture import MicrophoneError
from acousticurve.dsp.airflow import Airflow
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.thresholds import Thresholds
from acousticurve.fancontrol.model import Readings, TooWarmError
from acousticurve.fancontrol.warmth import ended_by_heat
from acousticurve.measure import soundtest
from acousticurve.measure.model import STOPPED, Progress, SoundTestError
from acousticurve.measure.placement import Placement
from acousticurve.measure.soundtest import CheckedPlace, place_range

USABLE = 0.15
"""The fans are heard well enough for the test, but not well."""


@pytest.fixture
def pc(monkeypatch: pytest.MonkeyPatch) -> PC:
    monkeypatch.setattr(soundtest, "_SLEPT_S", math.inf)
    return PC([simulated_fan("Exhaust"), simulated_fan("Intake")])


def check(pc: PC, person: Person | None = None) -> CheckedPlace:
    person = person or Person(pc)
    found = pc.sound_test(person.wishes).check_place(person.see, pc.cancelled)
    assert pc.link.ended == 1
    return found


def failure(pc: PC, person: Person | None = None) -> SoundTestError:
    person = person or Person(pc)
    with pytest.raises(SoundTestError) as caught:
        pc.sound_test(person.wishes).check_place(person.see, pc.cancelled)
    assert pc.link.ended == 1
    assert caught.value.result is None, "nothing to save"
    return caught.value


def presses(pc: PC, person: Person) -> Callable[[], None]:
    return lambda: person.wishes.put("check")


def test_a_good_place_ends_after_the_first_part(pc: PC) -> None:
    person = Person(pc)
    found = check(pc, person)
    assert found.placement.verdict == "good" and found.ended == ""
    assert person.stages == [
        "countdown",
        "position",
        "microphone",
        "flush",
        "room",
        "restoring",
    ]
    assert {percent for _, _, percent in pc.link.commands} == {0, 100}
    assert pc.link.holds_others


def test_what_is_known_so_far_comes_with_the_progress(pc: PC) -> None:
    seen: list[Progress] = []
    found = pc.sound_test(None).check_place(seen.append, pc.cancelled)
    known = [p.so_far for p in seen if p.so_far is not None]
    assert [s.recording for s in known][:2] == [True, False]
    assert all(s.place is None for s in known if s.room is None)
    assert known[-1].place == found.placement
    assert known[-1].full is not None and known[-1].room is not None
    recording = {p.stage for p in seen if p.so_far is not None and p.so_far.recording}
    assert recording == {"microphone", "room"}


def test_a_repeat_after_a_noise_is_known(pc: PC) -> None:
    pc.microphone.spoiled = {1}
    seen: list[Progress] = []
    pc.sound_test(None).check_place(seen.append, pc.cancelled)
    again = {p.so_far.again for p in seen if p.so_far is not None}
    assert again == {"", "There was a noise. This is being recorded again."}
    assert seen[-1].so_far is not None and seen[-1].so_far.again == ""


def test_it_takes_as_long_as_people_were_told(pc: PC) -> None:
    check(pc)
    shortest, longest = (round(s / 60) for s in place_range(pc.plan))
    assert shortest <= round(pc.clock.now / 60) <= longest


def test_a_place_that_is_usable_ends_it_as_well(pc: PC) -> None:
    """Else the fans stay at full speed, and it looks as if the check hangs."""
    pc.microphone.near = USABLE
    person = Person(pc)
    found = check(pc, person)
    assert person.opened == 0
    assert found.placement.verdict == "usable" and found.ended == ""


def test_clipping_and_an_uneven_sound_end_it_as_well(pc: PC) -> None:
    """Loud enough, so there is nothing that the bar could show."""
    pc.microphone.volume = 150
    pc.microphone.spoiled = {*range(1, 4)}
    person = Person(pc)
    place = check(pc, person).placement
    assert place.verdict == "usable" and person.opened == 0


def test_a_webcam_in_the_air_of_a_fan_gives_the_fans_back(
    pc: PC, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What a real one had. The fans ran on, beside the words that this is a good
    spot."""
    found = Placement(
        "usable",
        22.8,
        2,
        Airflow("possible", reaches_fans=False, rise_db=23.0, gusts_db=8.2),
        ("perhaps air", "too loud", "uneven sound"),
    )

    def judge(*given: object, **_: object) -> Placement:
        return found

    monkeypatch.setattr(soundtest, "judge_place", judge)
    person = Person(pc)
    assert check(pc, person) == CheckedPlace(found)
    assert person.opened == 0
    assert pc.clock.now < 2 * place_range(pc.plan)[1]


@pytest.mark.parametrize("alone", [True, False])
def test_the_guide_says_at_once_what_was_found(
    pc: PC, alone: bool, caplog: pytest.LogCaptureFixture
) -> None:
    """The log too. And nothing looks stuck, as the fans are said to run on purpose."""
    caplog.set_level("INFO")
    pc.microphone.near = FAR
    shown: list[Progress] = []
    person = Person(pc, pc.cancelled.set)

    def see(progress: Progress) -> None:
        person.see(progress)
        if progress.stage == "place":
            shown.append(progress)

    test = pc.sound_test(person.wishes)
    if alone:
        test.check_place(see, pc.cancelled)
    else:
        with pytest.raises(SoundTestError, match=STOPPED):
            test.run(see, pc.cancelled)
    first = shown[0]
    assert first.message == "The fans are too quiet at this position"
    assert first.detail.startswith(
        "The check is finished, but this position is not good enough yet. Move the "
    )
    assert "At the last check, the fans were" in first.detail
    assert "full speed" not in first.detail, "that is said apart from the result"
    assert first.place is not None and first.place.minutes_left == 10
    assert (
        f"{first.message}. {first.detail} The selected fans run at full speed on "
        "purpose while you move the microphone, for 10 more minutes at most."
    ) in caplog.messages


@pytest.mark.parametrize("alone", [True, False])
def test_says_not_to_move_the_microphone_until_it_is_checked(
    pc: PC, alone: bool
) -> None:
    """In every phase, also when a position is checked again or a noise spoiled the
    recording, but not while people are to move it."""
    shown: list[Progress] = []
    person = Person(pc)
    pc.microphone.near = FAR

    def move() -> None:
        pc.microphone.near = 1.0
        person.wishes.put("check")

    person.acts = [move]

    def see(progress: Progress) -> None:
        person.see(progress)
        shown.append(progress)

    test = pc.sound_test(person.wishes)
    if alone:
        test.check_place(see, pc.cancelled)
    else:
        test.run(see, pc.cancelled)
    still = "Leave the microphone where it is now."
    first_fan = next((i for i, p in enumerate(shown) if p.fan), len(shown))
    stages = ("microphone", "flush", "room")
    checks = [p for p in shown[:first_fan] if p.stage in stages]
    assert {p.stage for p in checks} == {*stages}
    assert {p.message for p in checks} >= {"Checking this position"}
    for progress in checks:
        assert progress.detail.startswith(still)
        assert progress.detail.count("Leave the microphone") == 1
    others = [p for p in shown if p not in checks]
    assert others and not any(still in p.detail for p in others)


def test_a_recording_that_noise_spoiled_still_says_not_to_move_it(
    pc: PC, monkeypatch: pytest.MonkeyPatch
) -> None:
    unspoiled = iter([False])

    def first_spoiled(_recording: Recording, _th: Thresholds) -> bool:
        return next(unspoiled, True)

    monkeypatch.setattr(soundtest, "is_unspoiled", first_spoiled)
    shown: list[Progress] = []
    pc.sound_test(None).check_place(shown.append, pc.cancelled)
    again = [p for p in shown if p.stage == "room" and "(repeat)" in p.message]
    assert again
    for progress in again:
        assert progress.detail.startswith("Leave the microphone where it is now.")


def test_the_test_itself_still_goes_on_where_it_is_usable(pc: PC) -> None:
    pc.microphone.near = USABLE
    person = Person(pc)
    result = pc.sound_test(person.wishes).run(person.see, pc.cancelled)
    assert person.opened == 0 and len(result.profile.fans) == 2


def test_people_can_check_as_often_as_they_like(pc: PC) -> None:
    pc.microphone.near = FAR
    person = Person(pc)
    person.acts = [presses(pc, person)] * 3 + [pc.cancelled.set]
    found = check(pc, person)
    assert person.opened == 4
    assert found.ended == STOPPED and found.placement.verdict == "not usable"


def test_nobody_can_go_on_from_a_check(pc: PC) -> None:
    pc.microphone.near = FAR

    def go_on() -> None:
        person.wishes.put("go on")

    person = Person(pc, go_on, pc.cancelled.set)
    check(pc, person)
    assert person.opened == 2
    assert not any(place.can_go_on for place in person.shown)


def test_from_a_bad_place_to_a_usable_one(pc: PC) -> None:
    pc.microphone.near = FAR

    def move() -> None:
        pc.microphone.near = USABLE
        person.wishes.put("check")

    person = Person(pc, move)
    found = check(pc, person)
    assert person.opened == 1 and found.placement.verdict == "usable"


def test_stopped_before_anything_is_known(pc: PC) -> None:
    pc.microphone.after(0, pc.cancelled.set)
    assert str(failure(pc)) == STOPPED


def test_after_ten_minutes_the_fans_go_back(pc: PC) -> None:
    def wait() -> None:
        pc.clock.now += 540  # so that a minute of looking is left

    pc.microphone.near = FAR
    person = Person(pc, wait)
    started = pc.clock.now
    found = check(pc, person)
    assert found.placement.verdict == "not usable"
    assert pc.clock.now - started > 600
    assert "10 minutes" in found.ended
    assert pc.clock.now < 600 + 2 * place_range(pc.plan)[1]


def test_a_muted_microphone_ends_it(pc: PC) -> None:
    pc.microphone.volume = 0
    error = failure(pc)
    assert error.by_microphone and error.fans_back


@pytest.mark.parametrize("in_guide", [False, True])
def test_heat_gives_the_fans_back(
    pc: PC, in_guide: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FanControl's connection tells of a part that got too hot."""

    def hot() -> Readings:
        (cpu,) = pc.link.temperatures()
        raise TooWarmError(ended_by_heat(cpu), cpu, 95)

    def heat() -> None:
        monkeypatch.setattr(pc.link, "read", hot)

    pc.microphone.near = FAR
    if not in_guide:
        pc.microphone.after(0, heat)
    assert "the CPU got too hot" in str(failure(pc, Person(pc, heat)))


def test_a_pc_that_cannot_do_without_its_fans_ends_it(pc: PC) -> None:
    """The guard speeds them up each time they are to stand still."""

    def guard(fan: str, percent: float) -> float:
        pc.link.cpu_c = 82 if percent == 0 else 45
        return max(percent, 60)

    pc.link.guard = guard
    person = Person(pc)
    assert "the CPU got too hot" in str(failure(pc, person))
    assert person.stages.count("flush") == 3


@pytest.mark.parametrize("in_guide", [False, True])
def test_a_microphone_that_is_gone_gives_the_fans_back(
    pc: PC, in_guide: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    def gone(self: FakeMicrophone, seconds: float) -> tuple[Floats, int]:
        raise MicrophoneError("Desk Mic stopped. Was it unplugged?")

    def unplug() -> None:
        monkeypatch.setattr(FakeMicrophone, "record", gone)

    pc.microphone.near = FAR
    if not in_guide:
        unplug()
    error = failure(pc, Person(pc, unplug))
    assert error.by_microphone and "unplugged" in str(error)


@pytest.mark.parametrize("in_guide", [False, True])
def test_a_fancontrol_that_hangs_gives_the_fans_back(pc: PC, in_guide: bool) -> None:
    def hang() -> None:
        pc.link.frozen = True

    pc.microphone.near = FAR
    if not in_guide:
        pc.microphone.after(0, hang)
    assert "stopped responding" in str(failure(pc, Person(pc, hang)))


def test_says_when_the_fans_do_not_come_back(pc: PC) -> None:
    pc.link.never_ends = True
    error = failure(pc)
    assert not error.fans_back


def test_a_stop_in_the_guide_does_not_hide_that_the_fans_are_lost(pc: PC) -> None:
    pc.microphone.near = FAR
    pc.link.never_ends = True
    assert not failure(pc, Person(pc, pc.cancelled.set)).fans_back


def test_a_pc_that_slept_is_named_as_the_reason() -> None:
    pc = PC([simulated_fan("Exhaust")])

    def sleep() -> None:
        pc.clock.now += 3600

    pc.microphone.near = FAR
    assert "went to sleep" in str(failure(pc, Person(pc, sleep)))


def test_something_unexpected_gives_the_fans_back(
    pc: PC, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*given: object, **_: object) -> None:
        raise ZeroDivisionError

    monkeypatch.setattr(soundtest, "judge_place", fail)
    with pytest.raises(ZeroDivisionError):
        pc.sound_test(None).check_place(pc.progress.append, pc.cancelled)
    assert pc.link.ended == 1


def test_a_pc_that_heats_up_while_its_fans_stand_still_is_cooled_first(pc: PC) -> None:
    pc.link.heat, pc.link.cpu_c = Heat(watts=56), 60
    check(pc)
    assert pc.link.warmest_c < 90


def test_a_sound_test_works_right_after_it_and_the_other_way_round(pc: PC) -> None:
    check(pc)
    pc.link.ended = 0
    assert len(pc.run().profile.fans) == 2
    pc.link.ended = 0
    assert check(pc).placement.verdict == "good"
