from dataclasses import replace
from itertools import pairwise

import pytest

from acousticurve.analysis import FanResult, StepResult
from acousticurve.dsp.badspeeds import BadRange
from acousticurve.fancontrol.model import Readings
from acousticurve.measure.heat_history import HeatHistory, HeatPhase, PartHeat
from acousticurve.measure.model import (
    Heard,
    Progress,
    SoundTestPlan,
    SoundTestResult,
    Stage,
)
from acousticurve.measure.soundtest import fan_shares, start_seconds
from acousticurve.profile.store import Profile
from acousticurve.ui.pages import Message
from acousticurve.ui.running import RunningTest

PLAN = SoundTestPlan(("a", "b"))
NAMES = {"a": "Rear exhaust", "b": "Front intake", "c": "Top", "d": "CPU cooler"}
TOTAL = 3 + 17 + 18
RECORDING_S = 16
"""One speed as planned, with the wait before it."""
BREAK_S = 73
"""A flush as planned, with the background after it."""


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


class Run:
    """A test that takes as long as planned, times pace."""

    def __init__(self, plan: SoundTestPlan = PLAN, pace: float = 1.0) -> None:
        self.clock = Clock()
        self.pace = pace
        self.test = RunningTest(plan, NAMES, self.clock)
        self.done = 0
        self.minutes: list[int | None] = []
        """Shown after each message and each second."""
        self.at_s: list[float] = []

    def say(self, stage: Stage, fan: str | None = None) -> None:
        self.tell(Progress(stage, "What happens", self.done, TOTAL, fan=fan))

    def tell(self, progress: Progress) -> None:
        self.test.add(replace(progress, done=self.done))
        self.look()

    def wait(self, seconds: float) -> None:
        for _ in range(round(seconds * self.pace)):
            self.clock.now += 1
            self.look()

    def look(self) -> None:
        self.minutes.append(self.test.minutes_left())
        self.at_s.append(self.clock.now)

    def off_by(self) -> list[float]:
        """How many minutes too much each time showed, now that the test is over."""
        return [
            shown - (self.clock.now - at) / 60
            for shown, at in zip(self.minutes, self.at_s, strict=True)
            if shown is not None
        ]

    def start(self) -> None:
        for stage in ("countdown", "flush", "room"):
            self.say(stage)
            self.wait(start_seconds(PLAN) / 3)
        self.done = 3

    def sweep(self, fan: str, speeds: int = 17) -> None:
        first, later = fan_shares(PLAN)
        if self.done > 3:
            self.say("flush", fan)
            self.wait(later.seconds - first.seconds)
            self.done += 1
        unit = first.seconds / 17
        for percent in PLAN.percents[:speeds]:
            told = Progress("step", "Listening", 0, TOTAL, fan=fan, percent=percent)
            self.tell(told)
            self.wait(unit)
            self.done += 1
            self.tell(replace(told, heard=Heard(percent, percent / 5, percent < 30)))

    def measure(
        self,
        fan: str,
        *,
        breaks: tuple[int, ...],
        break_s: float = BREAK_S,
        repeats: int = 3,
    ) -> None:
        """A whole fan. breaks: how many of its speeds are done at each flush."""
        if self.done > 3:
            self.done += 1  # its own background
        for i, percent in enumerate(PLAN.percents):
            if i in breaks:
                self.say("flush", fan)
                self.wait(break_s)
            told = Progress("step", "Listening", 0, TOTAL, fan=fan, percent=percent)
            self.tell(told)
            self.wait(RECORDING_S)
            self.done += 1
            self.tell(replace(told, heard=Heard(percent, percent / 5, percent < 30)))
        for left in range(repeats, 0, -1):
            self.repeat(fan, left)
            self.wait(RECORDING_S)
        finished = result_of(fan, fan).profile.fans[0]
        self.tell(Progress("step", "Finished", 0, TOTAL, fan=fan, finished=finished))

    def repeat(self, fan: str, left: int) -> None:
        self.tell(Progress("repeat", "Again", 0, TOTAL, fan=fan, to_repeat=left))


def result_of(name: str, fan: str) -> SoundTestResult:
    steps = [
        StepResult(p, p * 15, -80 + p / 5, 1, p < 30, True, [], [])
        for p in PLAN.percents
    ]
    bad = [BadRange(45, 55, None, None)] if fan == "a" else []
    found = FanResult(name, fan, steps, [], bad, [], [], [])
    return SoundTestResult(
        Profile("Mic", "webcam", "exclusive", None, [found], room_db=-80), {}
    )


