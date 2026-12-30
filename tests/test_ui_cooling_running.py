from dataclasses import replace

import pytest
from cooling_results import (
    CPU,
    EVERYTHING,
    EXHAUST,
    FANS,
    GPU,
    LIMITS,
    WHOLE,
    full,
    result_of,
)

from acousticurve.analysis import FanResult, StepResult
from acousticurve.fancontrol.model import Readings, Temperature
from acousticurve.measure.cooling import CoolingProgress, CoolingStage
from acousticurve.measure.cooling_model import CoolingResult, CoolingTestPlan
from acousticurve.profile.store import Profile
from acousticurve.ui.cooling_running import CoolingHeat, RunningCooling
from acousticurve.ui.pages import CoolingPage
from acousticurve.ui.services import CoolingSetup

SOUND = Profile("Webcam", "webcam", "exclusive", None, [])
QUICK = CoolingTestPlan.quick(tuple(FANS))
TEMPERATURES = [
    Temperature(CPU, "CPU Package", 90),
    Temperature(GPU, "GPU Core", 85),
]


class Run:
    def __init__(
        self,
        plan: CoolingTestPlan = QUICK,
        earlier: CoolingResult | None = None,
        sound: Profile = SOUND,
    ) -> None:
        self.now = 1000.0
        setup = CoolingSetup(plan, LIMITS, sound, earlier)
        self.test = RunningCooling(setup, FANS, TEMPERATURES, lambda: self.now)
        self.heat = CoolingHeat(TEMPERATURES, FANS, lambda: self.now)

    def tell(
        self,
        stage: CoolingStage,
        message: str = "",
        fan: str | None = None,
        *,
        left_s: float | None = 3000.0,
        **more: float,
    ) -> CoolingPage:
        now = CoolingProgress(
            stage,
            message,
            int(more.get("done", 0)),
            int(more.get("total", 5)),
            left_s,
            more.get("everyday_s", 0.0),
            EVERYTHING,
            fan,
            more.get("percent", 40.0 if fan else None),
            int(more.get("round", 0)),
            others=more.get("others", 100.0),
            cores=int(more.get("cores", 0)),
        )
        self.heat.told(now)
        self.test.add(now)
        return self.page()

    def read(self, cpu: float, gpu: float) -> None:
        readings = Readings(
            {"a": 620.0, "b": None}, {"a": 40.0, "b": 100.0}, {CPU: cpu, GPU: gpu}
        )
        self.test.show(readings)
        self.now += 1
        if (history := self.heat.read(readings)) is not None:
            self.test.show_heat(history)

    def page(self) -> CoolingPage:
        return self.test.page(stopping=False, fahrenheit=False)


def test_the_title_says_what_happens_now() -> None:
    run = Run()
    assert run.page().title == "Starting"
    page = run.tell("cool-down", "Letting the PC cool down")
    assert page.title == "Letting the PC cool down"
    assert page.text.endswith("after 5 minutes at the latest.")
    busy = "Letting the PC cool down. Already under load: CPU. Close demanding programs"
    assert run.tell("cool-down", busy).text == (
        "Already under load: CPU. Close demanding programs."
    )
    page = run.tell("load-rise", "CPU, GPU and RAM load, all fans at 100%")
    assert page.title == "Measuring all fans at 100%"
    assert page.text.startswith("CPU, GPU and RAM load.")
    page = run.tell("step", "Load, Exhaust at 40%", "a", done=1)
    assert page.title == "Measuring Exhaust at 40%"
    page = run.tell("step", "Load, Exhaust at 40% again: the load changed", "a", done=1)
    assert page.text.endswith("Measured once more, because the load changed.")
    hot = "CPU is heating up: all fans at 100% until it cools down"
    page = run.tell("step", hot, "a", done=2)
    assert page.title == "CPU is heating up"
    assert page.text == "All fans at 100% until it cools down."
    page = run.tell("check", "Calculating the new speeds", done=4)
    assert page.title == "Calculating the new speeds" and page.text == ""
    checking = "Checking the new speeds together (round 1)"
    page = run.tell("check", f"{checking}: CPU load", done=4, round=1)
    assert page.title == checking and "calculated speeds" in page.text


