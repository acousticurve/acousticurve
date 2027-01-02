import math
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from queue import SimpleQueue
from typing import override

import numpy as np
import pytest
from fake_link import (
    Clock,
    FakeLink,
    FakeMicrophone,
    Heat,
    SimulatedFan,
    simulated_fan,
)

from acousticurve.audio.capture import MicrophoneError
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.badspeeds import BadRange
from acousticurve.dsp.thresholds import Thresholds
from acousticurve.fancontrol.model import FanControlError
from acousticurve.measure import soundtest, system
from acousticurve.measure.cooling_model import PowerMeter
from acousticurve.measure.heat_history import HeatHistory
from acousticurve.measure.model import (
    Heard,
    Microphone,
    MicrophoneCalibration,
    Progress,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
    Stage,
    Wish,
)
from acousticurve.measure.soundtest import (
    SoundTest,
    estimate_range,
    estimate_seconds,
)
from acousticurve.profile.store import FanToTest, Profile

FEW = (30.0, 45.0, 60.0)
FULL_SPEED, ROOM, FIRST_STEP = 0, 1, 2
"""The microphone's takes when nothing has to be repeated. The room is the background of
the first fan."""
SECOND_BACKGROUND = FIRST_STEP + len(FEW)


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
        # Fans that run together have tests of their own.
        self.plan = SoundTestPlan(
            tuple(f.fan.identifier for f in self.fans),
            percents=self.percents,
            most_pairs=0,
        )

    def run(
        self, microphone: Microphone | None = None, meter: PowerMeter | None = None
    ) -> SoundTestResult:
        test = self.sound_test(None, microphone, meter)
        return test.run(self.progress.append, self.cancelled)

    def sound_test(
        self,
        wishes: SimpleQueue[Wish] | None,
        microphone: Microphone | None = None,
        meter: PowerMeter | None = None,
    ) -> SoundTest:
        return SoundTest(
            self.link,
            microphone or self.microphone,
            replace(self.plan, wishes=wishes),
            Thresholds(),
            self.clock,
            self.clock.sleep,
            meter,
        )

    def fails(self, microphone: Microphone | None = None) -> str:
        return str(self.failure(microphone))

    def failure(self, microphone: Microphone | None = None) -> SoundTestError:
        with pytest.raises(SoundTestError) as caught:
            self.run(microphone)
        assert self.link.ended == 1
        return caught.value

    def cancel_in(self, fan: str, percent: float) -> None:
        """Press Stop as soon as this fan is to be heard at this speed."""

        def guard(asked_fan: str, asked: float) -> float:
            if (asked_fan, asked) == (fan, percent):
                self.cancelled.set()
            return asked

        self.link.guard = guard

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


def test_the_other_fans_stand_still(whole: tuple[PC, SoundTestResult]) -> None:
    pc, _ = whole
    percents = [round(p) for p in pc.plan.percents]
    exhaust, intake = pc.speeds_heard("/exhaust"), pc.speeds_heard("/intake")
    assert exhaust[:2] == intake[:2] == [100, 0]
    assert exhaust[2:19] == percents and set(intake[2:20]) == {0}
    assert intake[20:] == percents and set(exhaust[19:]) == {0}


def test_keeps_the_spectra_and_the_microphone(
    whole: tuple[PC, SoundTestResult],
) -> None:
    pc, result = whole
    expected = {"room", "full speed"}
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
    assert "Measuring Exhaust at 45%" in messages
    stages = list(dict.fromkeys(p.stage for p in pc.progress))
    assert stages == [
        "countdown",
        "microphone",
        "flush",
        "room",
        "step",
        "background",
        "restoring",
    ]


def test_estimate_is_close(whole: tuple[PC, SoundTestResult]) -> None:
    pc, _ = whole
    # Real fans need longer than these, and real rooms make it listen again.
    assert pc.clock.now < estimate_seconds(pc.plan) < 1.7 * pc.clock.now


@pytest.mark.parametrize(("fans", "minutes"), [(4, 31.4), (6, 77.3)])
def test_the_range_holds_two_tests_on_a_real_pc(fans: int, minutes: float) -> None:
    """The longer one had 19 cooling breaks, as the RAM got warm quickly."""
    plan = SoundTestPlan(tuple(str(i) for i in range(fans)))
    shortest_s, longest_s = estimate_range(plan)
    assert shortest_s == estimate_seconds(plan)
    assert shortest_s < 60 * minutes < longest_s


def test_gives_the_fans_back(whole: tuple[PC, SoundTestResult]) -> None:
    pc, _ = whole
    assert pc.link.begun == (("/exhaust", "/intake"), 100)
    assert pc.link.holds_others
    assert pc.link.ended == 1


def test_a_fan_that_does_not_start_slowly_is_heard_at_its_slow_speeds() -> None:
    """The user's curve reaches them from above, while the test begins with a fan that
    stands still."""
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")], (20, 25, 30, 45, 60))
    for fan in pc.fans:
        fan.starts_at, fan.stops_below = 40, 22
    result = pc.run()
    for fan in result.profile.fans:
        speeds = [round(step.rpm or 0) for step in fan.steps]
        assert speeds == pytest.approx([0, 375, 450, 675, 900], abs=15)
    assert pc.speeds_heard("/exhaust")[FIRST_STEP : FIRST_STEP + 2] == [0, 25]


@pytest.mark.parametrize("percents", [(70, 80, 100), (20, 30, 40)])
def test_a_fan_that_takes_seconds_to_start_is_heard_at_its_speed(
    percents: tuple[float, ...],
) -> None:
    """It shows a steady 0 rpm until then."""
    pc = PC([simulated_fan("Exhaust")], percents)
    pc.fans[0].starts_after_s = 3.5
    (fan,) = pc.run().profile.fans
    assert pc.speeds_heard("/exhaust")[FIRST_STEP:] == pytest.approx(percents, abs=1)
    assert [round((s.rpm or 0) / 15) for s in fan.steps] == [*percents]


@pytest.mark.parametrize("signal", [True, False])
def test_a_heavy_fan_gets_the_time_it_needs_from_standstill(signal: bool) -> None:
    fan = simulated_fan("Exhaust", has_speed_signal=signal)
    fan.inertia_s = 9 if signal else 4
    pc = PC([fan], (80, 90, 100))
    pc.run()
    room, *heard = pc.speeds_heard("/exhaust")[ROOM:]
    assert room == pytest.approx(0, abs=1), "nor is the room recorded before it stops"
    assert heard == pytest.approx([80, 90, 100], abs=5)


@pytest.mark.parametrize("full_rpm", [700, 1500])
@pytest.mark.parametrize("slew", [2, 6])
def test_a_board_that_changes_its_fans_slowly(slew: float, full_rpm: float) -> None:
    pc = PC([simulated_fan("Exhaust")], (20, 25, 80, 85, 90, 95, 100))
    fan = pc.fans[0]
    fan.slew, fan.starts_after_s, fan.full_rpm = slew, 3.5, full_rpm
    (result,) = pc.run().profile.fans
    heard = pc.speeds_heard("/exhaust")
    assert heard[FULL_SPEED] == pytest.approx(100, abs=3)
    assert heard[ROOM] == 0
    assert heard[FIRST_STEP:] == pytest.approx([20, 25, 80, 85, 90, 95, 100], abs=3)
    speeds = [(s.rpm or 0) / full_rpm * 100 for s in result.steps]
    assert speeds == pytest.approx([20, 25, 80, 85, 90, 95, 100], abs=3)


