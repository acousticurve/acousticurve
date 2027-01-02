"""People position the microphone while the fans run, and only then it is recorded."""

import math
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
import pytest
from fake_link import FakeMicrophone, Heat, simulated_fan
from placement_sounds import RATE, Air, moving_air
from test_check_place import check, failure
from test_find_place import FAR, NEAR, Person, outcome_of
from test_soundtest import PC

from acousticurve.audio.capture import MicrophoneError
from acousticurve.dsp.arrays import Floats
from acousticurve.measure import soundtest
from acousticurve.measure.miccheck import NO_SOUND
from acousticurve.measure.model import STOPPED, Progress, Wish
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


@dataclass(frozen=True)
class Stop:
    """When the fans stopped for the background."""

    after_s: float
    """They were asked for full speed."""
    cpu_c: float
    fell_c: float
    """In the 15 seconds before it."""


def stop_of(
    load_w: Callable[[float], float],
    near: float,
    *,
    positions: bool,
    sound: Callable[[PC, Floats, bool], Floats] | None = None,
) -> Stop:
    """In a small PC with a program that makes it warm now and then."""
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    pc.link.heat, pc.link.cpu_c = Heat(40, joules_per_c=60, fans_w_per_c=3), 45
    pc.link.load_w, pc.microphone.near = load_w, near
    if sound is not None:
        pc.microphone.sound = lambda samples, is_look: sound(pc, samples, is_look)
    test = pc.sound_test(Person(pc).wishes if positions else None)
    seen: list[tuple[float, float]] = []

    def read() -> None:
        test._read()
        seen.append((pc.clock.now, pc.link.cpu_c))

    pc.microphone.meanwhile = read

    def see(progress: Progress) -> None:
        seen.append((pc.clock.now, pc.link.cpu_c))

    test.check_place(see, pc.cancelled)
    begins = pc.link.commands[0][0]
    stops = next(now for now, _, percent in pc.link.commands if percent == 0)

    def celsius(at_s: float) -> float:
        return [c for now, c in seen if now <= at_s][-1]

    warm = celsius(stops)
    return Stop(stops - begins, warm, celsius(stops - 15) - warm)


@pytest.mark.parametrize("near", [NEAR, HEARD_A_LITTLE])
@pytest.mark.parametrize(("from_s", "to_s"), [(13, 20), (14, 32), (20, 40)], ids=str)
def test_a_load_that_comes_and_goes_does_not_stop_warm_fans(
    from_s: float, to_s: float, near: float
) -> None:
    """It compared with before the load: "no warmer than then" was enough."""

    def load(now: float) -> float:
        return 120 if from_s <= now < to_s else 0

    before = stop_of(load, near, positions=False)
    now = stop_of(load, near, positions=True)
    assert now.after_s >= before.after_s - 1
    assert now.cpu_c <= before.cpu_c + 0.5
    assert now.fell_c <= 0.6 or now.after_s >= 119


