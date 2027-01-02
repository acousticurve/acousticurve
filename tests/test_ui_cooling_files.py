"""Which file a cooling test goes to, and what a stopped check leaves as it was."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from cooling_rig import CHECKED, CPU, GPU, HALF, PROPOSED, WHOLE, CoolingRig

from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.ui.cooling import Cooling
from acousticurve.ui.pages import CoolingPage, Next, Page
from acousticurve.ui.services import CoolingSetup

LIMITS = {CPU: 80.0, GPU: 80.0}
STOPPED = replace(
    WHOLE, notes=["The test did not finish. You stopped the test."], limits=LIMITS
)
"""What a check gives back if it was stopped before its first round was over."""
NOT_CALCULATED = "The new speeds were not checked. No fan was measured well enough."


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[CoolingRig]:
    rig = CoolingRig(tmp_path)
    yield rig
    rig.let_go.set()
    rig.session.close()


def check_again(rig: CoolingRig, earlier: CoolingResult = CHECKED) -> None:
    """With another limit."""
    rig.with_cooling(earlier)
    rig.session.show("cooling")
    rig.session.change_cooling_limits()
    rig.session.set_limit("CPU", 80)
    rig.until(lambda: rig.session.cooling_page().next.enabled)
    rig.begin_cooling()
    rig.until(lambda: bool(rig.setups))


def stop(rig: CoolingRig, measured: CoolingResult = STOPPED) -> CoolingPage:
    rig.measured = measured
    rig.session.stop_test()
    rig.until(lambda: not rig.session.testing)
    return rig.session.cooling_page()


def said(page: CoolingPage) -> str:
    return " ".join([page.text, *(f"{m.fact} {m.text}" for m in page.messages)])


def test_a_check_begins_a_file_of_its_own(rig: CoolingRig) -> None:
    check_again(rig)
    assert rig.setups[0].earlier is not None
    first = replace(CHECKED, checked={})
    rig.keep(first)
    rig.end_cooling(CHECKED)
    files = [path for _, path in rig.kept]
    assert files == [None, rig.folder / "Cooling 28 December.json"]


def test_a_test_that_goes_on_stays_in_its_file(rig: CoolingRig) -> None:
    rig.with_cooling(HALF)
    rig.begin_cooling()
    rig.keep(WHOLE)
    rig.end_cooling(CHECKED)
    assert {path for _, path in rig.kept} == {rig.folder / "Cooling 27 December.json"}


def test_so_does_one_that_was_stopped_in_its_check(rig: CoolingRig) -> None:
    """All that is missing is the check, and there is nothing confirmed to keep."""
    rig.with_cooling(replace(STOPPED, limits=CHECKED.limits))
    rig.begin_cooling()
    rig.until(lambda: bool(rig.setups))
    rig.end_cooling(CHECKED)
    assert [path for _, path in rig.kept] == [rig.folder / "Cooling 27 December.json"]


def test_speeds_that_were_confirmed_before_the_stop_are_not_overwritten(
    rig: CoolingRig,
) -> None:
    rig.with_cooling(replace(CHECKED, notes=STOPPED.notes))
    rig.session.show("cooling")
    rig.session.change_cooling_limits()
    rig.begin_cooling()
    rig.until(lambda: bool(rig.setups))
    rig.end_cooling(CHECKED)
    assert [path for _, path in rig.kept] == [None]


def test_a_check_that_was_stopped_at_once_leaves_the_confirmed_speeds(
    rig: CoolingRig,
) -> None:
    check_again(rig)
    page = stop(rig)
    session = rig.session
    assert rig.kept == [], "its file stays as it is"
    assert session.cooling_result is not None
    assert session.cooling_result.checked == CHECKED.checked
    assert session.cooling_result.limits == CHECKED.limits
    assert page.title == "You stopped the test"
    assert "Your curves are still there." in said(page)
    assert "not been tried" not in said(page) and "restored" in said(page)
    assert page.next == Next("Back to your curves")
    assert page.can_change_limits, "to check again"
    session.show_next()
    assert session.page == "curves"
    rig.until(lambda: session.curves_page().state == "ready")
    assert session.curves_page().next == Next("Save as a new config")


def test_the_next_check_still_begins_a_file_of_its_own(rig: CoolingRig) -> None:
    check_again(rig)
    stop(rig)
    rig.session.change_cooling_limits()
    page = rig.session.cooling_page()
    assert page.next.label == "Check the new speeds" and page.limits
    rig.begin_cooling()
    assert rig.setups[1].earlier == replace(CHECKED, checks=(), checked={})
    rig.end_cooling(CHECKED)
    assert [path for _, path in rig.kept] == [None]


def test_the_words_about_the_stop_are_gone_later(rig: CoolingRig) -> None:
    check_again(rig)
    stop(rig)
    rig.session.show("results")
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert page.next == Next("Create curves") and "still there" not in said(page)
    assert page.measured == "Measured on 27 December"


def test_a_check_that_broke_leaves_them_too(rig: CoolingRig) -> None:
    check_again(rig)
    rig.crash = RuntimeError("no")
    rig.let_go.set()
    rig.until(lambda: not rig.session.testing)
    page = rig.session.cooling_page()
    assert rig.kept == [] and page.next == Next("Back to your curves")
    assert "an error: no." in said(page)


def test_a_check_without_new_speeds_says_why(rig: CoolingRig) -> None:
    """It ends by itself, and no fan was touched."""
    check_again(rig)
    rig.end_cooling(replace(STOPPED, notes=[NOT_CALCULATED]))
    page = rig.session.cooling_page()
    assert rig.kept == [] and page.next == Next("Back to your curves")
    assert "The new speeds were not checked." in said(page)
    assert "No fan was measured well enough." in said(page)


@pytest.mark.parametrize("begun_on", ["curves", "cooling"])
@pytest.mark.parametrize("confirmed", [True, False])
def test_a_stopped_check_leads_back_to_the_curves(
    rig: CoolingRig, begun_on: Page, *, confirmed: bool
) -> None:
    """Also to those that were calculated and never tried, where people may think that
    they are gone."""
    if confirmed:
        # Slower speeds than the confirmed ones, so the curves need another check.
        rig.proposed = lambda: replace(PROPOSED, checked=False)
    rig.with_cooling(CHECKED if confirmed else WHOLE)
    session = rig.session
    session.show("curves")
    rig.until(lambda: session.curves_page().state == "ready")
    offered = session.curves_page().next
    assert offered is not None and offered.label == "Check them now"
    if begun_on == "cooling":
        session.show("cooling")
        session.change_cooling_limits()
        rig.until(lambda: session.cooling_page().next.enabled)
    session.show_next()
    rig.until(lambda: bool(rig.setups))
    page = stop(rig)
    assert rig.kept == [] and page.title == "You stopped the test"
    (about,) = [m for m in page.messages if m.fact == "Your curves are still there."]
    assert ("not been tried together" in about.text) == (not confirmed)
    assert ("You can save" in about.text) == (not confirmed)
    assert page.next == Next("Back to your curves") and page.can_change_limits
    session.show_next()
    assert session.page == "curves"
    rig.until(lambda: session.curves_page().state == "ready")
    assert session.curves_page().next == offered
    session.show("cooling")
    assert "still there" not in said(session.cooling_page())


def test_curves_that_cannot_be_calculated_are_not_promised(rig: CoolingRig) -> None:
    check_again(rig, WHOLE)
    rig.end_cooling(replace(STOPPED, notes=[NOT_CALCULATED]))
    page = rig.session.cooling_page()
    assert rig.kept == [] and "still there" not in said(page)
    assert "No fan was measured well enough." in said(page)
    assert page.next.label == "Check the new speeds"


def test_curves_stay_if_the_check_was_not_fair(rig: CoolingRig) -> None:
    check_again(rig, WHOLE)
    less = "The new speeds were not checked, because the CPU drew less power. Check."
    rig.end_cooling(replace(STOPPED, notes=[less]))
    page = rig.session.cooling_page()
    assert "still there" in said(page) and "less power" in said(page)
    assert page.next == Next("Back to your curves")


def test_speeds_that_were_tried_and_not_confirmed_say_so(rig: CoolingRig) -> None:
    hot = (
        "The new speeds are not confirmed: with them, CPU Package got above its limit."
    )
    check_again(rig, replace(WHOLE, notes=[hot]))
    page = stop(rig)
    (about,) = [m for m in page.messages if m.fact == "Your curves are still there."]
    assert "not confirmed" in about.text and "not been tried" not in about.text


@pytest.mark.parametrize("earlier", [CHECKED, WHOLE])
def test_a_limit_that_is_too_high_now_gives_no_curves(
    rig: CoolingRig, earlier: CoolingResult
) -> None:
    check_again(rig, replace(earlier, limits={**LIMITS, CPU: 120.0}))
    page = stop(rig)
    assert page.title == "You stopped the test"
    assert "needs a known maximum" in said(page) and "still there" not in said(page)
    assert page.next.label == "Check the new speeds"
    rig.session.show_next()
    rig.until(lambda: rig.session.testing)
    goes_on_from = rig.setups[1].earlier
    assert goes_on_from is not None and goes_on_from.steps == CHECKED.steps


def test_speeds_that_got_too_hot_are_a_result(rig: CoolingRig) -> None:
    """A round is over, so the test saves, although it has nothing to confirm."""
    check_again(rig)
    rig.keep(replace(STOPPED, notes=[]))
    page = stop(rig)
    assert [path for _, path in rig.kept][:1] == [None]
    result = rig.session.cooling_result
    assert result is not None and not result.checked
    assert "still there" not in said(page)
    assert page.next.label == "Check the new speeds"


def test_a_measured_check_that_cannot_be_saved_is_shown(rig: CoolingRig) -> None:
    check_again(rig)
    rig.keep_error = PermissionError("no access")
    rig.end_cooling(replace(CHECKED, limits=LIMITS))
    result = rig.session.cooling_result
    assert result is not None and result.limits == LIMITS
    assert "This result could not be saved." in said(rig.session.cooling_page())


@pytest.mark.parametrize("earlier", [None, HALF, CHECKED])
def test_a_result_keeps_the_file_of_the_sound_test_in_use(
    rig: CoolingRig, monkeypatch: pytest.MonkeyPatch, earlier: CoolingResult | None
) -> None:
    ask = Cooling.setup

    def setup(cooling: Cooling) -> CoolingSetup | None:
        asked = ask(cooling)
        return None if asked is None else replace(asked, sound_file="Results 3.json")

    monkeypatch.setattr(Cooling, "setup", setup)
    if earlier is None:
        rig.with_sound()
        rig.begin_cooling()
    else:
        check_again(rig, replace(earlier, sound_file="Results 1.json"))
    rig.keep(HALF)
    rig.end_cooling(CHECKED)
    assert {result.sound_file for result, _ in rig.kept} == {"Results 3.json"}
    result = rig.session.cooling_result
    assert result is not None and result.sound_file == "Results 3.json"
