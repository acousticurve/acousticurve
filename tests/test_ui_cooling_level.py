"""How warm the PC may get: the choice before a cooling test, and what it needs."""

from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path

import pytest
from cooling_rig import CHECKED, CPU, GPU, HALF, CoolingRig

from acousticurve.fancontrol.model import Temperature
from acousticurve.settings import Settings, load_settings, save_settings
from acousticurve.ui.pages import MaximumQuestion, Next

CARD = "GeForce GTX 1080"
RYZEN = Temperature(CPU, "CPU Package", 90, device="A CPU", maximum_c=95)
KNOWN = Temperature(GPU, "GPU Core", 88, device="A card", maximum_c=93)
UNKNOWN = Temperature(GPU, "GPU Core", 85, device=CARD)


class LevelRig(CoolingRig):
    def shows(self, *temperatures: Temperature) -> None:
        """What people entered counts as with the real FanControl."""

        def shown() -> list[Temperature]:
            said: Mapping[str, float] = self.told.maximums
            return [
                replace(t, maximum_c=said[t.device], maximum_entered=True)
                if t.maximum_c is None and t.device in said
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
    assert rig.settings().maximums == {CARD: 94}
    rig.session.enter_maximum("GPU", 0)
    rig.until(lambda: rig.limits()["GPU"] == 80)
    assert rig.settings().maximums == {}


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
    save_settings(Settings(level="high", maximums={CARD: 90}), path)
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
    assert curves.state == "none" and rig.asked.proposed == 0
    assert "The limit of your GPU was too high" in curves.messages[0].fact
    rig.session.show_next()
    assert rig.session.page == "cooling"
    rig.session.show_next()
    rig.until(lambda: rig.session.testing)
    assert rig.setups[0].limits == {CPU: 85.0, GPU: 80.0}


def test_curves_of_an_older_result_are_still_offered(rig: LevelRig) -> None:
    """85 °C for a CPU whose maximum of 89 °C nobody knew then."""
    rig.shows(replace(RYZEN, limit_c=84, maximum_c=89), KNOWN)
    rig.with_cooling(CHECKED)
    rig.session.show("cooling")
    assert rig.session.cooling_page().next.label == "Create curves"
    rig.session.show("curves")
    rig.until(lambda: rig.session.curves_page().state == "ready")