def test_after_the_last_move_the_pc_is_cooled_all_the_same() -> None:
    def sound(pc: PC, samples: Floats, is_look: bool) -> Floats:
        if not is_look and pc.microphone.takes < 3:
            times = (0.3, 3, 0.3)[pc.microphone.takes]
            samples[len(samples) // 2 :] *= times
            pc.microphone.near *= times
        return samples

    def load(now: float) -> float:
        return 120 if now < 60 else 0

    now = stop_of(load, NEAR, positions=True, sound=sound)
    assert now.fell_c <= 0.6 or now.after_s >= 119


def test_time_for_the_position_is_taken_off_the_ten_minutes(pc: PC) -> None:
    pc.microphone.near = FAR

    def later() -> None:
        pc.clock.now += 300

    pc.microphone.after_looks(5 + 8, later)
    person = Person(pc, pc.cancelled.set)
    check(pc, person)
    assert person.shown[0].minutes_left <= 5


def test_a_sound_that_is_never_still_waits_45_seconds(pc: PC) -> None:
    def sound(samples: Floats, is_look: bool) -> Floats:
        assert pc.clock.now < 200, "it waits for ever"
        up_db = 6 * np.sin(2 * np.pi * pc.clock.now / 7) if is_look else 0
        return samples * 10 ** (up_db / 20)

    pc.microphone.sound = sound
    pc.microphone.near = HEARD_A_LITTLE
    began: dict[str, float] = {}

    def see(progress: Progress) -> None:
        began.setdefault(progress.stage, pc.clock.now)

    pc.sound_test(Person(pc).wishes).check_place(see, pc.cancelled)
    assert 45 <= began["microphone"] - began["position"] <= 45 + 11


def test_another_fan_that_changes_while_it_records_is_no_move(pc: PC) -> None:
    card = pc.link.card = simulated_fan("Card fan")
    card.full_rpm, card.percent, card.rpm = 3000, 20, 600
    moved_in(pc, {0}, near=0.3)
    pc.microphone.after(0, lambda: setattr(card, "percent", 60))
    person = Person(pc)
    test = pc.sound_test(person.wishes)
    pc.microphone.meanwhile = test._read
    test.check_place(person.see, pc.cancelled)
    assert person.stages.count("microphone") == 1


def test_another_fan_that_runs_for_some_seconds_is_no_move(pc: PC) -> None:
    """It was one as soon as that fan stood still again."""
    pc.link.heat, pc.link.cpu_c = Heat(20, joules_per_c=900), 60
    card = pc.link.card = simulated_fan("Card fan")
    card.full_rpm, card.percent, card.rpm = 4000, 0, 0
    person = Person(pc)

    def see(progress: Progress) -> None:
        if progress.stage == "flush" and person.stages[-1] != "flush":
            card.percent = 100
            at = pc.microphone.looks
            pc.microphone.after_looks(16, lambda: setattr(card, "percent", 0))
            assert at
        person.see(progress)

    pc.sound_test(person.wishes).check_place(see, pc.cancelled)
    assert person.stages == ONCE


@pytest.mark.parametrize("wish", ["check", "go on"])
def test_a_press_counts_although_it_is_moved_while_it_records(
    pc: PC, wish: Wish
) -> None:
    """The guide waited for another press, and the test ended after ten minutes."""
    pc.microphone.near = 0.05 if wish == "go on" else FAR
    person = Person(pc, lambda: person.wishes.put(wish))
    if wish == "check":
        moved_in(pc, {2}, near=HEARD_A_LITTLE / FAR)
        assert check(pc, person).placement.verdict == "usable"
        assert pc.clock.now < 180, "nor does it wait for a press"
    else:

        def turned_up(samples: Floats, is_look: bool) -> Floats:
            if not is_look and pc.microphone.takes == 2:
                samples[len(samples) // 2 :] *= 3
                pc.microphone.after(1, lambda: setattr(pc.microphone, "volume", 3.0))
            return samples * (3 if is_look and pc.microphone.takes > 2 else 1)

        pc.microphone.sound = turned_up
        assert outcome_of(pc, person) == ""
    first = person.stages.index("place")
    assert person.stages[first:][:5] == ["place", "microphone"] * 2 + ["room"]
    assert person.opened == 2, "and no third time"


def test_a_press_before_the_guide_opened_does_not_count(pc: PC) -> None:
    pc.microphone.near = FAR
    person = Person(pc, lambda: pc.microphone.after_looks(20, pc.cancelled.set))

    def see(progress: Progress) -> None:
        if progress.stage == "room" and person.stages[-1] != "room":
            person.wishes.put("check")
        person.see(progress)

    pc.sound_test(person.wishes).check_place(see, pc.cancelled)
    assert len(person.shown) >= 20 and person.opened == 1


@pytest.mark.parametrize("keeps", [False, True])
def test_a_recording_with_a_move_in_it_is_not_used_again(pc: PC, keeps: bool) -> None:
    """A test "in the same place" would compare with it."""
    kept: list[object] = []
    pc.plan = replace(pc.plan, on_heard=kept.append)
    moves = iter([0.3, 3, 0.3])

    def sound(samples: Floats, is_look: bool) -> Floats:
        if keeps and not is_look and pc.microphone.takes < 3:
            times = next(moves)
            samples[len(samples) // 2 :] *= times
            pc.microphone.near *= times
        return samples

    pc.microphone.sound = sound
    found = check(pc)
    assert found.kept_changing == keeps
    assert len(kept) == (not keeps)


def in_late_air(pc: PC, person: Person, *, lulls: bool = False) -> None:
    """Weak air, heard only once the fans have been recorded, on a PC that cools
    slowly. lulls: until the microphone can be moved once more."""
    pc.link.heat, pc.link.cpu_c = Heat(20, joules_per_c=900), 60
    wind = moving_air(Air(-60, 4), np.random.default_rng(3), 60 * RATE)

    def sound(samples: Floats, is_look: bool) -> Floats:
        rpm = pc.link.read().rpm["/exhaust"] or 0
        if person.stages[-1] in ("countdown", "room") or not pc.microphone.takes:
            return samples
        if lulls and person.stages.count("position") == 2:
            return samples
        at = int(pc.clock.now * RATE) % (50 * RATE)
        return samples + wind[at : at + len(samples)] * (rpm > 1000)

    pc.microphone.sound = sound


def test_air_that_is_heard_late_lets_people_move_it_once_more(pc: PC) -> None:
    person = Person(pc, pc.cancelled.set)
    in_late_air(pc, person)
    left: list[float] = []

    def see(progress: Progress) -> None:
        person.see(progress)
        place = progress.place
        if person.stages.count("position") == 2 and place and place.starts_in_s:
            left.append(place.starts_in_s)

    found = pc.sound_test(person.wishes).check_place(see, pc.cancelled)
    assert person.stages[:8] == [*ONCE[:4], *ONCE[1:5]]
    assert person.stages.count("position") == 2, "only once, although it stays"
    assert person.told[person.stages.index("flush") + 1] == (
        "The microphone picked up moving air, so the fans are recorded again. Move it "
        "now if you like."
    )
    assert not found.kept_changing
    assert left[0] >= 19, "time to get up"


@pytest.mark.parametrize("then", ["nothing", "moved", "pressed"])
def test_after_the_notice_about_air_there_is_time_to_get_up(pc: PC, then: str) -> None:
    """A lull is enough for weak air to look like a good place."""
    person = Person(pc)
    in_late_air(pc, person, lulls=True)
    began: list[tuple[str, float]] = []

    def act() -> None:
        if then == "moved":
            pc.microphone.near *= 3
        elif then == "pressed":
            person.wishes.put("check")

    def see(progress: Progress) -> None:
        person.see(progress)
        if not began or began[-1][0] != progress.stage:
            began.append((progress.stage, pc.clock.now))
            if person.stages.count("position") == 2 and progress.stage == "position":
                pc.microphone.after_looks(13, act)

    pc.sound_test(person.wishes).check_place(see, pc.cancelled)
    assert person.stages == [*ONCE[:4], *ONCE[1:]]
    took_s = began[5][1] - began[4][1]
    if then == "nothing":
        assert all(p.good for p in person.positioned[-40:]), "it looks like one"
        assert 20 <= took_s <= 25
    elif then == "moved":
        assert 3 <= took_s <= 12, "it is where people want it now"
    else:
        assert took_s <= 4


def test_a_press_in_the_countdown_does_not_count(pc: PC) -> None:
    pc.microphone.near = HEARD_A_LITTLE
    person = Person(pc)
    pc.microphone.after_looks(2, lambda: person.wishes.put("check"))
    check(pc, person)
    starts = [p.starts_in_s for p in person.positioned if p.starts_in_s is not None]
    assert starts[-1] == 1, "the whole wait"


def test_a_muted_microphone_is_said_at_once(pc: PC) -> None:
    pc.microphone.volume = 0
    person = Person(pc)
    assert NO_SOUND in str(failure(pc, person))
    assert {p.advice for p in person.positioned} == {NO_SOUND}
    assert not any(p.good for p in person.positioned)


def test_a_microphone_that_is_switched_on_meanwhile_is_judged(pc: PC) -> None:
    pc.microphone.volume = 0
    pc.microphone.after_looks(5 + 16, lambda: setattr(pc.microphone, "volume", 1.0))
    person = Person(pc)
    assert check(pc, person).placement.verdict == "good"
    assert not any(p.good for p in person.positioned), "without the countdown"
    assert person.positioned[-1].advice != NO_SOUND