def test_a_slow_board_gets_time_for_a_medium_change() -> None:
    pc = PC([simulated_fan("Exhaust")], (60, 80, 100))
    pc.fans[0].slew, pc.fans[0].full_rpm = 2, 700
    pc.run()
    heard = pc.speeds_heard("/exhaust")
    assert heard[FIRST_STEP:] == pytest.approx([60, 80, 100], abs=3)


def test_a_fan_that_drifts_during_a_recording_is_heard_again() -> None:
    pc = PC([simulated_fan("Exhaust")])
    fan = pc.fans[0]

    def slow_down() -> None:
        fan.full_rpm = 1200

    pc.microphone.after(FIRST_STEP + 1, slow_down)
    (result,) = pc.run().profile.fans
    assert len(pc.microphone.heard) == FIRST_STEP + len(FEW) + 1
    assert result.steps[1].rpm == pytest.approx(0.45 * 1200, abs=15)


def test_a_flush_does_not_end_before_the_fans_run_fast() -> None:
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    for fan in pc.fans:
        fan.slew = 2
    get_warm(pc)
    fastest: list[float] = []

    def look(progress: Progress) -> None:
        if pc.progress and pc.progress[-1].stage == "flush" != progress.stage:
            fastest.append(min(f.speed_percent for f in pc.fans))
        pc.progress.append(progress)

    pc.sound_test(None).run(look, pc.cancelled)
    assert len(fastest) == 2 and min(fastest) > 97


def test_a_card_that_holds_its_fans_costs_no_long_wait() -> None:
    def with_a_card() -> PC:
        card = simulated_fan("Card", identifier="/gpu-nvidia/0/control/1")
        return PC([simulated_fan("Exhaust"), card])

    held, free = with_a_card(), with_a_card()
    held.fans[1].held_at = 30
    held.run()
    free.run()
    assert held.clock.now < free.clock.now + 60


def test_a_fan_that_was_not_alone_says_so() -> None:
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    assert [f.alone for f in pc.run().profile.fans] == [True, True]
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    pc.fans[1].never_stops = True
    assert [f.alone for f in pc.run().profile.fans] == [False, False]


@pytest.mark.parametrize("percent", [30, 50])
def test_a_pc_that_slept_is_named_as_the_reason(percent: float) -> None:
    """Its clock goes on, so every other limit is over as well."""
    pc = PC([simulated_fan("Exhaust")], (30, 40, 50, 60, 70))

    def sleep_for_an_hour() -> None:
        pc.clock.now += 3600

    when_asked(pc, percent, sleep_for_an_hour)
    with pytest.raises(SoundTestError) as ended:
        pc.run()
    assert str(ended.value) == (
        "The test stopped because the PC went to sleep or froze for a while. Turn "
        "off sleep in Windows' power settings, then start again."
    )
    assert ended.value.fans_back and pc.link.ended == 1


def test_a_link_that_fails_after_a_sleep_does_not_hide_it() -> None:
    pc = PC([simulated_fan("Exhaust")], (30, 40, 50, 60, 70))

    def sleep_for_an_hour() -> None:
        pc.clock.now += 3600
        pc.link.fails_at = len(pc.link.commands)

    when_asked(pc, 50, sleep_for_an_hour)
    with pytest.raises(SoundTestError, match="the PC went to sleep"):
        pc.run()


def test_a_short_pause_of_the_pc_ends_nothing() -> None:
    pc = PC([simulated_fan("Exhaust")], (30, 40, 50, 60, 70))

    def hang() -> None:
        pc.clock.now += 15

    when_asked(pc, 50, hang)
    assert len(pc.run().profile.fans[0].steps) == 5


def test_the_pc_stays_awake_during_the_test_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said: list[str] = []
    monkeypatch.setattr(system, "keep_awake", lambda: said.append("awake"))
    monkeypatch.setattr(system, "let_sleep", lambda: said.append("may sleep"))
    pc = PC([simulated_fan("Exhaust")], (30, 40, 50, 60, 70))
    when_asked(pc, 50, lambda: said.append("test"))
    pc.run()
    assert said == ["awake", "test", "may sleep"]


def test_the_pc_may_sleep_again_when_something_unexpected_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said: list[str] = []
    monkeypatch.setattr(system, "keep_awake", lambda: said.append("awake"))
    monkeypatch.setattr(system, "let_sleep", lambda: said.append("may sleep"))
    pc = PC([simulated_fan("Exhaust")], (30, 40, 50, 60, 70))

    def end(on_trouble: Callable[[], None] | None = None) -> None:
        raise RuntimeError("something else")

    monkeypatch.setattr(pc.link, "end", end)
    with pytest.raises(RuntimeError):
        pc.run()
    assert said == ["awake", "may sleep"]


def test_a_heavy_fan_without_a_speed_signal_gets_time_after_its_push() -> None:
    """Nothing shows when it has come down from full speed."""
    fan = simulated_fan("Exhaust", has_speed_signal=False)
    fan.inertia_s = 3.0
    pc = PC([fan], (20, 30, 40, 50, 60))
    pc.run()
    full = fan.full_rpm
    heard = [take["/exhaust"] / full * 100 for take in pc.microphone.heard]
    assert heard[1] < 5, "nor is the room recorded while it still turns"
    assert heard[2:5] == pytest.approx([20, 30, 40], abs=1.5)


def test_works_without_a_speed_signal() -> None:
    fan = simulated_fan("Exhaust", has_speed_signal=False)
    fan.hums_at = (55, 55)
    pc = PC([fan], SoundTestPlan(()).percents)
    (result,) = pc.run().profile.fans
    assert result.bad == [BadRange(55, 55, None, None)]


@pytest.mark.parametrize("highest", [40, 45])
def test_rattle_is_found_without_a_speed_signal(highest: float) -> None:
    fan = simulated_fan("Exhaust", has_speed_signal=False)
    fan.rattles = {40: 700, highest: 700}
    pc = PC([fan], tuple(float(p) for p in range(20, 71, 5)))
    (result,) = pc.run().profile.fans
    assert [(b.low_percent, b.high_percent) for b in result.bad] == [(40, highest)]


def test_fan_that_does_not_stop_is_noted() -> None:
    fan = simulated_fan("Exhaust")
    fan.never_stops = True
    pc = PC([fan])
    (result,) = pc.run().profile.fans
    room, background = [n for n in result.notes if "did not stop" in n]
    assert room == (
        "Exhaust did not stop, so the background noise recording includes its sound"
    )
    assert background == (
        "Exhaust did not stop, so its background noise recording includes its own "
        "sound and a hum may be missed"
    )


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
    assert "The recording at 30% was unsteady" in result.notes


def test_spoiled_background_is_marked() -> None:
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    pc.microphone.spoiled = {SECOND_BACKGROUND + i for i in range(3)}
    first, second = pc.run().profile.fans
    note = "The background noise was unsteady"
    assert note in second.notes and note not in first.notes


def test_a_spoiled_room_is_recorded_again_at_once() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.microphone.spoiled = {ROOM}
    (result,) = pc.run().profile.fans
    assert pc.speeds_heard("/exhaust") == [100, 0, 0, 30, 45, 60]
    assert not any("room" in note for note in result.notes)


def test_a_room_that_stays_unsteady_is_noted() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.microphone.spoiled = {ROOM, ROOM + 1, ROOM + 2}
    (result,) = pc.run().profile.fans
    assert "The background noise was unsteady" in result.notes


def test_speed_the_guard_changes_is_left_out() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.link.guard = lambda fan, percent: 60 if percent == 45 else percent
    (result,) = pc.run().profile.fans
    assert [s.percent for s in result.steps] == [30, 60]
    assert (
        "45% was skipped because FanControl ran the fan at 60% instead" in result.notes
    )


