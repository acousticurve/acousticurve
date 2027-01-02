"""After the last fan, the sound test runs two at a time to hear whether they pulse."""

import threading
from collections.abc import Sequence
from dataclasses import replace
from itertools import combinations, pairwise
from queue import SimpleQueue
from typing import override

import numpy as np
import pytest
from fake_link import FakeMicrophone, simulated_fan
from test_soundtest import PC

from acousticurve.audio.capture import MicrophoneError
from acousticurve.dsp.arrays import Floats
from acousticurve.fancontrol.model import Readings
from acousticurve.measure.model import Progress, SoundTestError, Wish
from acousticurve.measure.soundtest import (
    estimate_range,
    pair_count,
    pairs_seconds,
)
from acousticurve.pairs import Meeting, Pulses, pulsing

FANS = "/front", "/middle"
PERCENTS = tuple(float(p) for p in range(40, 101, 10))


def three_fans(*, has_speed_signal: bool = True) -> PC:
    """Two alike, and one so slow that no tone of it comes near theirs."""
    names = "Front", "Middle", "Rear"
    fans = [simulated_fan(name, has_speed_signal=has_speed_signal) for name in names]
    for fan in fans:
        fan.hums_at = (0, 100)
    fans[1].full_rpm = 1540
    fans[2].blades, fans[2].full_rpm = 5, 300
    pc = PC(fans, PERCENTS)
    pc.plan = replace(pc.plan, most_pairs=9)
    return pc


def pairs_told(pc: PC) -> list[Progress]:
    return [p for p in pc.progress if p.stage == "pair"]


def test_two_like_fans_are_heard_to_pulse() -> None:
    pc = three_fans()
    result = pc.run()
    (pair,) = result.profile.pairs
    assert set(pair.fans) == {"/front", "/middle"}
    assert pair.rate_hz is not None and 1 < pair.rate_hz < 4.5
    assert pair.depth_db is not None and pair.depth_db > 10
    together, *apart = (
        abs(rpm["/front"] - rpm["/middle"]) / 60 * 9 for rpm in pc.microphone.heard[-3:]
    )
    assert pc.microphone.heard[-1]["/rear"] == 0
    assert pair.rate_hz == pytest.approx(together, abs=0.3)
    assert min(apart) > 10, "checked that it ends when either fan changes"
    (told,) = pairs_told(pc)
    assert told.message == "Listening to Front and Middle together"
    assert pc.progress[-1].done == pc.progress[-1].total
    front, middle = (dict(zip(pair.fans, pair.percents, strict=True))[f] for f in FANS)
    (both, *_) = pulsing(result.profile, {"/front": front - 3, "/middle": middle - 3})
    assert both.heard


def test_fans_without_a_speed_signal_are_heard_too() -> None:
    result = three_fans(has_speed_signal=False).run()
    (pair,) = result.profile.pairs
    assert pair.rate_hz is not None and pair.rate_hz < 5


def test_a_pair_that_is_not_heard_is_kept_as_such() -> None:
    """One fan is quieter while the other runs, as when it does not turn at all."""
    pc = three_fans()

    def mute(progress: Progress) -> None:
        pc.progress.append(progress)
        if progress.stage == "pair":
            pc.link.simulated["/middle"].blades = 7

    result = pc.sound_test(None).run(mute, pc.cancelled)
    (pair,) = result.profile.pairs
    assert pair.rate_hz is None and pair.depth_db is None
    front, middle = (dict(zip(pair.fans, pair.percents, strict=True))[f] for f in FANS)
    assert not pulsing(result.profile, {"/front": front - 3, "/middle": middle - 3})


def test_an_rpm_that_moved_since_the_sweep_does_not_matter() -> None:
    pc = three_fans()

    def faster(progress: Progress) -> None:
        if progress.stage == "pair":
            pc.link.simulated["/middle"].full_rpm = 1540 * 1.02

    result = pc.sound_test(None).run(faster, pc.cancelled)
    (pair,) = result.profile.pairs
    assert pair.rate_hz is not None and 0.8 <= pair.rate_hz <= 6


