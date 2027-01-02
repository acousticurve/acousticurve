"""No new curves for what could be a pump, whatever an earlier answer was."""

from collections.abc import Iterator
from pathlib import Path
from typing import Literal

import pytest
from assistants import let_in, refused
from cooling_rig import CHECKED, CoolingRig, PumpLink

from acousticurve.ui.pages import Next
from acousticurve.ui.services import InUse

NEW = "AcoustiCurve quiet (28 December)"
OLD = "AcoustiCurve quiet (3 April)"


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[CoolingRig]:
    rig = CoolingRig(tmp_path)
    rig.link = PumpLink()
    rig.curves_for = ("a", "b")
    yield rig
    close(rig)


def close(rig: CoolingRig) -> None:
    rig.let_go.set()
    rig.session.close()


def make_curves(rig: CoolingRig) -> None:
    """After a no, as if there were no pump."""
    rig.with_cooling(CHECKED)
    rig.session.show("curves")
    rig.until(lambda: rig.session.curves_page().state == "ready")


def press(rig: CoolingRig, state: str) -> None:
    rig.session.show_next()
    rig.until(lambda: rig.session.curves_page().state == state)


@pytest.mark.parametrize("answer", ["yes", "ask"])
def test_a_corrected_no_takes_the_new_curves_away(
    rig: CoolingRig, answer: Literal["yes", "ask"]
) -> None:
    make_curves(rig)
    rig.session.answer_water(answer)
    page = rig.session.curves_page()
    assert (page.state, page.fans) == ("none", ())
    assert page.title == "No new curve for a possible pump"
    assert page.next == Next("Go to the Fans page")
    (why,) = page.messages
    assert why.mark == "problem" and "Pump Fan" in why.text
    assert ("question about water cooling" in why.text) is (answer == "ask")
    assert rig.session.proposed_curves() is None
    assert "Pump Fan" in rig.session.why_not_save()
    rig.session.save_curves()
    assert rig.asked.saved == 0
    rig.session.show_next()
    assert rig.session.page == "fans"


@pytest.mark.parametrize("answer", ["yes", "ask"])
def test_saved_curves_are_not_switched_to_any_more(
    rig: CoolingRig, answer: Literal["yes", "ask"]
) -> None:
    make_curves(rig)
    press(rig, "saved")
    rig.session.answer_water(answer)
    assert rig.session.curves_page().state == "none"
    assert "Pump Fan" in rig.session.why_not_switch()
    rig.session.use_new_curves()
    rig.session.show("curves")
    rig.session.show_next()
    assert rig.asked.used == 0


def test_an_assistant_hears_why(rig: CoolingRig) -> None:
    make_curves(rig)
    let_in(rig.session)
    rig.session.answer_water("yes")
    assert "Pump Fan" in refused(rig.session, "request-save-curves")


def test_a_selection_after_the_yes_counts(rig: CoolingRig) -> None:
    """People can know that a fan hangs there."""
    make_curves(rig)
    rig.session.tick("b", True)
    rig.session.answer_water("yes")
    assert rig.session.curves_page().state == "none", "the tick was from the no"
    rig.session.tick("b", True)
    assert rig.session.curves_page().state == "ready"
    press(rig, "saved")
    rig.session.tick("b", False)
    assert rig.session.curves_page().state == "none"
    rig.session.tick("b", True)
    press(rig, "in-use")


def test_a_selection_while_the_question_is_open_does_not_count(
    rig: CoolingRig,
) -> None:
    make_curves(rig)
    rig.session.answer_water("ask")
    rig.session.tick("b", True)
    assert rig.session.curves_page().state == "none"


def test_a_selection_after_the_yes_is_remembered(rig: CoolingRig) -> None:
    """Else these curves would be a problem again at every start."""
    make_curves(rig)
    rig.session.answer_water("yes")
    rig.session.tick("b", True)
    rig.session.pump()
    again = CoolingRig(rig.folder)
    again.link = PumpLink()
    again.latest_cooling = rig.latest_cooling
    again.latest = rig.latest
    try:
        again.session.start()
        again.session.show("curves")
        again.until(lambda: again.session.curves_page().state == "ready")
        assert again.session.fans_page().water == "yes"
    finally:
        close(again)


def test_curves_that_are_in_use_already_are_a_problem(rig: CoolingRig) -> None:
    make_curves(rig)
    press(rig, "saved")
    press(rig, "in-use")
    rig.read(1)
    assert rig.session.fans_page().warning is None
    rig.session.answer_water("yes")
    rig.until(lambda: rig.session.fans_page().warning is not None)
    shown = rig.session.fans_page().warning
    assert shown is not None and shown.mark == "problem"
    assert shown.fact == (
        f'FanControl is using "{NEW}", which has a new curve for Pump Fan.'
    )
    assert "Mine" in shown.text and "slow it down" in shown.text
    assert shown in rig.session.curves_page().messages
    assert rig.session.own_config == "Mine" and not rig.session.why_not_go_back()
    rig.session.answer_water("no")
    assert rig.session.fans_page().warning is None


def test_curves_in_use_since_an_earlier_run_are_a_problem_too(
    rig: CoolingRig,
) -> None:
    """Also when nobody has opened the page of the curves."""
    rig.used = InUse(rig.folder / f"{OLD}.json", "Mine", ours=True, fans=("a", "b"))
    rig.connected(answer=False)
    rig.session.answer_water("yes")
    rig.until(lambda: rig.session.fans_page().warning is not None)
    shown = rig.session.fans_page().warning
    assert shown is not None and OLD in shown.fact and "Mine" in shown.text
    assert rig.session.own_config == "Mine" and not rig.session.why_not_go_back()
    # People load their own config in FanControl.
    rig.used = InUse(rig.folder / "Mine.json", "Mine", ours=False)
    rig.ahead_s += 10
    rig.until(lambda: rig.session.fans_page().warning is None)


def test_curves_in_use_without_one_for_the_pump_are_fine(rig: CoolingRig) -> None:
    rig.used = InUse(rig.folder / f"{OLD}.json", "Mine", ours=True, fans=("a",))
    rig.connected(answer=False)
    rig.session.answer_water("yes")
    rig.read(2)
    assert rig.session.fans_page().warning is None