def test_before_the_first_message() -> None:
    test = Run().test
    assert (test.title, test.minutes_left()) == ("Starting", None)
    names = ["Setup", "Rear exhaust", "Front intake", "Pairs"]
    assert [p.name for p in test.parts()] == names
    assert sum(p.share for p in test.parts()) == pytest.approx(1)
    assert [f.message for f in test.fans(None)] == [Message("none", "", "Waiting")] * 2


def test_says_what_happens_now() -> None:
    run = Run()
    run.tell(Progress("room", "All fans are off", 0, TOTAL, "Hearing your room."))
    assert (run.test.title, run.test.text) == ("All fans are off", "Hearing your room.")
    run.start()
    run.sweep("a", 6)
    run.tell(
        Progress(
            "step",
            "Measuring Rear exhaust at 50%",
            0,
            TOTAL,
            fan="a",
            percent=50,
        )
    )
    assert run.test.text == "Fan 1 of 2."
    now = Readings({"a": 760.4}, {"a": 50.0}, {})
    rear, front = run.test.fans(now)
    assert rear.message.text == "Now at 50%, 760 RPM"
    assert run.test.fans(None)[0].message.text == "Now at 50%"
    assert front.message.text == "Waiting"
    assert [b.state for b in rear.strip.bars[:8]] == [
        "hidden",
        "hidden",
        "measured",
        "measured",
        "measured",
        "measured",
        "measuring",
        "waiting",
    ]
    assert rear.strip.spoken == "Rear exhaust: 6 of 17 speeds measured"
    assert rear.strip.bars[5].height == pytest.approx(9 / 24)
    assert rear.strip.lines == pytest.approx([10 / 24, 20 / 24])


def test_a_flush_belongs_to_the_fan_that_comes_next() -> None:
    run = Run()
    run.start()
    run.sweep("a")
    assert [p.done for p in run.test.parts()][:3] == [1, 1, 0]
    run.say("flush", "b")
    assert run.test.parts()[2].current
    assert run.test.fans(None)[1].message.text == "Full speed, cooling the PC"
    run.say("background", "b")
    assert run.test.fans(None)[1].message.text == "Stopped, recording background noise"


def test_parts_fill_up() -> None:
    run = Run()
    run.start()
    run.sweep("a", 8)
    room, rear, front, _ = run.test.parts()
    assert (room.done, room.current) == (1, False)
    assert rear.current and rear.done == pytest.approx(8 / 17)
    assert (front.done, front.current) == (0, False)


def test_the_pairs_at_the_end_have_a_part_of_their_own() -> None:
    run = Run()
    run.start()
    for fan in ("a", "b"):
        run.measure(fan, breaks=())
    assert run.done == TOTAL
    for done, left_min in ((0, 1), (1, 1)):
        run.test.add(Progress("pair", "Both", TOTAL + done, TOTAL + 2))
        assert run.test.hears_pairs
        assert run.test.minutes_left() == left_min
        pairs = run.test.parts()[-1]
        assert pairs.current
        assert [p.done for p in run.test.parts()][:3] == [1, 1, 1]
    run.test.add(Progress("restoring", "Restoring", TOTAL + 2, TOTAL + 2))
    assert run.test.parts()[-1].done == 1 and not run.test.hears_pairs


def test_a_finished_fan_shows_its_verdict() -> None:
    run = Run()
    run.start()
    run.sweep("a")
    result = result_of("Rear exhaust", "a")
    finished = result.profile.fans[0]
    done = Progress(
        "step", "Rear exhaust is finished", 0, TOTAL, fan="a", finished=finished
    )
    run.tell(replace(done, result=result))
    rear = run.test.fans(None)[0]
    assert rear.message == Message("problem", "", "Hums at 45 to 55%")
    assert "hums" in {b.state for b in rear.strip.bars}
    assert run.test.parts()[1].done == 1


def test_a_resumed_test_starts_with_the_finished_fans() -> None:
    earlier = result_of("Rear exhaust", "a")
    run = Run(replace(PLAN, earlier=earlier))
    assert [p.name for p in run.test.parts()] == ["Setup", "Front intake", "Pairs"]
    rear, front = run.test.fans(None)
    assert rear.message.text == "Hums at 45 to 55%"
    assert front.message.text == "Waiting"
    run.start()
    run.say("step", "b")
    assert run.test.text == "Fan 1 of 1."


def test_a_test_that_takes_long_says_so() -> None:
    run = Run()
    run.start()
    run.sweep("a", 6)
    step = Progress("step", "Listening", 0, TOTAL, fan="a", percent=50)
    before = run.minutes[-1]
    run.clock.now += 1200
    run.tell(replace(step, slow=True))
    assert run.test.text == (
        "Fan 1 of 2. The test is taking much longer than planned. It will stop at "
        "three times the planned time and keep the results of finished fans."
    )
    now = run.minutes[-1]
    assert before is not None and now is not None and now > before


