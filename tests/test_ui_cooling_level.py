"""How warm the PC may get: the choice before a cooling test, and what it needs."""

import math
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path

import pytest
from cooling_rig import CHECKED, CPU, GPU, HALF, PROPOSED, CoolingRig

from acousticurve.fancontrol.model import Temperature
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.settings import Settings, load_settings, save_settings
from acousticurve.ui.pages import MaximumQuestion, Next
from acousticurve.ui.services import InUse, ProposedCurves

CARD = "GeForce GTX 1080"
RYZEN = Temperature(CPU, "CPU Package", 90, device="A CPU", maximum_c=95)
KNOWN = Temperature(GPU, "GPU Core", 88, device="A card", maximum_c=93)
UNKNOWN = Temperature(GPU, "GPU Core", 85, device=CARD, entered_for="this card")


class LevelRig(CoolingRig):
    at_most = math.inf
    """The number of a card that the GPU may be."""

    def shows(self, *temperatures: Temperature) -> None:
        """What people entered counts as with the real FanControl."""

        def shown() -> list[Temperature]:
            said: Mapping[str, float] = self.told.maximums
            return [
                replace(
                    t,
                    maximum_c=min(said[t.entered_for], self.at_most),
                    entered_c=said[t.entered_for],
                )
                if t.maximum_c is None and t.entered_for in said
                else t
                for t in temperatures
            ]

        vars(self.link)["temperatures"] = shown

    def limits(self) -> dict[str, int]:
        return {r.part: r.degrees for r in self.session.cooling_page().limits}

    def chosen(self) -> list[str]:
        return [o.key for o in self.session.cooling_page().levels if o.chosen]

    def question(self) -> MaximumQuestion:
        (question,) = self.session.cooling_page().maximums
        return question

    def settings(self) -> Settings:
        return load_settings(self.folder / "settings.json")


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[LevelRig]:
    rig = LevelRig(tmp_path)
    rig.shows(RYZEN, KNOWN)
    yield rig
    rig.let_go.set()
    rig.session.close()


def test_the_page_asks_how_warm_the_pc_may_get(rig: LevelRig) -> None:
    rig.with_sound()
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert [o.name for o in page.levels] == [
        "Low limits",
        "Medium limits",
        "High limits",
    ]
    assert rig.chosen() == ["medium"] and rig.limits() == {"CPU": 85, "GPU": 83}
    assert page.maximums == ()
    rig.session.choose_level("high")
    assert rig.chosen() == ["high"] and rig.limits() == {"CPU": 90, "GPU": 88}
    rig.session.choose_level("made up")
    assert rig.chosen() == ["high"]
    rig.session.show_next()
    rig.until(lambda: rig.session.testing)
    assert rig.setups[0].limits == {CPU: 90.0, GPU: 88.0}
    rig.session.choose_level("low")
    assert rig.settings().level == "high", "not while a test runs"


def test_the_choice_is_remembered_with_the_limits_that_were_changed(
    rig: LevelRig,
) -> None:
    rig.with_sound()
    rig.session.show("cooling")
    rig.session.choose_level("high")
    rig.session.set_limit("CPU", 87)
    saved = rig.settings()
    assert (saved.level, saved.part_limits) == ("high", {"CPU": 87})
    again = LevelRig(rig.folder)
    again.shows(RYZEN, KNOWN)
    # An earlier test had others, but people have chosen since.
    again.with_cooling(replace(HALF, limits={CPU: 70.0, GPU: 70.0}))
    again.session.show("cooling")
    again.session.begin_cooling_afresh()
    assert again.limits() == {"CPU": 87, "GPU": 88}
    facts = again.session.cooling_page().levels[2].facts
    assert facts == ("CPU 90 °C, GPU 88 °C", "Changed: CPU 87 °C")
    again.session.close()


def test_the_limits_of_an_older_result_stay_until_people_choose(rig: LevelRig) -> None:
    rig.with_cooling(replace(HALF, limits={CPU: 85.0, GPU: 76.0}))
    rig.session.show("cooling")
    assert rig.session.cooling_page().next.label == "Continue the test"
    rig.session.begin_cooling_afresh()
    assert rig.limits() == {"CPU": 85, "GPU": 76}
    rig.session.set_limit("CPU", 84)
    assert rig.settings().part_limits == {"CPU": 84, "GPU": 76}
    rig.session.choose_level("medium")
    assert rig.settings().part_limits == {}


