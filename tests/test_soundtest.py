import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from typing import override

import numpy as np
import pytest
from fake_link import Clock, FakeLink, FakeMicrophone, SimulatedFan, simulated_fan

from acousticurve.audio.capture import MicrophoneError
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.badspeeds import BadRange
from acousticurve.dsp.thresholds import Thresholds
from acousticurve.measure.model import (
    Microphone,
    Progress,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
)
from acousticurve.measure.soundtest import SoundTest, estimate_seconds

FEW = (30.0, 45.0, 60.0)
CHECK, ROOM, BACKGROUND, FIRST_STEP = 0, 2, 3, 4
"""The microphone's takes when nothing has to be repeated."""


@dataclass
class PC:
    fans: Sequence[SimulatedFan]
    percents: tuple[float, ...] = FEW
    clock: Clock = field(default_factory=Clock)
    cancelled: threading.Event = field(default_factory=threading.Event)
    progress: list[Progress] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.link = FakeLink(self.clock, self.fans)
        self.microphone = FakeMicrophone(self.link, self.clock)
        self.plan = SoundTestPlan(
            tuple(f.fan.identifier for f in self.fans), percents=self.percents
        )

    def run(self, microphone: Microphone | None = None) -> SoundTestResult:
        test = SoundTest(
            self.link,
            microphone or self.microphone,
            self.plan,
            Thresholds(),
            self.clock,
            self.clock.sleep,
        )
        return test.run(self.progress.append, self.cancelled)

    def fails(self, microphone: Microphone | None = None) -> str:
        with pytest.raises(SoundTestError) as caught:
            self.run(microphone)
        assert self.link.ended == 1
        return str(caught.value)

    def speeds_heard(self, fan: str) -> list[int]:
        full = self.link.simulated[fan].full_rpm
        return [round(take[fan] / full * 100) for take in self.microphone.heard]


@pytest.fixture(scope="module")
def whole() -> tuple[PC, SoundTestResult]:
    exhaust, intake = simulated_fan("Exhaust"), simulated_fan("Intake")
    exhaust.hums_at = (50, 55)
    intake.blades = 7
    pc = PC([exhaust, intake], SoundTestPlan(()).percents)
    return pc, pc.run()


def test_finds_the_hum_and_nothing_else(whole: tuple[PC, SoundTestResult]) -> None:
    exhaust, intake = whole[1].profile.fans
    (bad,) = exhaust.bad
    assert (bad.low_percent, bad.high_percent) == (50, 55)
    assert bad.low_rpm == pytest.approx(750, abs=15)
    assert intake.bad == []
    assert exhaust.notes == intake.notes == []
    assert all(s.steady for f in (exhaust, intake) for s in f.steps)
    assert [s.percent for s in exhaust.steps] == [float(p) for p in range(20, 101, 5)]
    assert (exhaust.name, exhaust.identifier) == ("Exhaust", "/exhaust")


def test_other_fans_hold_their_speed(whole: tuple[PC, SoundTestResult]) -> None:
    pc, _ = whole
    percents = [round(p) for p in pc.plan.percents]
    exhaust, intake = pc.speeds_heard("/exhaust"), pc.speeds_heard("/intake")
    assert exhaust[:4] == [25, 100, 0, 0] and intake[:4] == [25, 100, 0, 25]
    assert exhaust[4:21] == percents and set(intake[4:21]) == {25}
    assert intake[21:] == [0, *percents] and set(exhaust[21:]) == {25}


def test_keeps_the_spectra_and_the_microphone(
    whole: tuple[PC, SoundTestResult],
) -> None:
    pc, result = whole
    expected = {"room"}
    for name in ("Exhaust", "Intake"):
        expected |= {f"{name}/{p:g}" for p in pc.plan.percents} | {f"{name}/reference"}
    assert set(result.spectra) == expected
    profile = result.profile
    assert (profile.microphone, profile.microphone_kind) == ("Desk Mic", "unknown")
    assert (profile.mode, profile.calibration) == ("exclusive", None)