@pytest.mark.parametrize("pace", [0.7, 1.0, 1.4])
def test_minutes_left_of_a_test_that_goes_as_planned(pace: float) -> None:
    run = Run(pace=pace)
    run.start()
    assert set(run.minutes) == {None}, "nothing is known before the first fan"
    run.measure("a", breaks=(9,))
    run.measure("b", breaks=(0,))
    shown = [m for m in run.minutes if m is not None]
    whole = sum(share.seconds for share in fan_shares(PLAN)) / 60
    assert shown[0] == pytest.approx(whole, abs=1.5)
    assert shown[-1] == 1
    off_by = run.off_by()
    # A minute that has begun counts as a whole one.
    assert all(-2 <= minutes <= 3 for minutes in off_by[len(off_by) // 2 :])


FOUR = SoundTestPlan(("a", "b", "c", "d"))


def warm_pc() -> Run:
    """It has to cool down after every fourth speed, and for longer than planned."""
    run = Run(FOUR)
    run.start()
    run.measure("a", breaks=(4, 8, 12, 16), break_s=120, repeats=5)
    for fan in ("b", "c", "d"):
        run.measure(fan, breaks=(0, 4, 8, 12, 16), break_s=120, repeats=5)
    return run


def test_minutes_left_go_up_when_the_pc_needs_more_cooling_breaks() -> None:
    run = warm_pc()
    shown = [m for m in run.minutes if m is not None]
    assert shown[0] == 25 and max(shown) >= 35
    off_by = run.off_by()
    assert abs(off_by[0]) > 20, "nobody could know"
    assert all(abs(minutes) <= 8 for minutes in off_by[len(off_by) // 2 :])


def test_minutes_left_do_not_jump_about() -> None:
    shown = [m for m in warm_pc().minutes if m is not None]
    assert all(m % 5 == 0 for m in shown if m > 20)
    changes = [(a, b) for a, b in pairwise(shown) if a != b]
    ups = [change for change in changes if change[0] < change[1]]
    assert ups == changes[: len(ups)], "up while the test shows that it is slower"
    assert len(ups) <= 3


def test_speeds_to_repeat_count_as_time() -> None:
    """Each takes about half a minute here."""
    run = Run(pace=2)
    run.start()
    run.measure("a", breaks=(9,))
    run.sweep("b")
    run.repeat("b", 6)
    minutes = run.minutes[-1]
    assert minutes is not None and 2 <= minutes <= 4


def warmed(cpu: tuple[float, ...], *phases: HeatPhase) -> HeatHistory:
    return HeatHistory(
        tuple(range(len(cpu))), (PartHeat("CPU", 75, cpu),), phases or ()
    )


def test_a_screen_reader_hears_of_the_temperatures_once_in_each_phase() -> None:
    test = Run().test
    before = test.temperatures(fahrenheit=False)
    assert before.lines == () and before.spoken == "Temperatures. No reading yet."
    flush = HeatPhase("full speed", 0, 1)
    said: list[str] = []
    for history in (
        warmed((50,), flush),
        warmed((50, 48), replace(flush, end_s=2)),
        warmed((50, 48, 46), replace(flush, end_s=3), HeatPhase("off", 3, 3)),
        warmed((50, 48, 46, 47), replace(flush, end_s=3), HeatPhase("slow", 3, 4)),
    ):
        test.show_heat(history)
        chart = test.temperatures(fahrenheit=False)
        assert chart.lines[0].values == history.parts[0].celsius
        said.append(chart.spoken)
    assert said[0] == said[1] and said[0].endswith("CPU 50 °C.")
    assert said[2] == said[3]
    assert said[2] == "Temperatures. Now: selected fans stopped. CPU 46 °C."


def test_the_chart_is_made_only_when_something_is_new() -> None:
    test = Run().test
    test.show_heat(warmed((50, 48), HeatPhase("off", 0, 1)))
    first = test.temperatures(fahrenheit=False)
    assert test.temperatures(fahrenheit=False) is first
    assert test.temperatures(fahrenheit=True).lines[0].reading == "118 °F"


def test_no_phase_goes_on_while_the_fans_are_given_back() -> None:
    run = Run()
    run.test.show_heat(warmed((50, 48), HeatPhase("off", 0, 1)))
    assert run.test.temperatures(fahrenheit=False).present == "Selected fans stopped"
    run.say("restoring")
    chart = run.test.temperatures(fahrenheit=False)
    assert (chart.present, chart.until) == ("", 5)