def test_the_title_says_at_which_speed_all_fans_run() -> None:
    run = Run()
    page = run.tell("shared", "Load, all fans at 60%", percent=60)
    assert page.title == "Measuring all fans at 60%"
    assert "far enough below its limit" in page.text
    assert "compared with these temperatures" in page.text
    page = run.tell("step", "", "a", done=2, percent=30, others=60)
    assert page.title == "Measuring Exhaust at 30%"
    assert page.text.endswith("All other fans in the test run at 60%.")
    page = run.tell("step", "", "a", done=2, others=100)
    assert page.text.endswith("All other fans in the test run at 100%.")
    hot = "CPU is heating up: all fans at 100% until it cools down"
    assert run.tell("shared", hot).title == "CPU is heating up"
    page = run.tell("repeat", "Load, all fans at 60% again", done=4, percent=60)
    assert page.title == "Measuring all fans at 60%"
    assert "measured before" in page.text and "compared" not in page.text


def test_it_says_what_the_first_step_is_for() -> None:
    message = "Load, all fans at 100%"
    alone = Run(CoolingTestPlan((*FANS,), ((("cpu",)),), (40.0,)))
    assert "compared with these" in alone.tell("load-rise", message).text
    together = Run().tell("load-rise", message).text
    assert "room to slow all fans down" in together and "compared" not in together


def test_a_fan_that_needs_more_to_spin_is_not_said_to_run_as_slowly() -> None:
    steps = [StepResult(65, 900, -40, 1, False, True, [], [])]
    fan = FanResult("Intake", "b", steps, [], [], [], [], [])
    run = Run(sound=replace(SOUND, fans=[fan]))
    page = run.tell("step", "", "a", done=2, percent=30, others=60)
    assert "at 60%, or faster if they need that to spin." in page.text


@pytest.mark.parametrize(
    ("seconds", "left"),
    [
        (30, ("1", "minute left")),
        (2500, ("42", "minutes left")),
        (3600, ("1 h", "left")),
        (18660, ("5 h 11 min", "left")),
        (0, ("", "")),
    ],
)
def test_the_time_left(seconds: float, left: tuple[str, str]) -> None:
    page = Run().tell("step", "", "a", done=1, left_s=seconds)
    assert (page.time_left, page.time_unit) == left


def test_it_says_when_nobody_knows_how_long_it_takes() -> None:
    page = Run().tell("step", "", "a", done=1, left_s=None)
    assert (page.time_left, page.time_unit) == ("", "")
    assert page.text.endswith(
        "This takes longer than expected, so nobody can tell how much time is left."
    )


def test_normal_use_can_be_skipped_and_calls_people_back_at_its_end() -> None:
    run = Run(replace(QUICK, everyday_s=1800))
    page = run.tell("everyday", "Use your PC as usual", everyday_s=1500, left_s=5000)
    assert page.title == "Use your PC as usual"
    assert (page.time_left, page.can_skip, page.starts_soon) == ("25", True, False)
    assert run.test.in_everyday
    assert page.parts[0].name == "Normal use" and page.parts[0].current
    assert page.parts[0].done == pytest.approx(1 / 6)
    page = run.tell("everyday", "Use your PC as usual", everyday_s=60, left_s=3500)
    assert page.starts_soon and page.messages[0].fact == "The load starts in a minute."
    page = run.tell("cool-down", "Letting the PC cool down")
    assert not page.can_skip and page.messages == ()


def done(page: CoolingPage) -> list[tuple[str, float, bool]]:
    return [(p.name, round(p.done, 2), p.current) for p in page.parts]


def test_the_bar_has_a_part_for_each_fan() -> None:
    run = Run()
    names = ["All fans", "Exhaust", "Intake", "Check"]
    assert [p.name for p in run.page().parts] == names
    assert sum(p.share for p in run.page().parts) == pytest.approx(1)
    page = run.tell("shared", "", done=1, percent=60)
    assert done(page)[0] == ("All fans", 0.5, True)
    page = run.tell("step", "", "a", done=2)
    assert done(page)[:2] == [("All fans", 1, False), ("Exhaust", 0, True)]
    run.now += 280
    assert done(run.page())[1] == ("Exhaust", 0.5, True)
    run.now += 2000
    assert done(run.page())[1] == ("Exhaust", 0.95, True)
    page = run.tell("step", "", "b", done=3)
    assert [current for _, _, current in done(page)] == [False, False, True, False]
    page = run.tell("check", "Checking", done=5, round=1)
    assert done(page)[-1] == ("Check", 0.25, True)
    page = run.tell("check", "Checking", done=5, round=3)
    assert done(page)[-1] == ("Check", 0.95, True)