def test_another_choice_later_keeps_what_was_measured(rig: LevelRig) -> None:
    rig.with_cooling(CHECKED)
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert page.next == Next("Create curves") and page.can_change_limits
    rig.session.change_cooling_limits()
    page = rig.session.cooling_page()
    assert page.state == "before" and page.levels and not page.tests
    assert "5 °C below the maximum" in page.text
    assert "You can create curves again after that." in page.text
    rig.session.choose_level("high")
    assert rig.session.cooling_page().next.label == "Check the new speeds"
    rig.session.show_next()
    rig.until(lambda: rig.session.testing)
    (setup,) = rig.setups
    assert setup.limits == {CPU: 90.0, GPU: 88.0}
    assert setup.earlier is not None and setup.earlier.steps == CHECKED.steps
    assert not setup.earlier.checked, "the new speeds are tried again"


def test_a_part_without_a_known_maximum_asks_for_it(rig: LevelRig) -> None:
    rig.shows(RYZEN, UNKNOWN)
    rig.with_sound()
    rig.session.show("cooling")
    rig.session.choose_level("high")
    assert rig.limits() == {"CPU": 90, "GPU": 80}
    asked = rig.question()
    assert (asked.part, asked.lowest, asked.highest) == ("GPU", 70, 95)
    assert asked.entered_c is None
    assert asked.message.fact == "The maximum temperature of your GPU is not known."
    assert CARD in asked.message.text and "at most 80 °C" in asked.message.text
    assert "hot spot" in asked.message.text
    assert asked.maker == "NVIDIA"
    assert asked.page.startswith("https://www.nvidia.com/")
    # Nobody has to answer.
    assert rig.session.cooling_page().next.enabled

    rig.session.enter_maximum("GPU", 94)
    rig.until(lambda: rig.limits()["GPU"] == 89)
    assert rig.question().entered_c == 94
    fact = rig.question().message.fact
    assert fact == "You entered 94 °C as the maximum of your GPU."
    assert rig.settings().maximums == {"this card": 94}
    rig.session.enter_maximum("GPU", 0)
    rig.until(lambda: rig.limits()["GPU"] == 80)
    assert rig.settings().maximums == {}


def test_an_entered_maximum_does_not_come_back_with_an_earlier_gpu(
    rig: LevelRig,
) -> None:
    before = {"this card": 94, "this card | Another GPU": 95, "other card": 90}
    path = rig.folder / "settings.json"
    save_settings(Settings(level="high", maximums=before), path)
    rig.shows(RYZEN, UNKNOWN)
    rig.with_sound()
    rig.session.show("cooling")
    assert rig.limits()["GPU"] == 89
    rig.session.enter_maximum("GPU", 93)
    rig.until(lambda: rig.limits()["GPU"] == 88)
    assert rig.settings().maximums == {"this card": 93, "other card": 90}
    save_settings(replace(rig.settings(), maximums=before), path)
    rig.session.enter_maximum("GPU", 0)
    rig.until(lambda: rig.limits()["GPU"] == 80)
    assert rig.settings().maximums == {"other card": 90}


def test_the_page_says_if_a_lower_number_counts_than_people_entered(
    rig: LevelRig,
) -> None:
    rig.at_most = 88
    rig.shows(RYZEN, UNKNOWN)
    rig.with_sound()
    rig.session.show("cooling")
    rig.session.choose_level("high")
    rig.session.enter_maximum("GPU", 94)
    rig.until(lambda: rig.limits()["GPU"] == 83)
    asked = rig.question()
    assert asked.entered_c == 94
    assert asked.message.fact == "You entered 94 °C as the maximum of your GPU."
    assert "So 88 °C counts." in asked.message.text
    rig.session.enter_maximum("GPU", 86)
    rig.until(lambda: rig.limits()["GPU"] == 81)
    assert rig.question().message.text == ""


@pytest.mark.parametrize(
    ("part", "degrees"), [("GPU", 96), ("GPU", 69), ("GPU", -1), ("CPU", 95), ("X", 80)]
)
def test_only_a_sensible_number_for_a_part_that_needs_one_counts(
    rig: LevelRig, part: str, degrees: int
) -> None:
    rig.shows(RYZEN, UNKNOWN)
    rig.with_sound()
    rig.session.show("cooling")
    before, connects = rig.limits(), rig.connects
    rig.session.enter_maximum(part, degrees)
    assert rig.connects == connects and rig.limits() == before
    assert rig.settings().maximums == {}