@pytest.mark.parametrize("ending", ["skip", "stop"])
def test_the_rest_can_be_left_out_without_losing_a_fan(ending: str) -> None:
    pc = three_fans()
    wishes: SimpleQueue[Wish] = SimpleQueue()

    def end(progress: Progress) -> None:
        pc.progress.append(progress)
        if progress.stage == "pair":
            if ending == "skip":
                wishes.put("skip")
            else:
                pc.cancelled.set()

    profile = pc.sound_test(wishes).run(end, pc.cancelled).profile
    assert len(profile.fans) == 3 and not profile.remaining
    assert profile.ended is None and profile.pairs == []
    assert pc.link.ended == 1
    assert pc.progress[-1].done == pc.progress[-1].total


class Unplugged(FakeMicrophone):
    """During the first pair."""

    broken = False

    @override
    def record(self, seconds: float) -> tuple[Floats, int]:
        if self.broken:
            raise MicrophoneError("It is gone.")
        return super().record(seconds)


def test_a_microphone_that_fails_then_costs_no_fan() -> None:
    pc = three_fans()
    microphone = Unplugged(pc.link, pc.clock)

    def unplug(progress: Progress) -> None:
        microphone.broken |= progress.stage == "pair"

    result = pc.sound_test(None, microphone).run(unplug, pc.cancelled)
    assert len(result.profile.fans) == 3 and result.profile.pairs == []


def test_somebody_talking_is_not_taken_for_silence() -> None:
    """Nobody knows then whether they pulse, so that stays open."""
    pc = three_fans()
    pc.microphone.repeats = False  # these noises make the talking look like a pulse

    def talk(progress: Progress) -> None:
        if progress.stage == "pair":
            pc.link.simulated["/middle"].blades = 7
            takes = pc.microphone.takes
            pc.microphone.spoiled |= set(range(takes, takes + 5))

    result = pc.sound_test(None).run(talk, pc.cancelled)
    assert result.profile.pairs == []


def test_the_guard_on_the_heat_is_obeyed() -> None:
    pc = three_fans()
    flushes: list[Progress] = []

    def heat(progress: Progress) -> None:
        if progress.stage == "pair" and not flushes:
            pc.link.cpu_c = 90
            pc.link.guard = lambda fan, percent: max(percent, 90)
        if progress.stage == "flush" and pc.link.cpu_c == 90:
            flushes.append(progress)
            pc.link.cpu_c = 45
            pc.link.guard = lambda fan, percent: percent

    result = pc.sound_test(None).run(heat, pc.cancelled)
    assert len(flushes) == 1
    (pair,) = result.profile.pairs
    assert pair.rate_hz is not None


def test_a_test_in_parts_hears_all_pairs_at_its_end() -> None:
    pc = three_fans()
    pc.cancel_in("/rear", 60)
    earlier = pc.failure().result
    assert earlier is not None and earlier.profile.pairs == []
    after = three_fans()
    after.plan = replace(after.plan, earlier=earlier)
    result = after.run()
    assert [set(p.fans) for p in result.profile.pairs] == [{"/front", "/middle"}]


def test_no_pair_is_listened_to_twice() -> None:
    pc = three_fans()
    result = pc.run()
    left = replace(result.profile, remaining=[], fans=result.profile.fans[:2])
    earlier = replace(result, profile=left)
    after = three_fans()
    after.plan = replace(after.plan, earlier=earlier)
    later = after.run()
    assert not pairs_told(after)
    assert later.profile.pairs == result.profile.pairs


def test_the_pairs_take_three_minutes_at_most() -> None:
    plan = three_fans().plan
    assert pair_count(plan) == 3
    many = replace(plan, fans=tuple(str(i) for i in range(12)))
    assert 3 <= pair_count(many) < plan.most_pairs and 120 < pairs_seconds(many) <= 180
    assert estimate_range(many)[1] > pairs_seconds(many)
    assert pair_count(replace(plan, fans=("/front",))) == 0


