"""People position the microphone while the fans run, and only then it is recorded."""

import math
from collections.abc import Callable
from dataclasses import replace

import pytest
from fake_link import FakeMicrophone, simulated_fan
from test_check_place import check, failure
from test_find_place import FAR, NEAR, Person, outcome_of
from test_soundtest import PC

from acousticurve.audio.capture import MicrophoneError
from acousticurve.dsp.arrays import Floats
from acousticurve.measure import soundtest
from acousticurve.measure.model import STOPPED, Progress
from acousticurve.measure.placement import describe

ONCE = ["countdown", "position", "microphone", "flush", "room", "restoring"]
AGAIN = [*ONCE[:3], "position", *ONCE[2:]]
HEARD_A_LITTLE = 0.15


@pytest.fixture
def pc(monkeypatch: pytest.MonkeyPatch) -> PC:
    monkeypatch.setattr(soundtest, "_SLEPT_S", math.inf)
    return PC([simulated_fan("Exhaust"), simulated_fan("Intake")])


def moved_in(pc: PC, takes: set[int], near: float) -> None:
    """In the middle of these recordings, and then it stays there."""

    def sound(samples: Floats, is_look: bool) -> Floats:
        if not is_look and pc.microphone.takes in takes:
            samples[len(samples) // 2 :] *= near
            pc.microphone.near *= near
        return samples

    pc.microphone.sound = sound


@pytest.mark.parametrize("near", [NEAR, HEARD_A_LITTLE])
def test_who_leaves_it_where_it_is_waits_no_longer_than_before(near: float) -> None:
    """Before, nobody could move it: as now where nobody can press anything. Nor is the
    PC cooled for less time."""
    took: list[float] = []
    for with_people in (False, True):
        pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
        pc.microphone.near = near
        person = Person(pc)
        test = pc.sound_test(person.wishes if with_people else None)
        test.check_place(person.see, pc.cancelled)
        took.append(pc.clock.now)
        assert len(pc.microphone.heard) == 2
    assert person.stages == ONCE
    assert took[0] - 0.5 <= took[1] <= took[0] + (1 if near == NEAR else 8)


def test_a_good_place_goes_on_after_three_seconds(pc: PC) -> None:
    person = Person(pc)
    assert check(pc, person).placement.verdict == "good"
    starts = [p.starts_in_s for p in person.positioned if p.starts_in_s is not None]
    assert starts and max(starts) <= 3 and person.positioned[-1].good
    assert all(p.at_least and not p.can_go_on for p in person.positioned)


def test_any_other_place_leaves_time_to_get_up(pc: PC) -> None:
    pc.microphone.near = HEARD_A_LITTLE
    person = Person(pc)
    check(pc, person)
    starts = [p.starts_in_s for p in person.positioned if p.starts_in_s is not None]
    assert starts[0] == 20 and starts[-1] == 1
    assert starts == sorted(starts, reverse=True)
    assert len(starts) >= 17 / soundtest._GUIDE_PART_S


def test_the_wait_begins_again_when_it_is_moved(pc: PC) -> None:
    pc.microphone.near = FAR
    pc.microphone.after_looks(5 + 48, lambda: setattr(pc.microphone, "near", 0.1))
    person = Person(pc)
    check(pc, person)
    starts = [p.starts_in_s for p in person.positioned if p.starts_in_s is not None]
    lowest = starts.index(min(starts[:45]))
    assert 8 <= starts[lowest] <= 12
    assert max(starts[lowest:]) == 20


def test_moved_before_the_recording_it_is_judged_where_it_is(pc: PC) -> None:
    """In the first version, this said "not good enough", about the place before."""
    pc.microphone.near = FAR
    pc.microphone.after_looks(5 + 24, lambda: setattr(pc.microphone, "near", NEAR))
    person = Person(pc)
    assert check(pc, person).placement.verdict == "good"
    assert person.stages == ONCE and person.opened == 0


def test_moved_while_it_records_it_records_again(pc: PC) -> None:
    pc.microphone.near = HEARD_A_LITTLE
    moved_in(pc, {0}, near=6)
    person = Person(pc)
    found = check(pc, person)
    assert person.stages == AGAIN
    assert person.told[3] == (
        "The sound changed, as if the microphone was moved, so the fans are recorded "
        "again. Move it now if you like."
    )
    there = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    there.microphone.near = 6 * HEARD_A_LITTLE
    expected = check(there).placement
    assert found.placement.verdict == expected.verdict == "good"
    assert abs(found.placement.stands_out_db - expected.stands_out_db) < 1
    assert not found.kept_changing


def test_moved_while_the_pc_still_cools_it_records_again(pc: PC) -> None:
    person = Person(pc)

    def see(progress: Progress) -> None:
        person.see(progress)
        if progress.stage == "flush":
            pc.microphone.near = 0.3

    found = pc.sound_test(person.wishes).check_place(see, pc.cancelled)
    assert person.stages[:6] == [*ONCE[:4], "position", "microphone"]
    assert person.stages[-3:] == ["flush", "room", "restoring"]
    assert found.placement.stands_out_db < 20
    commands = [percent for _, _, percent in pc.link.commands]
    assert commands == [100, 100, 0, 0], "no fan changed its speed for that"


def test_a_sound_that_keeps_changing_traps_nobody(pc: PC) -> None:
    moves = iter([0.3, 3, 0.3, 3, 0.3, 3])

    def sound(samples: Floats, is_look: bool) -> Floats:
        if not is_look and pc.microphone.takes < 6:
            times = next(moves)
            samples[len(samples) // 2 :] *= times
            pc.microphone.near *= times
        return samples

    pc.microphone.sound = sound
    person = Person(pc)
    found = check(pc, person)
    assert person.stages.count("microphone") == 3
    assert found.kept_changing
    assert pc.clock.now < 180
    assert "If you have moved the microphone since" in person.told[-2]


def test_a_sound_that_is_never_still_does_not_either(pc: PC) -> None:
    def sound(samples: Floats, is_look: bool) -> Floats:
        return (
            samples * (1 if pc.microphone.looks // 6 % 2 else 3) if is_look else samples
        )

    pc.microphone.sound = sound
    person = Person(pc)
    check(pc, person)
    assert person.stages.count("position") <= 3
    assert pc.clock.now < 240


def test_the_button_goes_on_at_once(pc: PC) -> None:
    pc.microphone.near = HEARD_A_LITTLE
    person = Person(pc)
    pc.microphone.after_looks(5 + 4, lambda: person.wishes.put("check"))
    found = check(pc, person)
    assert len(person.positioned) <= 7
    assert person.stages == ONCE and found.placement.verdict == "usable"


def test_another_fan_that_gets_faster_is_no_move(pc: PC) -> None:
    """Such as that of a graphics card in a PC that gets warmer."""
    card = pc.link.card = simulated_fan("Card fan")
    card.full_rpm, card.percent, card.rpm = 3000, 0, 0

    def speed_up() -> None:
        card.percent = 100

    pc.microphone.after(0, speed_up)
    person = Person(pc)

    def see(progress: Progress) -> None:
        person.see(progress)
        if progress.stage == "room":
            card.percent = 0

    pc.sound_test(person.wishes).check_place(see, pc.cancelled)
    assert person.stages == ONCE


def test_a_fade_before_the_recording_is_found_too(pc: PC) -> None:
    """As before, when the recording began as soon as the fans were fast."""
    fast_at: list[float] = []

    def fade(samples: Floats, is_look: bool) -> Floats:
        if pc.link.read().rpm["/exhaust"] == pytest.approx(1500, abs=15):
            fast_at.append(pc.clock.now)
            return samples * 10 ** (
                -6 * (1 - math.exp(-(pc.clock.now - fast_at[0]))) / 20
            )
        return samples

    pc.microphone.sound = fade
    found = check(pc)
    assert "fades" in found.placement.findings
    assert any(
        "fades out steady sounds" in t for t in describe(found.placement, "webcam")
    )


def test_the_guide_goes_on_by_itself_too(pc: PC) -> None:
    pc.microphone.near = FAR
    person = Person(pc)
    person.acts = [
        lambda: pc.microphone.after_looks(
            12, lambda: setattr(pc.microphone, "near", NEAR)
        )
    ]
    assert check(pc, person).placement.verdict == "good"
    assert person.opened == 1 and person.wishes.empty()
    assert person.shown[-1].good and person.shown[-1].starts_in_s is None


def test_the_guide_does_not_start_over_when_it_is_moved(pc: PC) -> None:
    pc.microphone.near = FAR
    person = Person(pc, lambda: person.wishes.put("check"))
    moved_in(pc, {2}, near=100)
    assert check(pc, person).placement.verdict == "good"
    first = person.stages.index("place")
    assert person.stages[first:] == [
        "place",
        "microphone",
        "place",
        "microphone",
        *ONCE[4:],
    ]
    assert "The sound changed" in person.reasons[1]


def stop(pc: PC, _: pytest.MonkeyPatch) -> None:
    pc.cancelled.set()


def unplug(_: PC, monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(self: FakeMicrophone, seconds: float) -> tuple[Floats, int]:
        raise MicrophoneError("Desk Mic stopped. Was it unplugged?")

    monkeypatch.setattr(FakeMicrophone, "record", gone)


def hang(pc: PC, _: pytest.MonkeyPatch) -> None:
    pc.link.frozen = True


@pytest.mark.parametrize("stage", ["position", "flush"])
@pytest.mark.parametrize(
    ("act", "said"),
    [(stop, STOPPED), (unplug, "unplugged"), (hang, "stopped responding")],
    ids=["stop", "unplugged", "hangs"],
)
def test_whatever_ends_it_the_fans_are_restored(
    pc: PC,
    stage: str,
    act: Callable[[PC, pytest.MonkeyPatch], None],
    said: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pc.microphone.near = HEARD_A_LITTLE
    person = Person(pc)
    see = person.see

    def then(progress: Progress) -> None:
        see(progress)
        if progress.stage == stage and (stage == "flush" or person.positioned[4:]):
            act(pc, monkeypatch)

    monkeypatch.setattr(person, "see", then)
    error = failure(pc, person)
    assert said in str(error) and error.fans_back


def test_unplugged_in_the_countdown_no_fan_changes(
    pc: PC, monkeypatch: pytest.MonkeyPatch
) -> None:
    unplug(pc, monkeypatch)
    assert failure(pc).by_microphone
    assert pc.link.commands == []


def test_the_sound_test_measures_the_same() -> None:
    def measured(*, positions: bool) -> list[float]:
        pc = PC([simulated_fan("Exhaust")])
        test = pc.sound_test(Person(pc).wishes if positions else None)
        (fan,) = test.run(pc.progress.append, pc.cancelled).profile.fans
        return [step.level_db for step in fan.steps]

    for one, other in zip(
        measured(positions=True), measured(positions=False), strict=True
    ):
        assert abs(one - other) < 0.5


def test_time_for_the_position_does_not_count_against_the_test(pc: PC) -> None:
    pc.plan = replace(pc.plan, fans=pc.plan.fans[:1])
    pc.microphone.near = HEARD_A_LITTLE
    pc.microphone.after_looks(20, lambda: setattr(pc.clock, "now", pc.clock.now + 2000))
    person = Person(pc)
    assert outcome_of(pc, person) == ""
    assert not person.slow