def test_what_people_entered_is_known_at_the_next_start(rig: LevelRig) -> None:
    path = rig.folder / "settings.json"
    save_settings(Settings(level="high", maximums={"this card": 90}), path)
    rig.shows(RYZEN, UNKNOWN)
    rig.with_sound()
    rig.session.show("cooling")
    assert rig.limits() == {"CPU": 90, "GPU": 85}


def test_curves_need_another_check_if_the_maximum_turns_out_lower(
    rig: LevelRig,
) -> None:
    rig.shows(RYZEN, replace(KNOWN, limit_c=80, maximum_c=85))
    rig.with_cooling(replace(CHECKED, limits={CPU: 85.0, GPU: 84.0}))
    rig.session.show("cooling")
    page = rig.session.cooling_page()
    assert page.next.label == "Check the new speeds"
    assert any("The limit of your GPU was too high" in m.fact for m in page.messages)
    rig.session.show("curves")
    curves = rig.session.curves_page()
    assert curves.state == "none" and curves.fans == ()
    assert "The limit of your GPU was too high" in curves.messages[0].fact
    rig.session.show_next()
    assert rig.session.page == "cooling"
    rig.session.show_next()
    rig.until(lambda: rig.session.testing)
    assert rig.setups[0].limits == {CPU: 85.0, GPU: 80.0}


def test_the_button_goes_to_the_cooling_test_if_the_curves_also_failed(
    rig: LevelRig,
) -> None:
    def fails() -> ProposedCurves:
        raise RuntimeError("the config cannot be read")

    rig.proposed = fails
    rig.shows(RYZEN, replace(KNOWN, limit_c=80, maximum_c=85))
    rig.with_cooling(replace(CHECKED, limits={CPU: 85.0, GPU: 84.0}))
    session = rig.session
    session.show("curves")
    rig.until(lambda: rig.asked.proposed > 0)
    rig.later(0.2)
    page = session.curves_page()
    assert page.next is not None and page.next.label == "Go to the cooling test"
    session.show_next()
    assert session.page == "cooling"


def test_curves_of_an_older_result_are_still_offered(rig: LevelRig) -> None:
    """85 °C for a CPU whose maximum of 90 °C nobody knew then."""
    rig.shows(replace(RYZEN, limit_c=84, maximum_c=90), KNOWN)
    rig.with_cooling(CHECKED)
    rig.session.show("cooling")
    assert rig.session.cooling_page().next.label == "Create curves"
    rig.session.show("curves")
    rig.until(lambda: rig.session.curves_page().state == "ready")


HOT = replace(CHECKED, limits={CPU: 90.0, GPU: 90.0}, maximums={CPU: 95.0, GPU: 95.0})


def test_curves_need_another_check_once_the_maximum_is_not_known(
    rig: LevelRig,
) -> None:
    path = rig.folder / "settings.json"
    save_settings(Settings(level="high", maximums={"this card": 95}), path)
    rig.shows(RYZEN, UNKNOWN)
    rig.with_cooling(HOT)
    session = rig.session
    session.show("curves")
    rig.until(lambda: session.curves_page().state == "ready")
    session.show("cooling")
    session.change_cooling_limits()
    session.enter_maximum("GPU", 0)
    rig.until(lambda: rig.limits()["GPU"] == 80)
    session.show("curves")
    page = session.curves_page()
    assert page.state == "none" and page.fans == ()
    (message,) = page.messages
    assert message.fact == (
        "AcoustiCurve does not know the maximum temperature of your GPU any more."
    )
    assert "needs a known maximum" in message.text
    session.show("cooling")
    assert session.cooling_page().next.label == "Check the new speeds"
    session.change_cooling_limits()
    session.enter_maximum("GPU", 95)
    rig.until(lambda: rig.limits()["GPU"] == 90)
    session.show("curves")
    rig.until(lambda: session.curves_page().state == "ready")


@pytest.mark.parametrize(
    ("limit", "known", "state"),
    [
        # Older versions did not save what they knew. A driver may have said 95 °C.
        (85.0, None, "ready"),
        (86.0, None, "none"),
        (80.0, {}, "ready"),
        (81.0, {}, "none"),
    ],
)
def test_only_an_older_result_may_have_had_a_maximum_that_is_not_known_now(
    rig: LevelRig, limit: float, known: Mapping[str, float] | None, state: str
) -> None:
    rig.shows(RYZEN, UNKNOWN)
    limits = {CPU: 85.0, GPU: limit}
    rig.with_cooling(replace(CHECKED, limits=limits, maximums=known))
    rig.session.show("curves")
    rig.until(lambda: rig.session.curves_page().state != "making")
    assert rig.session.curves_page().state == state


