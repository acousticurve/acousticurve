"""The cooling test's page in every state, and what becomes of the fans."""

import itertools
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import override

import pytest
from cooling_rig import CHECKED, CPU, EVERYDAY, GPU, HALF, STEP, WHOLE, CoolingRig
from test_ui_session import EXHAUST, INTAKE, FakeLink

from acousticurve.fancontrol.model import Readings, Temperature
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.ui.pages import Next

CLOSE = (
    "CPU Package got above its limit with every tested fan at full speed, so the "
    "test stopped."
)
UNCONFIRMED = (
    "The new speeds are not confirmed: with them, CPU Package still came too close to "
    "its limit under load."
)
VRM = "/lpc/x/temperature/4"
LOWER = {CPU: 75.0, GPU: 75.0}
"""The page of this rig allows 80 °C for the CPU."""


def with_sound(result: CoolingResult) -> CoolingResult:
    """As it is once it was measured with the sound test of this rig."""
    return replace(result, sound_file="Results 28 December.json")


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[CoolingRig]:
    rig = CoolingRig(tmp_path)
    yield rig
    rig.let_go.set()
    rig.session.close()


def test_the_pages_open_once_a_fan_has_a_finished_sound_test(rig: CoolingRig) -> None:
    rig.connected()
    assert [s.enabled for s in rig.session.rail()][-2:] == [False, False]
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert page.next == Next("Go to the sound test", "Run the sound test first.")
    rig.session.show_next()
    assert rig.session.page == "test"


def test_a_finished_sound_test_leads_to_the_cooling_test(rig: CoolingRig) -> None:
    rig.with_sound()
    assert [s.enabled for s in rig.session.rail()][-2:] == [True, True]
    rig.session.show("results")
    assert rig.session.results_page().onward == "Continue to the cooling test"
    rig.session.show_next()
    assert rig.session.page == "cooling"
    rig.session.back()
    assert rig.session.page == "results"