def test_a_guard_that_flushes_do_not_calm_ends_the_test() -> None:
    pc = PC([simulated_fan("Exhaust")])

    def guard(fan: str, percent: float) -> float:
        if percent <= 25 or percent == 100:
            return percent
        pc.link.cpu_c = 82
        return max(percent, 60)

    pc.link.guard = guard
    assert pc.fails() == (
        "The test stopped because the CPU got too hot. Close demanding programs, "
        "let the PC cool down and start again."
    )
    assert pc.link.commands[-1][2] == 30, "it tried again after each flush"
    assert [p.stage for p in pc.progress].count("flush") == 3


def test_a_fan_that_runs_as_it_likes_ends_the_test() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.link.guard = lambda fan, percent: percent + 35 * (percent in (30, 45))
    assert "ran Exhaust at the wrong speed" in pc.fails()


def test_speeds_below_a_fans_own_minimum_are_left_out() -> None:
    card = simulated_fan("Card")
    pc = PC([card, simulated_fan("Exhaust")], (20, 25, 30, 45, 60))
    pc.link.guard = lambda fan, percent: max(percent, 30) if fan == "/card" else percent
    first, second = pc.run().profile.fans
    assert [s.percent for s in first.steps] == [30, 45, 60]
    assert [s.percent for s in second.steps] == [20, 25, 30, 45, 60]
    assert (
        "Card does not run slower than 30%, so 20% and 25% were skipped" in first.notes
    )


def test_speeds_at_which_a_fan_stands_still_are_not_recorded() -> None:
    exhaust = simulated_fan("Exhaust")
    exhaust.fan = replace(exhaust.fan, stands_still_below=27.5)
    pc = PC([exhaust, simulated_fan("Intake")], (20, 25, 30, 40, 50, 60, 70))
    result = pc.run()
    first, second = result.profile.fans
    assert (first.silent, second.silent) == ([20, 25], [])
    assert [s.percent for s in first.steps] == [30, 40, 50, 60, 70]
    assert [s.percent for s in second.steps] == [20, 25, 30, 40, 50, 60, 70]
    (note,) = first.notes
    assert note == (
        "According to FanControl's calibration, Exhaust stops below 27.5%, so "
        "slower speeds are silent and were not recorded"
    )
    assert "Exhaust/20" not in result.spectra and "Exhaust/30" in result.spectra
    told = [p.heard for p in pc.progress if p.fan == "/exhaust" and p.heard is not None]
    assert told[:2] == [Heard(20, 0.0, True), Heard(25, 0.0, True)]
    assert len(told) == 7
    assert pc.progress[-1].done == pc.progress[-1].total


def test_a_warm_part_without_a_guard_does_not_matter() -> None:
    pc = PC([simulated_fan("Card")], (20, 25, 30, 45, 60))
    pc.link.guard = lambda fan, percent: max(percent, 30)
    pc.link.guarded = False
    pc.link.cpu_c = 90
    (result,) = pc.run().profile.fans
    assert [s.percent for s in result.steps] == [30, 45, 60]


def test_a_room_with_the_guard_at_work_is_recorded_again() -> None:
    pc = PC([simulated_fan("Exhaust")])
    microphone = WarmMicrophone(pc, {ROOM})
    (result,) = pc.run(microphone).profile.fans
    heard = [round(take["/exhaust"] / 15) for take in microphone.heard]
    assert heard[ROOM : ROOM + 2] == [0, 0]
    assert [p.stage for p in pc.progress].count("flush") == 2
    assert not any("did not stop" in note for note in result.notes)
    flushes = [p.so_far for p in pc.progress if p.stage == "flush"]
    assert [so_far.recording for so_far in flushes if so_far] == [False, False]


def test_a_pc_that_stays_warm_with_all_fans_off_ends_the_test() -> None:
    pc = PC([simulated_fan("Exhaust")])
    microphone = WarmMicrophone(pc, {ROOM, ROOM + 1, ROOM + 2})
    assert "the CPU got too hot" in pc.fails(microphone)


def test_a_background_with_the_guard_on_another_fan_is_recorded_again() -> None:
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    microphone = WarmMicrophone(pc, {SECOND_BACKGROUND})
    pc.run(microphone)
    intake = [round(take["/intake"] / 15) for take in microphone.heard]
    assert intake[SECOND_BACKGROUND:] == [0, 0, 30, 45, 60]


class WarmMicrophone(FakeMicrophone):
    """The guard speeds the fans up while these takes are recorded."""

    def __init__(self, pc: PC, takes: set[int]) -> None:
        super().__init__(pc.link, pc.clock)
        self._pc = pc
        self._warm = takes

    @override
    def record(self, seconds: float) -> tuple[Floats, int]:
        warm = self.takes in self._warm
        sound = super().record(seconds)
        self._pc.link.cpu_c = 82 if warm else 45
        if warm:
            for fan in self._pc.link.simulated.values():
                fan.percent = max(fan.percent, 50)
        return sound


def pc_with_a_card(percents: tuple[float, ...] = FEW) -> tuple[PC, SimulatedFan]:
    """Its fan has a loud blade tone, and nobody but the card sets it."""
    pc = PC([simulated_fan("Exhaust")], percents)
    card = simulated_fan("Card fan")
    card.blades, card.full_rpm = 11, 2400
    card.percent, card.rpm = 30, 720
    card.hums_at = (0, 100)
    pc.link.card = card
    return pc, card


def when_asked(pc: PC, percent: float, change: Callable[[], None]) -> None:
    """Do this once, when the test first asks a fan for this percent."""
    due = [change]

    def guard(fan: str, asked: float) -> float:
        if asked == percent and due:
            due.pop()()
        return asked

    pc.link.guard = guard


class BusyMicrophone(FakeMicrophone):
    """Something else happens in the PC while these takes are recorded."""

    def __init__(self, pc: PC, changes: Mapping[int, Callable[[], None]]) -> None:
        super().__init__(pc.link, pc.clock)
        self._changes = changes

    @override
    def record(self, seconds: float) -> tuple[Floats, int]:
        self._changes.get(self.takes, lambda: None)()
        return super().record(seconds)


ALL = SoundTestPlan(()).percents


@pytest.mark.parametrize("hums_at", [None, (50, 55)])
def test_a_card_that_speeds_up_midway_neither_hums_nor_hides_one(
    hums_at: tuple[float, float] | None,
) -> None:
    pc, card = pc_with_a_card(ALL)
    pc.link.simulated["/exhaust"].hums_at = hums_at

    def speed_up() -> None:
        card.percent = 55

    when_asked(pc, 50, speed_up)
    profile = pc.run().profile
    (result,) = profile.fans
    found = [(b.low_percent, b.high_percent) for b in result.bad]
    assert found == ([] if hums_at is None else [hums_at])
    assert result.fixed == result.unavoidable == []
    (note,) = result.notes
    assert note.startswith("The fans are 14 dB louder than the background noise"), (
        "over the card"
    )
    backgrounds = [p for p in pc.progress if p.stage == "background"]
    why = [p.detail for p in backgrounds]
    assert why.count("Card fan changed speed.") == 1
    assert profile.surroundings["Exhaust/45"].fans["Card fan"].typical < 730
    assert profile.surroundings["Exhaust/60"].fans["Card fan"].typical > 1300