def test_curves_in_use_with_too_high_a_limit_are_named(rig: LevelRig) -> None:
    rig.shows(RYZEN, replace(KNOWN, limit_c=90, maximum_c=95))
    rig.with_cooling(HOT)
    session = rig.session
    session.show("curves")
    rig.until(lambda: session.curves_page().state == "ready")
    for state in ("saved", "in-use"):
        session.show_next()
        rig.until(lambda state=state: session.curves_page().state == state)
    rig.shows(RYZEN, replace(KNOWN, limit_c=80, maximum_c=85))
    session.connect()
    rig.until(lambda: session.curves_page().state == "none")
    page = session.curves_page()
    assert "The limit of your GPU was too high" in page.messages[0].fact
    assert page.messages[1].mark == "problem"
    name = "AcoustiCurve quiet (28 December)"
    assert page.messages[1].fact == (
        f'FanControl is using "{name}", which was made with this limit.'
    )
    assert "To go back, load" in page.messages[1].text
    assert "Mine" in page.messages[1].text
    assert session.own_config == "Mine" and session.why_not_go_back() == ""


def test_curves_in_use_since_an_earlier_run_are_named_too(rig: LevelRig) -> None:
    ours = replace(PROPOSED, ours="AcoustiCurve quiet (27 December)", own="Mine")
    rig.proposed = lambda: ours
    rig.used = InUse(rig.folder / f"{ours.ours}.json", "Mine", ours=True)
    rig.shows(RYZEN, replace(KNOWN, limit_c=80, maximum_c=85))
    rig.with_cooling(HOT)
    session = rig.session
    session.show("curves")
    rig.until(lambda: len(session.curves_page().messages) == 2)
    page = session.curves_page()
    assert page.state == "none" and page.fans == ()
    assert page.messages[1].fact == (
        'FanControl is using "AcoustiCurve quiet (27 December)" from AcoustiCurve.'
    )
    assert "If it was made from this test, its limit is too high" in (
        page.messages[1].text
    )
    assert "Mine" in page.messages[1].text
    # Nothing of these curves is offered, also not to an assistant.
    assert session.proposed_curves() is None
    assert session.why_not_save() != ""
    assert session.why_not_go_back() == ""


def test_the_lower_limits_of_a_request_count_for_that_test_only(rig: LevelRig) -> None:
    rig.with_sound()
    session = rig.session
    session.show("cooling")
    session.choose_level("high")
    session.start_cooling_of(("a", "b"), {"CPU": 60}, full=False)
    rig.until(lambda: session.testing)
    assert rig.setups[0].limits == {CPU: 60.0, GPU: 88.0}
    assert rig.settings().part_limits == {}
    rig.end_cooling(replace(HALF, limits=rig.setups[0].limits), "You stopped the test.")
    # The same test goes on with them.
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[1].limits == {CPU: 60.0, GPU: 88.0}
    rig.end_cooling(replace(CHECKED, limits=rig.setups[1].limits))
    session.change_cooling_limits()
    assert rig.limits()["CPU"] == 60
    session.set_limit("GPU", 85)
    assert rig.limits() == {"CPU": 60, "GPU": 85}
    assert rig.settings().part_limits == {"GPU": 85}
    # What the person chose counts for every other test, and for every other request.
    assert {row.part: row.degrees for row in session.limits} == {"CPU": 90, "GPU": 85}
    session.begin_cooling_afresh()
    assert rig.limits() == {"CPU": 90, "GPU": 85}
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[2].limits == {CPU: 90.0, GPU: 85.0}
    rig.end_cooling(replace(CHECKED, limits=rig.setups[2].limits))
    session.change_cooling_limits()
    assert rig.limits() == {"CPU": 90, "GPU": 85}


STOPPED = replace(HALF, limits={CPU: 60.0, GPU: 88.0})


def opened_again(rig: LevelRig, result: CoolingResult) -> None:
    """With the high limits, that people chose before."""
    save_settings(Settings(level="high"), rig.folder / "settings.json")
    rig.with_cooling(result)
    rig.session.show("cooling")