def test_the_bar_of_a_test_that_goes_on_has_what_is_missing() -> None:
    half = result_of(full(), EXHAUST)
    page = Run(earlier=half).tell("load-rise", "", done=1)
    assert done(page) == [
        ("All fans", 0, True),
        ("Intake", 0, False),
        ("Check", 0, False),
    ]
    page = Run(earlier=WHOLE).tell("cool-down", "", done=5)
    assert [p.name for p in page.parts] == ["Check"], "only that is left"


def test_a_full_test_has_a_part_for_each_load_that_the_pc_can_run() -> None:
    plan = CoolingTestPlan(tuple(FANS), everyday_s=0)
    run = Run(plan)
    assert [p.name for p in run.page().parts] == [
        "CPU load",
        "GPU load",
        "CPU, GPU and RAM load",
        "Check",
    ]
    shorter = replace(plan, loads=(("cpu",), ("cpu", "ram")))
    run.test.measured(result_of(full(loads=("cpu",)), plan=shorter))
    assert [p.name for p in run.page().parts] == [
        "CPU load",
        "CPU and RAM load",
        "Check",
    ]


def test_what_each_fan_does_fills_up() -> None:
    run = Run()
    run.read(70, 60)
    page = run.tell("step", "", "a", done=1)
    assert [f.message.text for f in page.fans] == [
        "Now at 40%, 620 RPM.",
        "Not measured yet.",
    ]
    run.test.measured(result_of(full(), EXHAUST))
    page = run.tell("step", "", "b", done=2)
    assert [f.message.text for f in page.fans] == [
        "CPU 6 °C warmer at 40%.",
        "Now at 100%.",
    ]


def test_the_chart_has_the_limit_of_the_hottest_part() -> None:
    run = Run()
    assert run.test.temperatures(fahrenheit=False).lines == ()
    run.tell("load-rise")
    run.read(70, 72)
    run.tell("shared", "", percent=60)
    run.read(71, 72)
    run.tell("step", "", "a", done=1)
    run.read(72, 73)
    chart = run.test.temperatures(fahrenheit=False)
    assert (chart.line_text, chart.speeds_up_from) == ("Your GPU limit, 80 °C", 80)
    assert [(b.kind, b.name) for b in chart.bands] == [
        ("full speed", "All fans in the test at 100%"),
        ("fan", "All fans at 60%"),
        ("fan", "Exhaust"),
    ]
    assert [k.kind for k in chart.key] == ["full speed", "fan"]
    # One that needs more than the others to spin is measured at 100%.
    assert chart.key[1].text == "Fan name: the fan being measured"
    run.read(84, 73)
    chart = run.test.temperatures(fahrenheit=True)
    assert (chart.line_text, chart.speeds_up_from) == ("Your CPU limit, 185 °F", 185)


def test_a_lost_fancontrol_comes_before_all_else() -> None:
    run = Run()
    run.tell("step", "", "a", done=1)
    run.test.add(CoolingProgress("restoring", "Your fans", 1, 4, lost=True))
    page = run.page()
    assert page.title == "Your fans may still run at the speeds of the test"
    assert "start it now" in page.text
    assert page.stopping and page.time_left == ""


def test_a_fancontrol_that_answers_again_before_normal_use_is_not_lost() -> None:
    run = Run(replace(QUICK, everyday_s=1800))
    run.test.add(CoolingProgress("restoring", "Your fans", 0, 4, lost=True))
    run.tell("everyday", "Use your PC as usual", everyday_s=1500)
    assert not run.test.lost and run.page().can_skip


def test_the_title_says_how_many_cores_are_busy() -> None:
    run = Run()
    page = run.tell("few-cores", "Load, CPU load on 4 cores", done=1, cores=4)
    assert page.title == "Measuring with only 4 busy cores"
    assert page.text.startswith("All fans at 100%. Many games keep only a few")
    page = run.tell("few-cores", "", done=1, cores=1, percent=60)
    assert page.title == "Measuring with only 1 busy core"
    assert page.text.startswith("All fans at 60%.")
    page = run.tell("check", "", done=5, cores=4, round=2)
    assert page.title == "Checking the new speeds with only 4 busy cores"


def test_the_bar_does_not_go_back_for_a_few_cores() -> None:
    run = Run()
    run.tell("load-rise", "", total=6, done=0)
    shown: list[float] = []
    for stage, cores in (("few-cores", 4), ("few-cores", 2), ("shared", 0)):
        for _ in range(3):
            run.now += 45
            page = run.tell(stage, "", total=6, done=1, cores=cores, percent=80)
            shown.append(sum(part.done * part.share for part in page.parts))
    assert shown == sorted(shown)
