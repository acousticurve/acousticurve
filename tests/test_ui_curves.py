"""The page of the new fan curves, up to switching to them."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from cooling_results import CPU
from cooling_rig import (
    CHECKED,
    HALF,
    PROPOSED,
    WHOLE,
    CoolingRig,
    no_curves,
)

from acousticurve.curves.plan import CurveError
from acousticurve.measure.cooling_model import CoolingResult, FewCores
from acousticurve.ui.pages import CurvesPage, Next, Page
from acousticurve.ui.services import ExpectedHeat


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[CoolingRig]:
    rig = CoolingRig(tmp_path)
    yield rig
    rig.let_go.set()
    rig.session.close()


def opened(rig: CoolingRig, result: CoolingResult = CHECKED) -> CurvesPage:
    rig.with_cooling(result)
    rig.session.show("curves")
    rig.until(lambda: rig.session.curves_page().state != "making")
    return rig.session.curves_page()


def test_without_a_cooling_test_there_are_no_curves(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.session.show("curves")
    page = rig.session.curves_page()
    assert (page.state, page.next) == ("none", Next("Go to the cooling test"))
    rig.session.show_next()
    assert rig.session.page == "cooling"


def test_nor_after_half_of_one(rig: CoolingRig) -> None:
    rig.with_cooling(HALF)
    rig.session.show("curves")
    page = rig.session.curves_page()
    assert page.state == "none" and "not finished" in page.text
    assert rig.asked.proposed == 0


def test_the_text_claims_a_check_only_after_one(rig: CoolingRig) -> None:
    page = opened(rig)
    assert page.text.startswith(
        "These speeds, or slower ones, were tried together under load, and no part "
        "got warmer than its limit."
    )


def test_nor_does_it_claim_one_without(rig: CoolingRig) -> None:
    text = opened(rig, WHOLE).text
    assert text.startswith("They are calculated so that no part gets warmer than")
    assert "tried" not in text


@pytest.mark.parametrize(
    ("change_db", "text"),
    [
        (-7.2, "Your fans are then about 7 dB quieter than at full speed."),
        (-0.3, "Your fans are then about as loud as at full speed."),
    ],
)
def test_it_says_how_loud_the_fans_are_then(
    rig: CoolingRig, change_db: float, text: str
) -> None:
    rig.proposed = lambda: replace(PROPOSED, change_db=change_db)
    assert opened(rig).loudness == text


def test_the_limits_can_be_changed_from_here(rig: CoolingRig) -> None:
    """They are the only thing that decides how cool the parts stay."""
    assert opened(rig).can_change_limits
    session = rig.session
    session.change_cooling_limits()
    assert session.page == "cooling"
    page = session.cooling_page()
    assert page.title == "Change your temperature limits"
    assert [level.key for level in page.levels if level.tag] == ["medium"]
    session.set_limit("CPU", 80)
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[0].earlier == replace(CHECKED, checks=(), checked={})
    assert rig.setups[0].limits[CPU] == 80


def test_a_part_at_its_limit_is_no_warning(rig: CoolingRig) -> None:
    """People let it get that warm."""
    heats = [ExpectedHeat("CPU", "CPU", 85, c, heated=True) for c in (85.0, 86.0)]
    rig.proposed = lambda: replace(PROPOSED, expected=tuple(heats))
    assert [row.warm for row in opened(rig).heat] == [False, True]


def test_speeds_that_an_earlier_version_confirmed_can_be_saved_or_looked_for_again(
    rig: CoolingRig,
) -> None:
    page = opened(rig, replace(CHECKED, up_to_limits=False))
    assert page.next == Next("Save as a new config")
    (said,) = [m for m in page.messages if "earlier version" in m.text]
    assert "Check the new speeds" in said.text
    rig.session.show("cooling")
    assert rig.session.cooling_page().next.label == "Check the new speeds"


def test_each_fan_has_a_chart_and_the_sentence_of_the_plan(rig: CoolingRig) -> None:
    page = opened(rig)
    exhaust, intake = page.fans
    assert exhaust.text == "Follows the CPU. Skips 45 to 55%."
    assert exhaust.skips == ((45.0, 55.0),) and exhaust.limit == 85.0
    assert exhaust.ends == (20.0, 90.0)
    assert exhaust.new[-1] == (90.0, 100.0), "it stays at its last speed"
    assert exhaust.now[0] == (20.0, 40.0) and exhaust.now[-1] == (90.0, 100.0)
    assert intake.text.startswith("Hardly cooled anything in the test")
    assert intake.now == () and "current curve is not shown" in intake.text
    assert "New curve: 30% at 62 °C" in exhaust.spoken


def test_a_part_that_the_test_tells_nothing_about_says_so(rig: CoolingRig) -> None:
    page = opened(rig)
    assert [(h.name, h.reading, h.limit_text) for h in page.heat] == [
        ("CPU", "About 79 °C", "Limit 85 °C"),
        ("GPU", "About 76 °C", "Limit 80 °C"),
        ("RAM", "Not known", "The test did not measure it. Limit 65 °C"),
        ("SSD", "Not known", "The test did not heat it. Limit 70 °C"),
    ]


def test_in_fahrenheit(rig: CoolingRig) -> None:
    rig.with_cooling(CHECKED)
    rig.session.choose_unit("fahrenheit")
    rig.session.show("curves")
    rig.until(lambda: bool(rig.session.curves_page().fans))
    page = rig.session.curves_page()
    chart = page.fans[0]
    assert (chart.unit, chart.limit, chart.ends) == ("°F", 185.0, (60.0, 200.0))


def test_what_no_curve_can_prevent_is_said_before_saving(rig: CoolingRig) -> None:
    few = FewCores(CHECKED.plan.loads[0], 4, (CPU,), too_hot=CPU, reached_c=87.0)
    page = opened(rig, replace(CHECKED, few_cores=few))
    about = page.messages[0]
    assert about.mark == "unknown"
    assert "4 busy cores, your CPU reaches at least 87 °C" in about.fact
    assert page.next == Next("Save as a new config"), "it can still be saved"


def test_a_limit_that_a_few_cores_never_tried_is_said_before_saving(
    rig: CoolingRig,
) -> None:
    few = FewCores(CHECKED.plan.loads[0], 4, (CPU,), too_hot=CPU, reached_c=80.6)
    page = opened(rig, replace(CHECKED, few_cores=few))
    about = page.messages[0]
    assert "4 busy cores, your CPU got to 81 °C" in about.fact
    assert "only confirmed for all cores" in about.text
    assert not any("busy cores" in note for note in page.notes)
    assert page.next == Next("Save as a new config"), "it can still be saved"


def test_speeds_that_were_not_tried_together_cannot_be_saved(rig: CoolingRig) -> None:
    page = opened(rig, WHOLE)
    assert page.messages[0].fact == "The new speeds have not been tried together yet."
    assert page.next == Next("Check them now", "About 21 minutes to 1 hour")
    rig.session.show_next()
    rig.until(lambda: rig.session.testing)
    assert rig.session.page == "cooling" and rig.setups[0].earlier == WHOLE
    assert rig.asked.saved == 0
    rig.end_cooling(CHECKED)
    rig.session.show("curves")
    rig.until(lambda: rig.session.curves_page().next == Next("Save as a new config"))


def test_a_plan_that_goes_below_the_checked_speeds_cannot_be_saved(
    rig: CoolingRig,
) -> None:
    rig.proposed = lambda: replace(PROPOSED, checked=False)
    page = opened(rig)
    assert page.next is not None and page.next.label == "Check them now"


def test_saving_and_switching(rig: CoolingRig) -> None:
    opened(rig)
    session = rig.session
    session.show_next()
    assert session.curves_page().state == "saving"
    session.show_next()
    rig.until(lambda: session.curves_page().state == "saved")
    page = session.curves_page()
    assert rig.asked.saved == 1, "a second press does nothing"
    assert page.messages[0].fact == 'Saved as "AcoustiCurve quiet (28 December)".'
    assert page.messages[0].text == "Your own config has not changed."
    assert "To go back, load Mine in FanControl." in page.messages[1].text
    assert (page.notes[0], page.notes[-1]) == ("Reset.", "A note.")
    assert session.rail()[-1].state == "current"
    connects = rig.connects
    session.show_next()
    rig.until(lambda: session.curves_page().state == "in-use")
    assert rig.asked.used == 1
    rig.until(lambda: rig.connects > connects)  # to know the fans' new curves
    page = session.curves_page()
    assert page.next is None and page.title == "Your new curves are in use"
    assert "To go back, load Mine" in page.messages[0].text


def test_a_failed_save_says_why_and_calculates_again(rig: CoolingRig) -> None:
    opened(rig)
    asked = rig.asked.proposed
    rig.curve_error = CurveError("Your FanControl config has changed.")
    rig.session.show_next()
    rig.until(lambda: rig.asked.proposed > asked)
    rig.until(lambda: rig.session.curves_page().state == "ready")
    message = rig.session.curves_page().messages[0]
    assert message.fact == "The new config could not be saved."
    assert message.text == "Your FanControl config has changed."
    rig.curve_error = None
    rig.session.show_next()
    rig.until(lambda: rig.session.curves_page().state == "saved")
    assert "could not" not in f"{rig.session.curves_page().messages}"


def test_a_failed_switch_can_be_tried_again(rig: CoolingRig) -> None:
    opened(rig)
    rig.session.show_next()
    rig.until(lambda: rig.session.curves_page().state == "saved")
    rig.curve_error = CurveError("Load it yourself.")
    rig.session.show_next()
    rig.until(lambda: rig.session.curves_page().state == "saved")
    page = rig.session.curves_page()
    assert page.messages[0].text == "Load it yourself."
    assert page.next is not None and page.next.enabled


def test_curves_that_cannot_be_created_say_why(rig: CoolingRig) -> None:
    rig.proposed = no_curves
    page = opened(rig)
    assert page.title == "The curves could not be created"
    assert page.messages[0].text == "No fan was measured well enough."
    assert page.next == Next("Go to the cooling test")
    assert page.can_change_limits, "a higher one may be all that is needed"


@pytest.mark.parametrize("by_way_of", ["settings", "live"])
def test_check_them_now_never_begins_a_new_test(
    rig: CoolingRig, by_way_of: Page
) -> None:
    """ "Test again" was pressed, and then other pages were opened."""
    rig.with_cooling(WHOLE)
    session = rig.session
    session.show("cooling")
    session.begin_cooling_afresh()
    session.show(by_way_of)
    session.show("curves")
    rig.until(lambda: session.curves_page().state != "making")
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[0].earlier == WHOLE


def test_check_them_now_says_what_keeps_it_from_starting(rig: CoolingRig) -> None:
    rig.battery = True
    opened(rig, WHOLE)
    session = rig.session
    rig.later(2)

    def note() -> tuple[str, bool]:
        following = session.curves_page().next
        assert following is not None and following.label == "Check them now"
        return following.note, following.enabled

    assert note() == ("Connect the charger first.", False)
    rig.battery = False
    rig.later(2)
    assert note() == ("About 21 minutes to 1 hour", True)
    rig.link.cpu_c = 78.0
    rig.read(1)
    assert note() == ("You can start once the CPU is below 70 °C.", False)
    session.show_next()
    assert not session.testing


def test_a_fan_that_could_be_a_pump_is_asked_about_first(rig: CoolingRig) -> None:
    opened(rig, WHOLE)
    rig.session.answer_water("yes")
    rig.session.tick("a", False)
    curves = rig.session.curves_page().next
    assert curves == rig.session.cooling_page().next
    assert curves is not None and curves.label == "Go to the Fans page"
    rig.session.show_next()
    assert rig.session.page == "fans"