def test_a_saved_test_goes_on_with_its_own_lower_limits(rig: LevelRig) -> None:
    opened_again(rig, STOPPED)
    session = rig.session
    page = session.cooling_page()
    assert page.next.label == "Continue the test"
    (told,) = [m for m in page.messages if "goes on" in m.fact]
    assert told.fact == "The test goes on with these limits: CPU 60 °C, GPU 88 °C."
    assert "began with lower limits than your own" in told.text
    assert page.can_change_limits
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[0].limits == {CPU: 60.0, GPU: 88.0}
    assert rig.settings().part_limits == {}


def test_the_limits_of_a_request_do_not_become_those_of_the_person(
    rig: LevelRig,
) -> None:
    """Who has never chosen any."""
    rig.with_cooling(replace(STOPPED, maximums={CPU: 95.0, GPU: 93.0}))
    session = rig.session
    session.show("cooling")
    assert "CPU 60 °C, GPU 83 °C" in session.cooling_page().messages[-1].fact
    session.begin_cooling_afresh()
    assert rig.limits() == {"CPU": 85, "GPU": 83}


def test_people_can_raise_the_limits_of_a_saved_test(rig: LevelRig) -> None:
    opened_again(rig, replace(STOPPED, limits={CPU: 60.0, GPU: 70.0}))
    session = rig.session
    session.change_cooling_limits()
    assert rig.limits() == {"CPU": 60, "GPU": 70}
    session.set_limit("CPU", 90)
    assert rig.limits() == {"CPU": 90, "GPU": 70}
    session.choose_level("high")
    assert rig.limits() == {"CPU": 90, "GPU": 88}
    session.show("fans")
    session.show("cooling")
    assert not [m for m in session.cooling_page().messages if "goes on" in m.fact]
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[0].limits == {CPU: 90.0, GPU: 88.0}


def test_a_saved_test_does_not_raise_what_people_chose_since(rig: LevelRig) -> None:
    save_settings(Settings(level="low"), rig.folder / "settings.json")
    rig.with_cooling(STOPPED)
    session = rig.session
    session.show("cooling")
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[0].limits == {CPU: 60.0, GPU: 78.0}


def test_the_limits_of_a_saved_test_are_not_for_a_new_one(rig: LevelRig) -> None:
    opened_again(rig, STOPPED)
    session = rig.session
    assert {row.part: row.degrees for row in session.limits} == {"CPU": 90, "GPU": 88}
    session.begin_cooling_afresh()
    assert rig.limits() == {"CPU": 90, "GPU": 88}
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[0].limits == {CPU: 90.0, GPU: 88.0}
    # It ends with nothing, so the saved one is what can go on.
    rig.end_cooling(None, "The load did not start.")
    session.show("fans")
    session.show("cooling")
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[1].earlier is not None
    assert rig.setups[1].limits == {CPU: 60.0, GPU: 88.0}


def test_new_speeds_are_checked_with_the_limits_of_a_saved_test(rig: LevelRig) -> None:
    opened_again(rig, replace(CHECKED, checked={}, checks=(), limits=STOPPED.limits))
    session = rig.session
    page = session.cooling_page()
    assert page.next.label == "Check the new speeds"
    facts = [m.fact for m in page.messages]
    said = "The new speeds are checked with these limits: CPU 60 °C, GPU 88 °C."
    assert said in facts
    session.show("curves")
    rig.until(lambda: session.curves_page().state == "ready")
    assert said in [m.fact for m in session.curves_page().messages]
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[0].limits == {CPU: 60.0, GPU: 88.0}


def test_a_request_is_not_a_choice_of_the_person(rig: LevelRig) -> None:
    rig.with_sound()
    rig.session.show("cooling")
    rig.session.start_cooling_of(("a", "b"), {"CPU": 60}, full=False)
    rig.until(lambda: rig.session.testing)
    assert rig.settings().level == "" and rig.settings().part_limits == {}


def test_a_request_that_measured_nothing_leaves_no_limits_behind(rig: LevelRig) -> None:
    rig.with_cooling(HALF)
    session = rig.session
    session.show("cooling")
    session.choose_level("high")
    session.start_cooling_of(("a", "b"), {"CPU": 60}, full=False)
    rig.until(lambda: session.testing)
    rig.end_cooling(None, "The load did not start.")
    session.show("fans")
    session.show("cooling")
    session.show_next()
    rig.until(lambda: session.testing)
    assert rig.setups[1].earlier is not None
    assert rig.setups[1].limits == {CPU: 90.0, GPU: 88.0}