def test_progress_only_moves_forward(whole: tuple[PC, SoundTestResult]) -> None:
    pc, _ = whole
    done = [p.done / p.total for p in pc.progress]
    assert done == sorted(done)
    assert (done[0], done[-1]) == (0, 1)
    messages = [p.message for p in pc.progress]
    assert "Exhaust at 45 %" in messages
    stages = list(dict.fromkeys(p.stage for p in pc.progress))
    assert stages == [
        "countdown",
        "microphone",
        "room",
        "background",
        "step",
        "restoring",
    ]


def test_estimate_is_close(whole: tuple[PC, SoundTestResult]) -> None:
    pc, _ = whole
    assert estimate_seconds(pc.plan) == pytest.approx(pc.clock.now, rel=0.15)


def test_gives_the_fans_back(whole: tuple[PC, SoundTestResult]) -> None:
    pc, _ = whole
    assert pc.link.begun == (("/exhaust", "/intake"), 25)
    assert pc.link.ended == 1


def test_fans_are_off_only_for_the_room() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.run()
    off = next(t for t, _, percent in pc.link.commands if percent == 0)
    on = next(t for t, _, percent in pc.link.commands if t > off)
    assert on - off < 20 + pc.plan.room_s


def test_works_without_a_speed_signal() -> None:
    fan = simulated_fan("Exhaust", has_speed_signal=False)
    fan.hums_at = (55, 55)
    pc = PC([fan], SoundTestPlan(()).percents)
    (result,) = pc.run().profile.fans
    assert result.bad == [BadRange(55, 55, None, None)]


def test_rattle_is_found_without_a_speed_signal() -> None:
    fan = simulated_fan("Exhaust", has_speed_signal=False)
    fan.rattles = {40: 700, 45: 700}
    pc = PC([fan], tuple(float(p) for p in range(20, 71, 5)))
    (result,) = pc.run().profile.fans
    assert [(b.low_percent, b.high_percent) for b in result.bad] == [(40, 45)]


def test_fan_that_does_not_stop_is_noted() -> None:
    fan = simulated_fan("Exhaust")
    fan.never_stops = True
    pc = PC([fan])
    (result,) = pc.run().profile.fans
    assert [n for n in result.notes if "did not stop" in n] == [
        "Exhaust did not stop, so the recording of the room has its sound in it",
        "Exhaust did not stop, so the recording of its background has its sound in it",
    ]


def test_spoiled_step_is_taken_again() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.microphone.spoiled = {FIRST_STEP}
    (result,) = pc.run().profile.fans
    assert pc.speeds_heard("/exhaust")[FIRST_STEP:] == [30, 30, 45, 60]
    assert all(s.steady for s in result.steps)


def test_last_of_three_spoiled_takes_is_kept_and_marked() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.microphone.spoiled = {FIRST_STEP, FIRST_STEP + 1, FIRST_STEP + 2}
    (result,) = pc.run().profile.fans
    assert [s.steady for s in result.steps] == [False, True, True]
    assert "The recording at 30 % was unsteady" in result.notes


def test_spoiled_background_is_marked() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.microphone.spoiled = {BACKGROUND, BACKGROUND + 1, BACKGROUND + 2}
    (result,) = pc.run().profile.fans
    assert "The recording of the background was unsteady" in result.notes


def test_fans_run_before_the_room_is_recorded_again() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.microphone.spoiled = {ROOM}
    (result,) = pc.run().profile.fans
    assert pc.speeds_heard("/exhaust")[ROOM : ROOM + 3] == [0, 0, 0]
    off = [t for t, _, percent in pc.link.commands if percent == 0]
    on = next(t for t, _, percent in pc.link.commands if t > off[0])
    assert off[1] - on > 10
    assert not any("room" in note for note in result.notes)