def test_a_finished_test_can_listen_to_the_pairs_alone() -> None:
    before = three_fans()
    before.plan = replace(before.plan, most_pairs=0)
    earlier = before.run()
    assert earlier.profile.pairs == []
    after = three_fans()
    after.plan = replace(after.plan, earlier=earlier)
    assert not after.plan.still_to_test
    shortest_s, longest_s = estimate_range(after.plan)
    assert shortest_s < longest_s < 10 * 60
    result = after.run()
    (pair,) = result.profile.pairs
    assert pair.rate_hz is not None
    stages = [progress.stage for progress in after.progress]
    assert "room" in stages and "step" not in stages and "background" not in stages
    assert after.progress[-1].done == after.progress[-1].total
    assert after.link.ended == 1
    assert replace(result.profile, pairs=[], surroundings={}, temperatures=None) == (
        replace(earlier.profile, surroundings={}, temperatures=None)
    )


def test_stopping_that_leaves_the_result_as_it_was() -> None:
    before = three_fans()
    before.plan = replace(before.plan, most_pairs=0)
    earlier = before.run()
    after = three_fans()
    after.plan = replace(after.plan, earlier=earlier)

    def stop(progress: Progress) -> None:
        if progress.stage == "room":
            after.cancelled.set()

    with pytest.raises(SoundTestError) as error:
        after.sound_test(None).run(stop, after.cancelled)
    kept = error.value.result
    assert kept is not None and kept.profile.ended is None
    assert kept.profile.fans == earlier.profile.fans
    assert not kept.profile.remaining and kept.profile.pairs == []


def test_the_time_told_for_the_pairs_is_about_right() -> None:
    fans = [simulated_fan(f"Fan {i}") for i in range(4)]
    for i, fan in enumerate(fans):
        fan.hums_at, fan.full_rpm = (0, 100), 1450 + 25 * i
    pc = PC(fans, PERCENTS)
    pc.plan = replace(pc.plan, most_pairs=9)
    at: list[float] = []

    def note(progress: Progress) -> None:
        if progress.stage in ("pair", "restoring"):
            at.append(pc.clock.now)

    pc.sound_test(None).run(note, pc.cancelled)
    each = [b - a for a, b in pairwise(at)][: pair_count(pc.plan)]
    assert len(each) == pair_count(pc.plan) and at[-1] - at[0] < 200
    assert 25 < sum(each) / len(each) < 42


@pytest.mark.parametrize("has_speed_signal", [True, False])
def test_a_sound_of_the_room_is_not_taken_for_two_fans(
    has_speed_signal: bool,
) -> None:
    """Such as a machine that hums 2.5 times a second close to their tones."""
    pc = three_fans(has_speed_signal=has_speed_signal)
    hums = threading.Event()
    pitch: list[float] = []

    class Room(FakeMicrophone):
        @override
        def record(self, seconds: float) -> tuple[Floats, int]:
            samples, rate = super().record(seconds)
            if hums.is_set():
                t = np.arange(len(samples)) / rate
                swell = 1 + 0.7 * np.sin(2 * np.pi * 2.5 * t)
                pitch.append(self.heard[-1]["/front"] / 60 * 9 + 1)
                samples = samples + 0.01 * swell * np.sin(2 * np.pi * pitch[0] * t)
            return samples, rate

    def begin(progress: Progress) -> None:
        if progress.stage == "pair":
            hums.set()
            pc.link.simulated["/middle"].blades = 7  # so the two do not pulse

    result = pc.sound_test(None, Room(pc.link, pc.clock)).run(begin, pc.cancelled)
    assert result.profile.pairs == []


def test_a_fan_that_stands_still_leaves_the_pair_undecided() -> None:
    pc = three_fans()

    def stop(progress: Progress) -> None:
        if progress.stage == "pair":
            pc.link.simulated["/middle"].stuck_rpm = 0

    assert pc.sound_test(None).run(stop, pc.cancelled).profile.pairs == []


@pytest.mark.parametrize("faster", [0.93, 1.07])
def test_a_fan_without_rpm_at_another_speed_is_not_cleared(faster: float) -> None:
    """They can still be heard, at another rate."""
    pc = three_fans(has_speed_signal=False)

    def drift(progress: Progress) -> None:
        if progress.stage == "pair":
            pc.link.simulated["/middle"].full_rpm = 1540 * faster

    pairs = pc.sound_test(None).run(drift, pc.cancelled).profile.pairs
    assert all(pair.rate_hz is not None for pair in pairs)