def test_a_card_that_speeds_up_for_a_moment_costs_one_take() -> None:
    pc, card = pc_with_a_card()

    def set_to(percent: float) -> Callable[[], None]:
        return lambda: setattr(card, "percent", percent)

    changes = {FIRST_STEP + 1: set_to(60), FIRST_STEP + 2: set_to(30)}
    microphone = BusyMicrophone(pc, changes)
    (result,) = pc.run(microphone).profile.fans
    assert not any("Card" in note for note in result.notes)
    (first, second) = [p for p in pc.progress if p.message.endswith("(repeat)")]
    assert first.message == "Measuring Exhaust at 45% (repeat)"
    assert first.detail == "Card fan changed speed. This speed is being recorded again."
    assert second.percent == 45
    assert not any(p.stage == "background" for p in pc.progress)


def test_a_card_that_never_rests_is_noted() -> None:
    pc, card = pc_with_a_card()

    def turn() -> None:
        card.percent = 90 if card.percent == 30 else 30

    takes = range(FIRST_STEP, FIRST_STEP + 3)
    (result,) = pc.run(BusyMicrophone(pc, dict.fromkeys(takes, turn))).profile.fans
    assert len(result.steps) == 3
    assert not result.steps[0].steady
    assert "Card fan changed speed during the recording at 30%" in result.notes


def test_a_card_that_changes_with_the_fans_off_is_heard_again() -> None:
    pc, card = pc_with_a_card()

    def speed_up() -> None:
        card.percent = 45

    (result,) = pc.run(BusyMicrophone(pc, {ROOM: speed_up})).profile.fans
    still = "Don't move the microphone until the test is finished."
    assert any(p.detail.startswith(f"{still} Card fan changed") for p in pc.progress)
    assert not any(
        "background noise recording" in note or "background noise was" in note
        for note in result.notes
    )


def test_a_sensor_of_the_tested_fan_itself_is_no_other_fan() -> None:
    """FanControl shows a header's speed also when nobody has paired the two."""
    pc = PC([simulated_fan("Exhaust")])
    pc.link.card = pc.link.simulated["/exhaust"]
    (result,) = pc.run().profile.fans
    assert not any("changed speed" in note for note in result.notes)
    assert not any("(repeat)" in p.message for p in pc.progress)


def test_a_graphics_card_at_work_is_noticed() -> None:
    pc = PC([simulated_fan("Exhaust")])
    meter = FakeMeter(20)

    def play() -> None:
        meter.now = 180

    microphone = BusyMicrophone(pc, {FIRST_STEP + 1: play})
    result = pc.run(microphone, meter)
    backgrounds = [p.detail for p in pc.progress if p.stage == "background"]
    assert backgrounds == ["GPU power draw went up."]
    power = result.profile.surroundings
    assert power["Exhaust/30"].power_w["gpu"].typical == 20
    assert power["Exhaust/60"].power_w["gpu"].typical == 180
    assert (meter.started, meter.stopped) == (1, 1)


def test_the_meter_waits_for_the_fans() -> None:
    pc = PC([simulated_fan("Exhaust")])
    meter = FakeMeter(20)
    meter.on_stop = lambda: at_stop.append(pc.link.ended)
    at_stop: list[int] = []
    pc.link.fails_at = 3
    with pytest.raises(SoundTestError):
        pc.run(meter=meter)
    assert at_stop == [1]


def test_fancontrols_own_power_needs_no_meter() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.link.power_w = {"gpu": 30.0}
    meter = FakeMeter(200)
    result = pc.run(meter=meter)
    assert meter.started == 0
    assert result.profile.surroundings["room"].power_w["gpu"].typical == 30


class FakeMeter:
    def __init__(self, watts: float) -> None:
        self.now = watts
        self.started = self.stopped = 0
        self.on_stop: Callable[[], None] = lambda: None

    def start(self) -> None:
        self.started += 1

    def watts(self) -> float | None:
        return self.now if self.started else None

    def temperature_c(self) -> float | None:
        return None

    def stop(self) -> None:
        self.stopped += 1
        self.on_stop()


def test_tells_how_loud_each_speed_was() -> None:
    pc = PC([simulated_fan("Exhaust")])
    profile = pc.run().profile
    (result,) = profile.fans
    heard = [p.heard for p in pc.progress if p.heard is not None]
    assert [h.percent for h in heard] == [30, 45, 60]
    assert not any(h.at_background for h in heard)
    room = profile.room_db
    assert room is not None
    assert [h.above_room_db for h in heard] == pytest.approx(
        [s.level_db - room for s in result.steps]
    )
    assert {p.fan for p in pc.progress if p.percent is not None} == {"/exhaust"}


def test_says_why_a_speed_is_recorded_again() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.microphone.spoiled = {FIRST_STEP}
    pc.run()
    (again,) = [p for p in pc.progress if p.message.endswith("(repeat)")]
    assert again.message == "Measuring Exhaust at 30% (repeat)"
    assert again.detail == "There was a noise. This speed is being recorded again."


def test_stopping_keeps_the_fans_that_are_finished() -> None:
    pc = PC([simulated_fan(name) for name in ("Exhaust", "Intake", "Top")])
    pc.cancel_in("/intake", 45)
    stopped = pc.failure()
    assert str(stopped) == "You stopped the test."
    assert stopped.fans_back
    assert stopped.result is not None
    profile = stopped.result.profile
    assert [f.name for f in profile.fans] == ["Exhaust"]
    assert profile.remaining == [
        FanToTest("/intake", "Intake"),
        FanToTest("/top", "Top"),
    ]
    assert (profile.ended, profile.ended_by) == ("You stopped the test.", "stop")
    assert profile.heat == []
    unfinished = profile.unfinished
    assert unfinished is not None and unfinished.name == "Intake"
    assert [s.percent for s in unfinished.steps] == [30]
    assert unfinished.steps[0].rpm == pytest.approx(450, abs=15)
    assert "Exhaust/30" in stopped.result.spectra
    assert "Intake/30" in stopped.result.spectra
    (finished,) = [p for p in pc.progress if p.finished is not None]
    assert finished.finished == profile.fans[0]
    assert finished.result is not None
    so_far = finished.result.profile
    assert so_far == replace(
        profile,
        ended=None,
        ended_by=None,
        unfinished=None,
        temperatures=so_far.temperatures,
    )
    assert heat_of(so_far).at_s == heat_of(profile).at_s[: len(heat_of(so_far).at_s)]


def test_a_fan_without_all_its_speeds_gets_no_verdict() -> None:
    fan = simulated_fan("Exhaust")
    fan.hums_at = (50, 55)
    pc = PC([fan], ALL)
    pc.cancel_in("/exhaust", 90)
    result = pc.failure().result
    assert result is not None
    unfinished = result.profile.unfinished
    assert unfinished is not None and len(unfinished.steps) == 14
    assert unfinished.bad == unfinished.fixed == unfinished.unavoidable == []
    assert result.profile.fans == []
    assert result.profile.remaining == [FanToTest("/exhaust", "Exhaust")]


def test_nothing_is_left_of_a_test_that_heard_nothing_yet() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.cancelled.set()
    assert pc.failure().result is None


def test_what_a_deaf_microphone_heard_is_kept() -> None:
    pc = PC([simulated_fan("Exhaust")])
    ended = pc.failure(DeafMicrophone(pc.link, pc.clock))
    assert ended.result is not None
    profile = ended.result.profile
    assert profile.ended == str(ended) and profile.ended_by == "microphone"
    assert set(ended.result.spectra) == {"full speed", "room"}
    assert profile.full_speed_db is not None and profile.room_db is not None
    assert profile.full_speed_db - profile.room_db < 3
    assert (profile.fans, profile.unfinished) == ([], None)
    assert len(profile.remaining) == 1