def test_before_the_test(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert page.title == "Measure how well each fan cools"
    assert "Save your work and leave the PC alone." in page.text
    assert [(o.name, o.tag, o.chosen) for o in page.tests] == [
        ("Quick", "Recommended", True),
        ("Full", "", False),
    ]
    assert page.next.enabled and page.next.note == page.tests[0].facts[0]
    assert [(r.part, r.text) for r in page.limits] == [
        ("CPU", "80 °C"),
        ("GPU", "75 °C"),
        ("Board (board sensor)", "No limit"),
    ]
    assert page.fans_text == (
        "In the test: Exhaust and Intake. Not in the test: Pump. Only selected fans "
        "with a finished sound test are."
    )
    together, alone = page.steps[1:3]
    assert together.title == "All fans in the test run slower"
    assert "First at 80%, then at 60%" in together.text
    assert "Exhaust and Intake, at 30 to 40%" in alone.text
    rig.session.choose_cooling_test("full")
    page = rig.session.cooling_page()
    assert page.tests[1].chosen and page.next.note == page.tests[1].facts[0]
    assert "at 25% and 38 to 50%" in page.steps[2].text
    rig.session.record_everyday(True)
    page = rig.session.cooling_page()
    assert page.everyday and page.steps[0].title == "You use your PC as usual"


def test_a_fan_that_does_not_spin_so_slowly_runs_faster(rig: CoolingRig) -> None:
    said = "No fan runs slower than the sound test found it spinning."
    steps = [replace(s, rpm=500 if s.percent > 40 else 0) for s in EXHAUST.steps]
    rig.with_sound(replace(EXHAUST, steps=steps), INTAKE)
    rig.session.show("cooling")
    assert said in rig.session.cooling_page().steps[2].text


def test_a_plan_that_every_fan_can_follow_needs_no_words(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.session.show("cooling")
    assert "slower than the sound test" not in rig.session.cooling_page().steps[2].text


def test_the_test_gets_what_was_chosen(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.session.show("cooling")
    rig.session.set_limit("CPU", 71)
    rig.session.record_everyday(True)
    rig.begin_cooling()
    (setup,) = rig.setups
    assert setup.plan.fans == ("a", "b") and setup.plan.percents == (40.0,)
    assert setup.plan.everyday_s == 1800 and setup.air_cooled
    assert setup.limits == {CPU: 71.0, GPU: 75.0}
    assert [f.name for f in setup.sound.fans] == ["Exhaust", "Intake"]
    assert setup.earlier is None


class VrmLink(FakeLink):
    """The board has a sensor for its voltage regulators."""

    def __init__(self, *shows: float) -> None:
        super().__init__()
        self._shows = itertools.cycle(shows)

    @override
    def temperatures(self) -> list[Temperature]:
        vrm = Temperature(VRM, "VRM MOS", 90, guarded=False, maximum_c=105)
        return [*super().temperatures(), replace(vrm, own_name="VRM MOS")]

    @override
    def read(self) -> Readings:
        now = super().read()
        shown = {**now.temperatures, VRM: next(self._shows)}
        return replace(now, temperatures=shown)


def test_a_board_sensor_that_never_moves_does_not_keep_a_test_from_starting(
    rig: CoolingRig,
) -> None:
    rig.link = VrmLink(82)
    rig.with_sound()
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert not page.next.enabled and "the VRM is below 80 °C" in page.next.note
    assert "press Remove the limit beside VRM" in page.messages[0].text
    rig.read(31)
    page = rig.session.cooling_page()
    assert page.next.enabled and "VRM" not in page.messages[0].text
    # A limit that people set themselves counts as it is.
    rig.session.set_limit("VRM", 88)
    assert not rig.session.cooling_page().next.enabled
    rig.session.set_limit("VRM", 0)
    assert rig.session.cooling_page().next.enabled


def test_a_hot_board_sensor_that_moves_keeps_the_test_from_starting(
    rig: CoolingRig,
) -> None:
    rig.link = VrmLink(82, 82, 83)
    rig.with_sound()
    rig.read(40)
    rig.session.show("cooling")
    assert not rig.session.cooling_page().next.enabled


def test_a_deselected_fan_is_not_in_the_test(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.session.answer_water("ask")
    page = rig.session.cooling_page()
    assert not page.tests and page.next.label == "Go to the Fans page"
    rig.session.show("cooling")
    rig.session.show_next()
    assert rig.session.page == "fans" and not rig.setups


def test_on_battery_it_does_not_start(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.battery = True
    rig.later(2)
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert page.messages[0].fact == "The PC is running on battery."
    assert page.next == replace(
        page.next, note="Connect the charger first.", enabled=False
    )
    rig.session.show_next()
    assert not rig.session.testing


def test_a_hot_pc_does_not_start_it(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.session.show("cooling")
    rig.link.cpu_c = 72.0
    rig.read(1)
    page = rig.session.cooling_page()
    assert not page.next.enabled
    assert page.next.note == "You can start once the CPU is below 70 °C.", "own limit"
    assert page.messages[0].mark == "problem"


def test_while_it_runs(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    session = rig.session
    page = session.cooling_page()
    assert (page.state, page.title) == ("running", "Measuring Exhaust at 40%")
    assert (page.time_left, page.time_unit) == ("30", "minutes left")
    enabled = [s.page for s in session.rail() if s.enabled]
    assert enabled == ["cooling"] and session.rail()[-2].running
    assert session.status().text == "Under test"
    session.show("curves")
    session.choose_cooling_test("full")
    assert session.page == "cooling", "only the live sound can be looked at"
    rig.until(lambda: session.temperatures() is not None)
    chart = session.temperatures()
    assert chart is not None and [line.name for line in chart.lines] == ["CPU", "GPU"]
    rig.keep(HALF)
    rig.until(lambda: "6 °C" in session.cooling_page().fans[0].message.text)
    assert rig.kept == [(with_sound(HALF), None)]


def test_every_step_is_saved_in_one_file(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.keep(HALF)
    rig.keep(WHOLE)
    rig.end_cooling(CHECKED)
    path = rig.folder / "Cooling 28 December.json"
    half, whole, checked = map(with_sound, (HALF, WHOLE, CHECKED))
    assert rig.kept == [(half, None), (whole, path), (checked, path)]
    assert rig.session.cooling_page().measured == "Measured today"


def test_the_page_opens_at_the_end(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.session.show("live")
    rig.end_cooling(CHECKED)
    assert rig.session.page == "cooling"
    page = rig.session.cooling_page()
    assert (page.state, page.title) == (
        "after",
        "1 of your 2 fans makes a difference",
    )
    assert page.messages[0].mark == "good"
    assert "the CPU, at 82 °C" in page.messages[0].text
    assert page.next == Next("Create curves") and page.again == "Test again"
    assert rig.session.rail()[-2].state == "current"
    rig.session.show_next()
    assert rig.session.page == "curves"
    assert rig.session.rail()[-2].state == "done"


def test_a_stopped_test_goes_on_where_it_was(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.session.show("cooling")
    rig.session.set_limit("CPU", 78)
    rig.begin_cooling()
    rig.measured = HALF
    rig.session.stop_test()
    assert rig.session.cooling_page().stopping
    assert rig.session.status().text == "Restoring"
    rig.until(lambda: not rig.session.testing)
    page = rig.session.cooling_page()
    assert page.title == "You stopped the test"
    assert any(
        "fan settings are restored" in f"{m.fact} {m.text}" for m in page.messages
    )
    assert page.next.label == "Continue the test" and page.next.enabled
    assert page.fans[0].message.text == "CPU 6 °C warmer at 40%."
    rig.session.show_next()
    rig.until(lambda: rig.session.testing)
    assert rig.setups[-1].earlier == with_sound(HALF)
    assert rig.setups[-1].plan == HALF.plan
    assert rig.setups[-1].limits[CPU] == 78.0
    rig.end_cooling(CHECKED)
    assert {path for _, path in rig.kept[1:]} == {
        rig.folder / "Cooling 28 December.json"
    }


def test_a_test_that_measured_nothing_can_start_again(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.end_cooling(None, "The load did not start.")
    page = rig.session.cooling_page()
    assert page.state == "after" and page.text == "Nothing was measured."
    assert page.next.label == "Start again" and not page.fans
    rig.session.show_next()
    assert rig.session.cooling_page().state == "before"


def test_a_test_that_heat_ended_says_so_and_goes_on(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.end_cooling(HALF, "CPU Package got too hot. Improve the cooling.")
    page = rig.session.cooling_page()
    assert page.title.startswith("The test stopped")
    assert any("CPU Package" in f"{m.fact} {m.text}" for m in page.messages)
    assert page.next.label == "Continue the test"


def test_a_part_that_got_too_hot_can_get_a_higher_limit(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.end_cooling(replace(HALF, limits=LOWER), CLOSE)
    page = rig.session.cooling_page()
    assert page.next.label == "Change the limits"
    assert page.messages[0].text.endswith("Set a higher limit if the part allows it.")
    rig.session.show_next()
    page = rig.session.cooling_page()
    assert page.limits and page.next.label == "Continue the test"
    assert "The test goes on from there." in page.text
    rig.session.show_next()
    assert rig.setups[-1].earlier is not None
    assert rig.setups[-1].earlier.steps == HALF.steps
    rig.end_cooling(HALF, "You stopped the test.")
    assert rig.session.cooling_page().next.label == "Continue the test"


@pytest.mark.parametrize("result", [HALF, None])
def test_nobody_is_sent_to_a_limit_that_is_at_its_highest(
    rig: CoolingRig, result: CoolingResult | None
) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.end_cooling(result, CLOSE)
    page = rig.session.cooling_page()
    assert page.next.label == ("Start again" if result is None else "Continue the test")
    text = page.messages[0].text
    assert "cannot set its limit any higher" in text and "dust filters" in text
    assert "Set a higher limit" not in f"{page.messages}"


def test_another_part_with_a_lower_limit_does_not_help(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.end_cooling(replace(HALF, limits={CPU: 85.0, GPU: 60.0}), CLOSE)
    page = rig.session.cooling_page()
    assert page.next.label == "Continue the test"


def test_speeds_that_no_limit_can_help_are_checked_again(rig: CoolingRig) -> None:
    rig.with_cooling(replace(CHECKED, checked={}, notes=[UNCONFIRMED]))
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert page.next == Next("Check again", "About 21 minutes to 1 hour")
    message = page.messages[-1]
    assert message.fact == UNCONFIRMED
    assert (
        "With all fans at 100%, it reached 70 °C. Its limit is 85 °C." in message.text
    )
    assert "dust filters" in message.text and "Set a higher" not in message.text
    rig.session.show_next()
    rig.until(lambda: rig.session.testing)
    assert rig.setups[0].earlier is not None and not rig.setups[0].earlier.checks


def test_a_crash_of_the_test_gives_the_fans_back(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.keep(HALF)
    rig.crash = RuntimeError("no")
    rig.let_go.set()
    rig.until(lambda: not rig.session.testing)
    assert rig.link.ends == 1
    page = rig.session.cooling_page()
    assert page.fans and "an error: no." in f"{page.messages}", "what was saved is kept"
    assert rig.session.fans_left is None


def test_a_lost_fancontrol_is_shown_with_the_reason_for_the_end(
    rig: CoolingRig,
) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.link.never_ends = True
    rig.end_cooling(HALF, "The CPU got too hot.")
    session = rig.session
    assert session.fans_left is not None and "test config" in session.fans_left.fact
    page = session.cooling_page()
    assert "test config" in page.messages[0].fact
    texts = " ".join(f"{m.fact} {m.text}" for m in page.messages[1:])
    assert "too hot" in f"{page.title} {texts}" and "restored" not in texts
    assert session.status().lamp == "lost"


def test_closing_the_window_stops_the_test_first(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.session.ask_to_close()
    assert rig.session.closing and not rig.session.can_close
    rig.until(lambda: rig.session.can_close)
    assert rig.link.ends == 1


def test_normal_use(rig: CoolingRig) -> None:
    rig.first = EVERYDAY
    rig.with_sound()
    rig.session.show("cooling")
    rig.session.record_everyday(True)
    rig.begin_cooling()
    session = rig.session
    page = session.cooling_page()
    assert (page.title, page.can_skip) == ("Use your PC as usual", True)
    assert (page.time_left, page.starts_soon) == ("30", False)
    assert session.status().text != "Under test", "the fans are on the user's settings"
    rig.tell(replace(EVERYDAY, everyday_left_s=55))
    rig.until(lambda: session.cooling_page().starts_soon)
    session.skip_everyday()
    assert rig.skipped
    rig.tell(STEP)
    rig.until(lambda: not session.cooling_page().can_skip)
    assert session.status().text == "Under test"


def test_unplugging_a_laptop_during_the_test_is_shown(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.battery = True
    rig.later(2)
    page = rig.session.cooling_page()
    assert page.messages[0].fact == "The PC is running on battery."


def test_speeds_that_were_not_tried_can_be_checked_alone(rig: CoolingRig) -> None:
    rig.with_cooling(WHOLE)
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert page.next == Next("Check the new speeds", "About 21 minutes to 1 hour")
    assert page.measured == "Measured on 27 December"
    rig.session.show_next()
    rig.until(lambda: bool(rig.setups))
    assert rig.setups[0].earlier == WHOLE


def test_an_old_result_at_100_percent_can_be_checked_again(rig: CoolingRig) -> None:
    old = replace(CHECKED, checked=dict.fromkeys(CHECKED.checked, 100.0), notes=[])
    rig.with_cooling(old)
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert page.next.label == "Check the new speeds"
    assert any("Slower fans may be enough" in m.text for m in page.messages)
    rig.session.show_next()
    rig.until(lambda: bool(rig.setups))
    earlier = rig.setups[0].earlier
    assert earlier is not None and not earlier.checked
    assert earlier.steps == old.steps, "nothing is measured again"


def test_limits_that_cannot_be_kept_are_changed_first(rig: CoolingRig) -> None:
    failed = replace(CHECKED, checked={}, notes=[UNCONFIRMED], limits=LOWER)
    rig.with_cooling(failed)
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert page.next.label == "Change the limits"
    assert page.messages[-1].fact == UNCONFIRMED
    assert "Set a higher limit if the part allows it" in page.messages[-1].text
    assert page.notes == ()
    rig.session.show_next()
    page = rig.session.cooling_page()
    assert page.state == "before" and page.limits and not page.tests
    assert page.next == Next("Check the new speeds", "About 21 minutes to 1 hour")
    rig.session.back()
    assert rig.session.cooling_page().state == "after"
    rig.session.show_next()
    rig.session.set_limit("CPU", 80)
    rig.session.show_next()
    rig.until(lambda: rig.session.testing)
    (setup,) = rig.setups
    assert setup.limits[CPU] == 80 and setup.earlier is not None
    assert setup.earlier.steps == CHECKED.steps, "nothing is measured again"


def test_a_new_test_has_a_file_of_its_own(rig: CoolingRig) -> None:
    rig.with_cooling(CHECKED)
    rig.session.show("cooling")
    rig.session.begin_cooling_afresh()
    rig.begin_cooling()
    assert rig.setups[0].earlier is None
    rig.keep(HALF)
    assert rig.kept[0][1] is None, "the earlier result stays"


def test_a_result_that_cannot_be_saved_says_so(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.keep_error = PermissionError("no access")
    rig.end_cooling(CHECKED)
    facts = [m.fact for m in rig.session.cooling_page().messages]
    assert "This result could not be saved." in facts


def test_a_load_that_goes_on_is_told_after_a_whole_test(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.trouble = "The heat load did not stop. Restart the PC to end it."
    rig.end_cooling(CHECKED)
    page = rig.session.cooling_page()
    assert page.title == "1 of your 2 fans makes a difference"
    texts = [m.text for m in page.messages]
    assert "The heat load did not stop. Restart the PC to end it." in texts


def test_a_fan_that_stands_still_ends_a_test_and_is_told(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.link.stands_still = True
    rig.let_go.set()
    rig.measured = CHECKED
    rig.until(lambda: not rig.session.testing)
    page = rig.session.cooling_page()
    assert "Exhaust" in f"{page.messages[0].fact} {page.messages[0].text}"
    assert page.title == "1 of your 2 fans makes a difference"
    assert rig.session.fans_left is None
