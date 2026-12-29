"""The page of the new fan curves, up to switching to them."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from cooling_rig import (
    CHECKED,
    GPU,
    HALF,
    PROPOSED,
    WHOLE,
    CoolingRig,
    no_curves,
)

from acousticurve.curves.plan import CurveError
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.ui.pages import CurvesPage, Next, Page
from acousticurve.ui.services import ExpectedHeat, ProposedCurves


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
        "These speeds, or slower ones, were tried together under load, and every part "
        "stayed below its limit."
    )


def test_nor_does_it_claim_one_without(rig: CoolingRig) -> None:
    text = opened(rig, WHOLE).text
    assert text.startswith("They are calculated to keep every part below")
    assert "tried" not in text


def test_three_choices_with_what_each_costs(rig: CoolingRig) -> None:
    def proposed(cooler_c: float) -> ProposedCurves:
        expected = [ExpectedHeat("GPU", "GPU", 80, 76 - cooler_c, heated=True)]
        change = -7.2 + cooler_c * 0.7
        return replace(PROPOSED, change_db=change, expected=tuple(expected))

    rig.proposed = proposed
    page = opened(rig)
    assert [(o.name, o.chosen, o.facts) for o in page.options] == [
        ("Quietest", False, ("7 dB quieter than at full speed", _hot(76))),
        ("Balanced", True, ("4 dB quieter than at full speed", _hot(71))),
        ("Coolest", False, ("About as loud as at full speed", _hot(66))),
    ]
    assert "5 °C further below" in page.options[1].text
    rig.session.choose_curves("coolest")
    assert rig.session.curves_page().options[2].chosen


def _hot(celsius: int) -> str:
    return f"GPU about {celsius} °C under load"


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
        ("Drive", "Not known", "The test did not heat it. Limit 70 °C"),
    ]
    assert page.options[0].facts[1] == "GPU about 76 °C under load"


def test_without_any_expected_temperature_the_choice_says_so(rig: CoolingRig) -> None:
    unknown = (ExpectedHeat("Drive", "Drive", 70, None, heated=False),)
    rig.proposed = lambda cooler_c: replace(PROPOSED, expected=unknown)
    assert opened(rig).options[0].facts[1] == "No expected temperature"


def test_in_fahrenheit(rig: CoolingRig) -> None:
    rig.with_cooling(CHECKED)
    rig.session.choose_unit("fahrenheit")
    rig.session.show("curves")
    rig.until(lambda: bool(rig.session.curves_page().fans))
    page = rig.session.curves_page()
    chart = page.fans[0]
    assert (chart.unit, chart.limit, chart.ends) == ("°F", 185.0, (60.0, 200.0))
    assert "9 °F further below" in page.options[1].text


def test_speeds_that_were_not_tried_together_cannot_be_saved(rig: CoolingRig) -> None:
    page = opened(rig, WHOLE)
    assert page.messages[0].fact == "The new speeds have not been tried together yet."
    assert page.next == Next("Check them now", "About 21 minutes")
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
    rig.proposed = lambda cooler_c: replace(PROPOSED, checked=False)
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
    assert page.notes == ("Reset.", "A note.")
    assert session.rail()[-1].state == "current"
    connects = rig.connects
    session.show_next()
    rig.until(lambda: session.curves_page().state == "in-use")
    assert rig.asked.used == 1
    rig.until(lambda: rig.connects > connects)  # to know the fans' new curves
    page = session.curves_page()
    assert page.next is None and page.title == "Your new curves are in use"
    assert "To go back, load Mine" in page.messages[0].text


def test_another_choice_after_saving_can_be_saved_too(rig: CoolingRig) -> None:
    opened(rig)
    rig.session.show_next()
    rig.until(lambda: rig.session.curves_page().state == "saved")
    rig.session.choose_curves("quietest")
    page = rig.session.curves_page()
    assert page.state == "ready" and page.next == Next("Save as a new config")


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


def test_one_choice_that_is_not_possible_leaves_the_others(rig: CoolingRig) -> None:
    rig.proposed = lambda cooler_c: no_curves(cooler_c) if cooler_c > 5 else PROPOSED
    page = opened(rig)
    assert page.options[2].facts == ("Not possible",) and page.fans
    rig.session.choose_curves("coolest")
    page = rig.session.curves_page()
    assert page.next is not None and not page.next.enabled and not page.fans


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
    assert note() == ("About 21 minutes", True)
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


def test_curves_that_know_nothing_of_the_gpu_say_so(rig: CoolingRig) -> None:
    fact = "The new curves do not take a GPU into account."
    assert fact not in [m.fact for m in opened(rig).messages]


def test_curves_without_a_gpu_temperature_say_so(rig: CoolingRig) -> None:
    limits = {s: c for s, c in CHECKED.limits.items() if s != GPU}
    page = opened(rig, replace(CHECKED, limits=limits))
    (message,) = [m for m in page.messages if "GPU" in m.fact]
    assert message.fact == "The new curves do not take a GPU into account."
    assert "run a new cooling test" in message.text