def test_fans_that_do_not_come_back_are_reported() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.link.never_ends = True
    failure = pc.failure()
    assert not failure.fans_back
    assert str(failure) == "Your fans are still on the test settings."
    assert failure.result is not None
    assert failure.result.profile.ended is None, "it went to its end"


@pytest.mark.parametrize("never", [True, False])
def test_says_that_the_fans_may_stand_still_while_it_goes_on_trying(
    never: bool,
) -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.link.fails_at = 4
    pc.link.never_ends, pc.link.ends_late = never, True
    assert pc.failure().fans_back is not never
    restoring, lost = pc.progress[-2:]
    assert restoring.stage == lost.stage == "restoring"
    assert (restoring.lost, lost.lost) == (False, True)
    assert lost.message == "Your fans may be stopped"
    assert lost.detail == (
        "FanControl is not responding. If it is closed, start it now. AcoustiCurve "
        "keeps trying and will tell you when your fan settings are restored."
    )


def resumed(pc: PC, earlier: SoundTestResult) -> PC:
    after = PC(pc.fans, pc.percents)
    after.plan = replace(after.plan, earlier=earlier)
    return after


def stopped_result(at: float = 30) -> tuple[PC, SoundTestResult]:
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    pc.cancel_in("/intake", at)
    result = pc.failure().result
    assert result is not None
    return pc, result


def test_a_resumed_test_does_only_the_remaining_fans() -> None:
    pc, earlier = stopped_result()
    after = resumed(pc, earlier)
    result = after.run()
    exhaust, intake = after.speeds_heard("/exhaust"), after.speeds_heard("/intake")
    assert exhaust == [100, 0, 0, 0, 0]
    assert intake == [100, 0, 30, 45, 60]
    assert result.profile.fans[0] == earlier.profile.fans[0]
    assert [f.name for f in result.profile.fans] == ["Exhaust", "Intake"]
    assert result.profile.remaining == []
    assert result.profile.loudness_compares
    assert result.profile.room_db == earlier.profile.room_db
    assert set(earlier.spectra) < set(result.spectra)
    assert after.progress[-1].done == after.progress[-1].total


def test_a_resumed_test_notices_a_moved_microphone() -> None:
    pc, earlier = stopped_result()
    after = resumed(pc, earlier)
    after.microphone.volume = 0.5
    assert not after.run().profile.loudness_compares


def test_stopping_a_resumed_test_at_once_loses_nothing() -> None:
    pc, earlier = stopped_result()
    after = resumed(pc, earlier)
    after.cancelled.set()
    result = after.failure().result
    assert result is not None
    assert result.profile == earlier.profile
    assert result.spectra == earlier.spectra


def test_a_resumed_test_begins_the_unfinished_fan_again() -> None:
    pc, earlier = stopped_result(at=60)
    assert earlier.profile.unfinished is not None
    result = resumed(pc, earlier).run()
    assert result.profile.unfinished is None and result.profile.ended is None
    assert [len(f.steps) for f in result.profile.fans] == [3, 3]
    assert result.spectra["Intake/30"] is not earlier.spectra["Intake/30"]
    for key in ("room", "full speed", "Exhaust/30"):
        assert result.spectra[key] is earlier.spectra[key]


def test_a_resumed_test_that_is_stopped_at_once_keeps_the_unfinished_fan() -> None:
    pc, earlier = stopped_result(at=60)
    after = resumed(pc, earlier)
    after.cancelled.set()
    result = after.failure().result
    assert result is not None and earlier.profile.unfinished is not None
    assert result.profile.unfinished == earlier.profile.unfinished


def test_a_remaining_fan_that_is_left_out_now_remains() -> None:
    """Nobody ticked it again, as it could be the pump."""
    pc = PC([simulated_fan(name) for name in ("Exhaust", "Intake", "Top")])
    pc.cancel_in("/intake", 30)
    earlier = pc.failure().result
    assert earlier is not None
    after = PC([simulated_fan("Intake")], pc.percents)
    after.plan = replace(after.plan, earlier=earlier)
    result = after.run()
    assert [f.name for f in result.profile.fans] == ["Exhaust", "Intake"]
    assert [f.name for f in result.profile.remaining] == ["Top"]


def test_only_the_remaining_fans_take_time() -> None:
    pc, earlier = stopped_result()
    both, one = pc.plan, replace(pc.plan, fans=("/intake",))
    assert estimate_seconds(both) > 1.5 * estimate_seconds(one)
    assert estimate_seconds(replace(both, earlier=earlier)) == estimate_seconds(one)


def test_uses_the_microphones_calibration() -> None:
    plain, calibrated = PC([simulated_fan("Exhaust")]), PC([simulated_fan("Exhaust")])
    calibrated.plan = replace(
        calibrated.plan,
        calibration=MicrophoneCalibration(
            "umik.txt", lambda freqs: np.full_like(freqs, 6.0), 120.0
        ),
    )
    before, after = plain.run().profile, calibrated.run().profile
    assert after.calibration == "umik.txt"
    assert after.dba_offset_db == 120
    assert before.room_db is not None and after.room_db is not None
    assert before.room_db - after.room_db == pytest.approx(6)
    for one, other in zip(before.fans[0].steps, after.fans[0].steps, strict=True):
        assert one.level_db - other.level_db == pytest.approx(6)


def test_unconfirmed_tone_is_recorded_again() -> None:
    fan = simulated_fan("Exhaust")
    fan.rattles = {40: 700}
    pc = PC([fan], (30, 35, 40, 45, 50, 55, 60))
    (result,) = pc.run().profile.fans
    assert pc.speeds_heard("/exhaust")[-1] == 40
    assert [t.confirmed for t in result.fixed] == [True]
    assert [(b.low_percent, b.high_percent) for b in result.bad] == [(40, 40)]
    assert [p.message for p in pc.progress if p.stage == "repeat"] == [
        "Rechecking Exhaust at 40%"
    ]
    assert {p.to_repeat for p in pc.progress if p.stage == "repeat"} == {1}
    assert pc.progress[-1].to_repeat == 0
    done = [p.done / p.total for p in pc.progress]
    assert done == sorted(done) and done[-1] == 1


def test_at_most_six_speeds_are_recorded_again() -> None:
    fan = simulated_fan("Exhaust")
    percents = tuple(float(p) for p in range(20, 71, 5))
    fan.rattles = {p: 500 + 13 * p for p in percents[:8]}
    pc = PC([fan], percents)
    (result,) = pc.run().profile.fans
    repeats = [p.to_repeat for p in pc.progress if p.stage == "repeat"]
    assert repeats == [6, 5, 4, 3, 2, 1]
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


def test_a_fan_that_ignores_its_command_is_named_instead_of_the_microphone() -> None:
    loud, usual = simulated_fan("Loud"), simulated_fan("Usual")
    loud.full_rpm, loud.stuck_rpm = 3000, 2900
    text = PC([usual, loud]).fails()
    assert text.startswith("Loud did not speed up")
    assert "deselect it" in text and "Usual" not in text
    assert "icrophone" not in text
    ended = PC([usual, loud]).failure()
    assert not ended.by_microphone, "another microphone would not help"


class DeafMicrophone(FakeMicrophone):
    """It hears the room and nothing of the fans."""

    @override
    def record(self, seconds: float) -> tuple[Floats, int]:
        samples, rate = super().record(seconds)
        rng = np.random.default_rng(self.takes)
        return rng.normal(size=len(samples)) / 99, rate