def test_speed_the_guard_changes_is_left_out() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.link.guard = lambda fan, percent: 60 if percent == 45 else percent
    (result,) = pc.run().profile.fans
    assert [s.percent for s in result.steps] == [30, 60]
    assert "Left out 45 %: FanControl ran the fan at 60 % instead" in result.notes


def test_two_changed_speeds_in_a_row_end_the_test() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.link.guard = lambda fan, percent: max(percent, 60) if percent > 25 else percent
    assert "too warm" in pc.fails()


def test_unconfirmed_tone_is_recorded_again() -> None:
    fan = simulated_fan("Exhaust")
    fan.rattles = {40: 700}
    pc = PC([fan], (30, 35, 40, 45, 50, 55, 60))
    (result,) = pc.run().profile.fans
    assert pc.speeds_heard("/exhaust")[-1] == 40
    assert [t.confirmed for t in result.fixed] == [True]
    assert [(b.low_percent, b.high_percent) for b in result.bad] == [(40, 40)]
    assert [p.message for p in pc.progress if p.stage == "repeat"] == [
        "Exhaust at 40 %, to make sure"
    ]
    done = [p.done / p.total for p in pc.progress]
    assert done == sorted(done) and done[-1] == 1


def test_at_most_six_speeds_are_recorded_again() -> None:
    fan = simulated_fan("Exhaust")
    percents = tuple(float(p) for p in range(20, 71, 5))
    fan.rattles = {p: 500 + 13 * p for p in percents[:8]}
    pc = PC([fan], percents)
    (result,) = pc.run().profile.fans
    assert len([p for p in pc.progress if p.stage == "repeat"]) == 6
    assert len([t for t in result.fixed if t.confirmed]) == 6


def test_fans_with_one_name_are_told_apart() -> None:
    fans = [simulated_fan("Fan", identifier=i) for i in ("/a", "/b")]
    pc = PC(fans)
    result = pc.run()
    assert [f.name for f in result.profile.fans] == ["Fan", "Fan (2)"]
    assert {"Fan/30", "Fan (2)/30"} <= set(result.spectra)


def test_microphone_warnings_become_notes() -> None:
    pc = PC([simulated_fan("Exhaust")])
    fade = FadingMicrophone(pc.link, pc.clock)
    (result,) = pc.run(fade).profile.fans
    assert "fade" in result.notes[0]


class FadingMicrophone(FakeMicrophone):
    """Its noise removal is at work during the check."""

    @override
    def record(self, seconds: float) -> tuple[Floats, int]:
        samples, rate = super().record(seconds)
        if self.takes <= ROOM:
            samples *= np.geomspace(1, 0.3, len(samples))
        return samples, rate


def test_muted_microphone_ends_the_test() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.microphone.volume = 0
    assert "no sound" in pc.fails()
    assert pc.microphone.takes == ROOM


class UnpluggedMicrophone(FakeMicrophone):
    @override
    def record(self, seconds: float) -> tuple[Floats, int]:
        if self.takes == ROOM:
            raise MicrophoneError("Desk Mic stopped. Was it unplugged?")
        return super().record(seconds)


def test_unplugged_microphone_ends_the_test() -> None:
    pc = PC([simulated_fan("Exhaust")])
    unplugged = UnpluggedMicrophone(pc.link, pc.clock)
    assert pc.fails(unplugged) == "Desk Mic stopped. Was it unplugged?"


def test_lost_fancontrol_ends_the_test() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.link.fails_at = 3
    assert pc.fails() == "FanControl was closed."


def test_programming_errors_give_the_fans_back_too() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.plan = replace(pc.plan, record_s=1)
    with pytest.raises(ValueError, match="shorter than 2 seconds"):
        pc.run()
    assert pc.link.ended == 1


def test_missing_fan_ends_the_test_at_once() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.plan = replace(pc.plan, fans=("/gone",))
    assert "no longer" in pc.fails()
    assert pc.link.begun is None