def test_every_pair_has_its_turn_although_some_give_no_answer() -> None:
    def like_fans() -> PC:
        fans = [simulated_fan(f"Fan {i}") for i in range(5)]
        for i, one in enumerate(fans):
            one.hums_at, one.full_rpm = (0, 100), 1450 + 12 * i
        return PC(fans, PERCENTS)

    result = like_fans().run()
    told: list[set[str]] = []
    for _ in range(3):
        pc = like_fans()
        pc.plan = replace(pc.plan, earlier=result, most_pairs=9)

        def stand_still(progress: Progress, pc: PC = pc) -> None:
            if progress.stage == "pair":
                message = progress.message.removeprefix("Listening to ")
                told.append({*message.removesuffix(" together").split(" and ")})
                pc.link.simulated["/fan 0"].stuck_rpm = 0
                pc.link.simulated["/fan 1"].stuck_rpm = 0

        result = pc.sound_test(None).run(stand_still, pc.cancelled)
    assert {frozenset(pair) for pair in told} == {
        frozenset(pair) for pair in combinations([f"Fan {i}" for i in range(5)], 2)
    }
    profile = result.profile
    assert len(profile.pairs) == 3 and len(profile.undecided_pairs) == 7


@pytest.mark.parametrize("rate_hz", [0.45, 0.65, 2.5])
def test_a_slow_sound_of_the_room_is_not_taken_for_two_fans(rate_hz: float) -> None:
    """A short recording would not show that it goes on."""
    pc = three_fans()
    hums = threading.Event()

    class Room(FakeMicrophone):
        @override
        def record(self, seconds: float) -> tuple[Floats, int]:
            begin = pc.clock.now
            samples, rate = super().record(seconds)
            if hums.is_set():
                t = begin + np.arange(len(samples)) / rate
                own = self.heard[-1]["/front"] / 60 * 9
                for pitch in (own, own + rate_hz):
                    samples = samples + 0.01 * np.sin(2 * np.pi * pitch * t)
            return samples, rate

    def begin(progress: Progress) -> None:
        if progress.stage == "pair":
            hums.set()
            pc.link.simulated["/middle"].blades = 7

    result = pc.sound_test(None, Room(pc.link, pc.clock)).run(begin, pc.cancelled)
    assert not any(pair.rate_hz for pair in result.profile.pairs)


@pytest.mark.parametrize("pitch_off", [0.985, 1.015])
def test_a_pitch_that_is_a_little_off_does_not_clear_a_pair(
    pitch_off: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They swell then, but at another rate than the readings tell."""
    pc = three_fans()
    read = pc.link.read
    off: list[bool] = []

    def wrong() -> Readings:
        now = read()
        rpm = now.rpm.get("/middle")
        if not off or rpm is None:
            return now
        return replace(now, rpm={**now.rpm, "/middle": rpm * pitch_off})

    monkeypatch.setattr(pc.link, "read", wrong)

    def begin(progress: Progress) -> None:
        if progress.stage == "pair":
            off.append(True)

    pairs = pc.sound_test(None).run(begin, pc.cancelled).profile.pairs
    assert all(pair.rate_hz is not None for pair in pairs)


def test_no_pair_is_cleared_by_a_single_recording() -> None:
    pc = three_fans()
    before: list[int] = []

    def mute(progress: Progress) -> None:
        if progress.stage == "pair":
            before.append(pc.microphone.takes)
            pc.link.simulated["/middle"].blades = 7

    (pair,) = pc.sound_test(None).run(mute, pc.cancelled).profile.pairs
    assert pair.rate_hz is None and pc.microphone.takes - before[0] >= 2


def test_an_unexpected_error_costs_no_fan(monkeypatch: pytest.MonkeyPatch) -> None:
    def fails(self: Pulses, fans: Sequence[str]) -> list[Meeting]:
        raise ZeroDivisionError

    monkeypatch.setattr(Pulses, "meetings", fails)
    pc = three_fans()
    profile = pc.run().profile
    assert len(profile.fans) == 3 and profile.ended is None and pc.link.ended == 1
    assert pc.progress[-1].done == pc.progress[-1].total