def test_fans_that_did_speed_up_leave_it_to_the_microphone() -> None:
    fan, blind = simulated_fan("Fan"), simulated_fan("Blind", has_speed_signal=False)
    pc = PC([fan, blind])
    pc.microphone.volume = 0.0
    assert "microphone" in pc.fails()
    deaf = PC([simulated_fan("Fan"), simulated_fan("Blind", has_speed_signal=False)])
    ended = deaf.failure(DeafMicrophone(deaf.link, deaf.clock))
    assert "quieter than the background noise" in str(ended) and ended.by_microphone


def test_muted_microphone_ends_the_test() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.microphone.volume = 0
    assert "No sound" in pc.fails()
    assert pc.speeds_heard("/exhaust")[:2] == [100, 0]
    assert 30 not in pc.speeds_heard("/exhaust")


class UnpluggedMicrophone(FakeMicrophone):
    @override
    def record(self, seconds: float) -> tuple[Floats, int]:
        if self.takes == ROOM:
            raise MicrophoneError("Desk Mic stopped. Was it unplugged?")
        return super().record(seconds)


def test_unplugged_microphone_ends_the_test() -> None:
    pc = PC([simulated_fan("Exhaust")])
    unplugged = UnpluggedMicrophone(pc.link, pc.clock)
    ended = pc.failure(unplugged)
    assert str(ended) == "Desk Mic stopped. Was it unplugged?"
    assert ended.by_microphone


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
    assert "Select at least one fan" in PC([]).fails()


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


@pytest.mark.parametrize("take", [FULL_SPEED, ROOM, FIRST_STEP])
def test_frozen_fancontrol_ends_a_recording(take: int) -> None:
    pc = PC([simulated_fan("Exhaust")])
    microphone = FreezingMicrophone(pc, take)
    assert pc.fails(microphone) == "FanControl has stopped responding."
    assert microphone.takes == take, "the recording was still under way"
    if take == ROOM:
        assert pc.link.commands[-1][2] == 0, "the fans were still off"
    microphone.release.set()


@pytest.mark.parametrize(("stage", "takes"), [("flush", 1), ("room", 1)])
def test_frozen_fancontrol_ends_a_wait(stage: Stage, takes: int) -> None:
    pc = PC([simulated_fan("Exhaust")])

    def freeze(progress: Progress) -> None:
        pc.link.frozen = progress.stage == stage

    test = SoundTest(
        pc.link, pc.microphone, pc.plan, Thresholds(), pc.clock, pc.clock.sleep
    )
    with pytest.raises(SoundTestError, match="FanControl has stopped responding"):
        test.run(freeze, pc.cancelled)
    assert pc.link.ended == 1
    assert pc.microphone.takes == takes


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


AT_ONCE_S = 0.35
"""Less than the test takes between two looks at FanControl."""


def seconds_to_stop(pc: PC, busy: threading.Event, microphone: Microphone) -> float:
    """From pressing Stop, as soon as it is busy, until the fans are back."""
    stopped_at: list[float] = []

    def stop() -> None:
        busy.wait(30)
        time.sleep(0.02)
        stopped_at.append(time.monotonic())
        pc.cancelled.set()

    threading.Thread(target=stop).start()
    assert pc.fails(microphone) == "You stopped the test."
    return pc.link.ended_at - stopped_at[0]


def test_stopping_does_not_wait_for_the_recording() -> None:
    pc = PC([simulated_fan("Exhaust")])
    microphone = EndlessMicrophone(pc)
    assert seconds_to_stop(pc, microphone.recording, microphone) < AT_ONCE_S
    microphone.release.set()