def test_no_fan_chosen_ends_the_test_at_once() -> None:
    assert "Choose at least one fan" in PC([]).fails()


def test_cancelling_during_the_countdown_moves_no_fan() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.cancelled.set()
    assert pc.fails() == "You stopped the test."
    assert pc.link.begun is None
    assert pc.clock.now < 1


def test_cancelling_while_waiting() -> None:
    pc = PC([simulated_fan("Exhaust")])
    stopped_at: list[float] = []

    def cancel_later(seconds: float) -> None:
        pc.clock.sleep(seconds)
        if pc.link.begun is not None and not stopped_at:
            stopped_at.append(pc.clock.now)
            pc.cancelled.set()

    test = SoundTest(
        pc.link, pc.microphone, pc.plan, Thresholds(), pc.clock, cancel_later
    )
    with pytest.raises(SoundTestError, match="You stopped the test"):
        test.run(pc.progress.append, pc.cancelled)
    assert pc.link.ended == 1
    assert pc.clock.now - stopped_at[0] < 1


def test_fancontrol_is_watched_all_the_time() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.microphone.spoiled = {ROOM}
    pc.run()
    # The clock stands still during a recording, and then jumps to its end.
    gaps = {round(b - a) for a, b in pairwise(pc.link.read_at) if b - a > 2}
    assert gaps == {round(pc.plan.record_s), round(pc.plan.room_s)}


class FreezingMicrophone(FakeMicrophone):
    """FanControl hangs once a certain take is under way."""

    def __init__(self, pc: PC, take: int) -> None:
        super().__init__(pc.link, pc.clock)
        self.release = threading.Event()
        self._link_to_freeze = pc.link
        self._take = take

    @override
    def record(self, seconds: float) -> tuple[Floats, int]:
        if self.takes == self._take:
            self._link_to_freeze.frozen = True
            self.release.wait(30)
        return super().record(seconds)


@pytest.mark.parametrize("take", [CHECK, ROOM, BACKGROUND, FIRST_STEP])
def test_frozen_fancontrol_ends_a_recording(take: int) -> None:
    pc = PC([simulated_fan("Exhaust")])
    microphone = FreezingMicrophone(pc, take)
    assert pc.fails(microphone) == "FanControl has stopped responding."
    assert microphone.takes == take, "the recording was still under way"
    if take == ROOM:
        assert pc.link.commands[-1][2] == 0, "the fans were still off"
    microphone.release.set()


def test_frozen_fancontrol_ends_a_wait() -> None:
    pc = PC([simulated_fan("Exhaust")])

    def freeze(progress: Progress) -> None:
        pc.link.frozen = progress.stage == "room"

    test = SoundTest(
        pc.link, pc.microphone, pc.plan, Thresholds(), pc.clock, pc.clock.sleep
    )
    with pytest.raises(SoundTestError, match="FanControl has stopped responding"):
        test.run(freeze, pc.cancelled)
    assert pc.link.ended == 1
    assert pc.microphone.takes == ROOM


class EndlessMicrophone(FakeMicrophone):
    """A recording that is not over until the test lets it be."""

    def __init__(self, pc: PC) -> None:
        super().__init__(pc.link, pc.clock)
        self.recording = threading.Event()
        self.release = threading.Event()

    @override
    def record(self, seconds: float) -> tuple[Floats, int]:
        self.recording.set()
        self.release.wait(30)
        raise MicrophoneError("too late to matter")


def test_cancelling_while_recording() -> None:
    pc = PC([simulated_fan("Exhaust")])
    microphone = EndlessMicrophone(pc)
    cancelled_at: list[float] = []

    def cancel() -> None:
        microphone.recording.wait(30)
        cancelled_at.append(time.monotonic())
        pc.cancelled.set()

    threading.Thread(target=cancel).start()
    assert pc.fails(microphone) == "You stopped the test."
    assert time.monotonic() - cancelled_at[0] < 1
    microphone.release.set()