@pytest.mark.parametrize("work", ["judge_place", "record", "analyse_fan"])
def test_stopping_does_not_wait_for_an_analysis(
    work: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pc = PC([simulated_fan("Exhaust")])
    busy, release = threading.Event(), threading.Event()

    def takes_long(*_: object) -> None:
        busy.set()
        release.wait(30)

    monkeypatch.setattr(soundtest, work, takes_long)
    assert seconds_to_stop(pc, busy, pc.microphone) < AT_ONCE_S
    release.set()


def test_stopping_does_not_wait_for_the_next_look_at_the_fans() -> None:
    """With the real clock."""
    pc = PC([simulated_fan("Exhaust")])
    test = SoundTest(
        pc.link, pc.microphone, replace(pc.plan, countdown_s=1), Thresholds()
    )
    stopped_at: list[float] = []

    def stop() -> None:
        stopped_at.append(time.monotonic())
        pc.cancelled.set()

    def progressed(progress: Progress) -> None:
        if progress.stage == "microphone":
            threading.Timer(0.05, stop).start()

    with pytest.raises(SoundTestError, match="You stopped the test"):
        test.run(progressed, pc.cancelled)
    assert time.monotonic() - stopped_at[0] < AT_ONCE_S
    assert pc.link.ended == 1


# The heat


def warming(
    heat: Heat, percents: tuple[float, ...] = ALL, fans: int = 2, cpu_c: float = 45
) -> PC:
    names = ("Exhaust", "Intake", "Top")[:fans]
    pc = PC([simulated_fan(name) for name in names], percents)
    pc.link.heat, pc.link.cpu_c = heat, cpu_c
    return pc


def get_warm(pc: PC) -> None:
    """While the first fan is swept. Not enough for a flush in the middle of it."""

    def warm() -> None:
        pc.link.cpu_c = 72

    pc.microphone.after(FIRST_STEP, warm)


def flushes(pc: PC) -> int:
    """Without the one at the start."""
    return [p.stage for p in pc.progress].count("flush") - 1


HELD = "the other selected fans ran at 25%"


def test_a_cool_pc_is_not_flushed_between_the_fans() -> None:
    pc = warming(Heat(watts=15), (20, 30, 40, 50, 60, 70, 80))
    result = pc.run()
    assert flushes(pc) == 0
    assert [f.notes for f in result.profile.fans] == [[], []]
    assert pc.link.warmest_c < 50


def test_a_cool_pc_is_flushed_when_there_is_no_time_for_the_next_fan() -> None:
    pc = warming(Heat(watts=15))
    pc.run()
    assert flushes(pc) == 1


def test_a_warm_pc_is_flushed_between_the_fans() -> None:
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    get_warm(pc)
    pc.run()
    assert flushes(pc) == 1


def test_a_flush_lasts_until_the_pc_gets_no_cooler() -> None:
    def seconds(cpu_c: float) -> float:
        pc = warming(Heat(watts=56), FEW, cpu_c=cpu_c)
        pc.run()
        off = next(at for at, _, percent in pc.link.commands if percent == 0)
        return off - pc.link.commands[0][0]

    assert 20 <= seconds(45) < 35
    assert 60 < seconds(70) <= 122


def test_a_warm_pc_is_flushed_in_the_middle_of_a_sweep() -> None:
    pc = warming(Heat(watts=100, joules_per_c=400, fans_w_per_c=4))
    result = pc.run()
    assert flushes(pc) > 1
    for fan in result.profile.fans:
        assert [s.percent for s in fan.steps] == [*ALL], "it went on where it was"
        assert not any(HELD in note for note in fan.notes)
        assert fan.bad == []
    assert pc.link.warmest_c < 80, "before the guard had to act"
    assert any(name.endswith("/reference 2") for name in result.spectra)
    done = [p.done / p.total for p in pc.progress]
    assert done == sorted(done) and done[-1] == 1


def test_five_minutes_without_a_flush_are_the_most() -> None:
    pc = warming(Heat(watts=15), tuple(float(p) for p in range(20, 101, 2)), fans=1)
    pc.run()
    assert flushes(pc) >= 1
    still_since: float | None = None
    for at, _, percent in pc.link.commands:
        if percent == 0 and still_since is None:
            still_since = at
        elif percent == 100 and still_since is not None:
            assert at - still_since <= 301
            still_since = None


@pytest.mark.parametrize("noisy", [False, True])
def test_the_five_minutes_hold_while_another_fan_keeps_changing(noisy: bool) -> None:
    pc, card = pc_with_a_card(tuple(float(p) for p in range(20, 101, 4)))
    intake = simulated_fan("Intake")
    pc = PC([*pc.fans, intake], pc.percents)
    pc.link.card = card

    def turn_faster_or_slower() -> None:
        card.percent = 90 if card.percent == 30 else 30

    changes = {take: turn_faster_or_slower for take in range(16, 200, 3)}
    microphone = BusyMicrophone(pc, changes)
    if noisy:
        microphone.spoiled = set(range(17, 200, 2))
    pc.run(microphone)
    off = {"/exhaust": math.inf, "/intake": math.inf}
    longest = 0.0
    for at, fan, percent in pc.link.commands:
        if percent == 0:
            off[fan] = min(off[fan], at)
        elif percent == 100 and fan in off:
            longest = max(longest, at - off.pop(fan, math.inf))
            off[fan] = math.inf
    assert 200 < longest <= 301


def test_a_pc_that_warms_up_too_fast_keeps_the_other_fans_turning() -> None:
    pc = warming(Heat(watts=92, joules_per_c=200))
    result = pc.run()
    first, second = result.profile.fans
    assert any(HELD in note for note in second.notes)
    for fan in (first, second):
        assert [s.percent for s in fan.steps] == [*ALL]
    exhaust = pc.speeds_heard("/exhaust")
    assert 0 in exhaust[1:4] and exhaust[-1] == 25
    assert pc.link.ended == 1


def test_a_pc_that_warms_up_too_fast_even_at_25_percent_ends_the_test() -> None:
    pc = warming(Heat(watts=100, joules_per_c=150))
    ended = pc.failure()
    assert str(ended) == (
        "The test stopped because the PC heats up too quickly. Close demanding "
        "programs, let the PC cool down and select fewer fans, so the others keep "
        "cooling it."
    )
    assert ended.fans_back and ended.result is not None
    assert ended.result.profile.ended_by == "heat"
    assert ended.result.profile.unfinished is not None
    assert flushes(pc) < 12
    assert pc.link.warmest_c < 82


def test_a_finished_fan_is_kept_when_the_pc_warms_up_too_fast() -> None:
    pc = warming(Heat(watts=15))

    def busier(fan: str, percent: float) -> float:
        if (fan, percent) == ("/intake", 20):
            pc.link.heat = Heat(watts=100, joules_per_c=150)
        return percent

    pc.link.guard = busier
    result = pc.failure().result
    assert result is not None
    assert [f.name for f in result.profile.fans] == ["Exhaust"]
    assert [f.name for f in result.profile.remaining] == ["Intake"]


class SlowMicrophone(FakeMicrophone):
    """Its driver takes its time, so everything takes a multiple of what it should."""

    def __init__(self, pc: PC, extra_s: float) -> None:
        super().__init__(pc.link, pc.clock)
        self._pc = pc
        self._extra_s = extra_s

    @override
    def record(self, seconds: float) -> tuple[Floats, int]:
        self._pc.clock.now += self._extra_s
        return super().record(seconds)


def test_a_test_that_takes_much_longer_says_so_and_then_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A real recording is looked at each second, however long it takes.
    monkeypatch.setattr(soundtest, "_SLEPT_S", math.inf)
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")], ALL)
    ended = pc.failure(SlowMicrophone(pc, 60))
    planned_s = estimate_seconds(pc.plan)
    assert str(ended).startswith(
        "The test stopped because it took three times as long as planned."
    )
    assert planned_s * 3 <= pc.clock.now < planned_s * 3 + 60
    assert ended.fans_back and ended.result is not None
    assert [f.name for f in ended.result.profile.fans] == ["Exhaust"]
    slow = [p.slow for p in pc.progress]
    assert slow == sorted(slow) and slow[0] is False
    assert 0.4 < slow.index(True) / len(slow) < 0.9


def test_a_test_that_takes_a_little_longer_says_nothing() -> None:
    pc = PC([simulated_fan("Exhaust")], ALL)
    pc.run(SlowMicrophone(pc, 8))
    assert not any(p.slow for p in pc.progress)


def test_a_single_fan_has_no_others_to_keep_turning() -> None:
    pc = warming(Heat(watts=100, joules_per_c=150), (30, 40, 50, 60, 70, 80), fans=1)
    (result,) = pc.run().profile.fans
    assert len(result.steps) == 6
    assert not any(HELD in note for note in result.notes)


def test_a_pc_that_no_flush_cools_ends_the_test() -> None:
    pc = warming(Heat(watts=400, joules_per_c=300), cpu_c=70)
    ended = pc.failure()
    assert "the CPU got too hot" in str(ended)
    assert ended.fans_back and not ended.by_microphone
    assert pc.clock.now < 1200
    assert ended.result is not None and ended.result.profile.ended_by == "heat"
    (cpu,) = ended.result.profile.heat
    assert (cpu.name, cpu.limit_c) == ("Some CPU Package", 90)
    assert cpu.celsius >= 80, "as warm as it was then, not after the fans were back"


def test_a_resumed_test_flushes_too() -> None:
    pc, earlier = stopped_result()
    after = resumed(pc, earlier)
    after.link.heat = Heat(watts=15)
    after.run()
    stages = [p.stage for p in after.progress]
    assert stages.index("flush") < stages.index("room") < stages.index("step")


def test_a_fan_that_follows_a_ticked_one_is_noted() -> None:
    """It moves along with that one, which is no disturbance."""
    exhaust, intake = simulated_fan("Exhaust"), simulated_fan("Intake")
    pump, top = simulated_fan("AIO pump"), simulated_fan("Top")
    pump.fan = replace(pump.fan, maybe_pump=True, follows=("/top", "/exhaust"))
    top.fan = replace(top.fan, follows=("/exhaust",))
    pc = PC([exhaust, intake, pump, top])
    pc.plan = replace(pc.plan, fans=("/exhaust", "/intake"))

    def follow(fan: str, percent: float) -> float:
        if fan == "/exhaust":
            pump.percent = top.percent = max(percent, 40)
        return percent

    pc.link.guard = follow
    first, second = pc.run().profile.fans
    note = (
        "In FanControl, AIO pump and Top follow Exhaust. They ran at the same time, "
        "so this result includes their sound, and a hum may come from those fans"
    )
    assert note in first.notes
    assert not any("follow" in one for one in second.notes)
    assert not any("(repeat)" in p.message for p in pc.progress)


@pytest.mark.parametrize("signal", [True, False])
def test_fans_that_never_stop_are_swept_all_the_same(signal: bool) -> None:
    pc = PC([simulated_fan(n, has_speed_signal=signal) for n in ("Exhaust", "Intake")])
    for fan in pc.fans:
        fan.never_stops = True
    result = pc.run()
    assert all(len(f.steps) == 3 for f in result.profile.fans)
    told = [any("did not stop" in n for n in f.notes) for f in result.profile.fans]
    assert told == [signal, signal], "without a signal nobody knows"


CARD = "/gpu-nvidia/0/control/1"


@pytest.mark.parametrize("signal", [True, False])
def test_a_card_that_keeps_its_fans_turning_holds_one_speed(signal: bool) -> None:
    """At 0% it would have them back, and start and stop them as it likes."""
    card = simulated_fan("Card", identifier=CARD, has_speed_signal=signal)
    pc = PC([simulated_fan("Exhaust"), card])
    pc.link.guard = lambda fan, percent: max(percent, 30) if fan == CARD else percent
    exhaust, tested = pc.run().profile.fans
    assert [s.percent for s in exhaust.steps] == [30, 45, 60]
    assert [s.percent for s in tested.steps] == [30, 45, 60]
    assert 25 in {percent for _, fan, percent in pc.link.commands if fan == CARD}


STAGES: tuple[Stage, ...] = (
    "microphone",
    "flush",
    "room",
    "step",
    "background",
)


@pytest.mark.parametrize("stage", STAGES)
def test_stopping_in_any_stage_gives_the_fans_back(stage: Stage) -> None:
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    asked: list[float] = []

    def look(progress: Progress) -> None:
        if progress.stage == stage and not asked:
            asked.append(pc.clock.now)
            pc.cancelled.set()

    test = SoundTest(
        pc.link, pc.microphone, pc.plan, Thresholds(), pc.clock, pc.clock.sleep
    )
    with pytest.raises(SoundTestError, match="You stopped the test") as ended:
        test.run(look, pc.cancelled)
    assert ended.value.fans_back and pc.link.ended == 1
    assert pc.clock.now - asked[0] < 1


def test_stopping_in_the_middle_of_a_flush() -> None:
    pc = PC([simulated_fan("Exhaust"), simulated_fan("Intake")])
    get_warm(pc)

    def stop_later(seconds: float) -> None:
        pc.clock.sleep(seconds)
        latest = [percent for _, _, percent in pc.link.commands[-2:]]
        if len(pc.microphone.heard) == SECOND_BACKGROUND and latest == [100, 100]:
            pc.cancelled.set()

    test = SoundTest(
        pc.link, pc.microphone, pc.plan, Thresholds(), pc.clock, stop_later
    )
    with pytest.raises(SoundTestError, match="You stopped the test") as ended:
        test.run(pc.progress.append, pc.cancelled)
    assert ended.value.result is not None, "the first fan was finished"
    assert pc.link.ended == 1


# What the chart of the temperatures shows


def heat_of(profile: Profile) -> HeatHistory:
    assert profile.temperatures is not None
    return profile.temperatures


def phases_of(result: SoundTestResult) -> list[str]:
    return [p.fan or p.kind for p in heat_of(result.profile).phases]


def test_the_phases_of_a_whole_test_are_kept(whole: tuple[PC, SoundTestResult]) -> None:
    pc, result = whole
    history = heat_of(result.profile)
    assert phases_of(result) == [
        *("full speed", "off", "Exhaust"),
        *("full speed", "off", "Intake"),
    ]
    assert all(a.end_s == b.start_s for a, b in pairwise(history.phases))
    assert history.phases[0].start_s == pytest.approx(5, abs=0.1), "after the countdown"
    assert history.end_s == pytest.approx(pc.clock.now, abs=0.1)
    assert history.guards_s == ()


def test_the_temperatures_are_those_the_test_read_anyway(
    whole: tuple[PC, SoundTestResult],
) -> None:
    pc, result = whole
    history = heat_of(result.profile)
    (cpu,) = history.parts
    assert (cpu.name, cpu.guard_from_c, set(cpu.celsius)) == ("CPU", 80, {45})
    read_at = {round(at, 1) for at in pc.link.read_at}
    assert set(history.at_s) <= read_at
    assert all(b - a >= 0.9 for a, b in pairwise(history.at_s))
    assert len(history.at_s) > 100


def test_a_flush_shows_as_falling_temperatures() -> None:
    pc = warming(Heat(watts=100, joules_per_c=400, fans_w_per_c=4))
    history = heat_of(pc.run().profile)
    (cpu,) = history.parts
    shown = dict(zip(history.at_s, cpu.celsius, strict=True))
    flushed = [p for p in history.phases if p.kind == "full speed"][1:]
    assert len(flushed) == flushes(pc)
    for flush in flushed:
        during = [c for at, c in shown.items() if flush.start_s <= at <= flush.end_s]
        first, last = during[0], during[-1]
        assert first is not None and last is not None and last < first - 5


def test_fans_that_do_not_all_stand_still_are_not_called_off() -> None:
    result = warming(Heat(watts=92, joules_per_c=200)).run()
    kinds = phases_of(result)
    assert kinds[1] == "off" and kinds[-2] == "slow"
    card = simulated_fan("Card")
    card.never_stops = True
    assert phases_of(PC([card]).run()) == ["full speed", "slow", "Card"]


def test_the_window_gets_the_temperatures_about_once_a_second() -> None:
    pc = PC([simulated_fan("Exhaust")])
    shown: list[HeatHistory] = []
    pc.plan = replace(pc.plan, on_heat=shown.append)
    history = heat_of(pc.run().profile)
    assert shown[-1] == history
    samples = [len(h.at_s) for h in shown]
    assert samples == sorted(samples)
    assert len(shown) <= pc.clock.now / 0.9 + len(history.phases) + 1


def test_a_chart_that_fails_ends_no_test(caplog: pytest.LogCaptureFixture) -> None:
    pc = PC([simulated_fan("Exhaust")])

    def fail(history: HeatHistory) -> None:
        raise RuntimeError("no room")

    pc.plan = replace(pc.plan, on_heat=fail)
    result = pc.run()
    assert [len(f.steps) for f in result.profile.fans] == [3]
    assert result.profile.temperatures is None
    assert [r.message for r in caplog.records].count(
        "Temperatures are no longer recorded for the chart"
    ) == 1


def test_the_moment_a_guard_sped_up_the_fans_is_marked() -> None:
    pc = PC([simulated_fan("Exhaust")])
    history = heat_of(pc.run(WarmMicrophone(pc, {ROOM})).profile)
    (moment,) = history.guards_s
    room, flush = history.phases[1:3]
    assert room.start_s < moment <= flush.start_s
    calm = PC([simulated_fan("Exhaust")])
    calm.link.guard = lambda fan, percent: 60 if percent == 45 else percent
    assert heat_of(calm.run().profile).guards_s == (), "not the heat"


def test_a_test_stopped_in_the_first_seconds_has_what_there_was() -> None:
    pc = PC([simulated_fan("Exhaust")])
    pc.microphone.after(1, pc.cancelled.set)
    result = pc.failure().result
    assert result is not None and phases_of(result) == ["full speed", "off"]


def test_a_resumed_test_goes_on_with_the_chart() -> None:
    pc, earlier = stopped_result()
    result = resumed(pc, earlier).run()
    assert phases_of(earlier) == [
        *("full speed", "off", "Exhaust"),
        *("off", "Intake"),
    ]
    assert phases_of(result) == [
        *phases_of(earlier),
        *("break", "full speed", "off", "Intake"),
    ]


def test_a_resumed_test_that_ends_soon_shows_that_too() -> None:
    pc, earlier = stopped_result()
    after = resumed(pc, earlier)
    after.microphone.after(1, after.cancelled.set)
    result = after.failure().result
    assert result is not None
    assert phases_of(result)[-3:] == ["break", "full speed", "off"]


def test_a_resumed_test_that_never_had_the_fans_adds_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pc, earlier = stopped_result()
    after = resumed(pc, earlier)

    def refuse(*_: object, **__: object) -> None:
        raise FanControlError("FanControl was closed.")

    monkeypatch.setattr(after.link, "begin", refuse)
    result = after.failure().result
    assert result is not None
    assert result.profile.temperatures == earlier.profile.temperatures
