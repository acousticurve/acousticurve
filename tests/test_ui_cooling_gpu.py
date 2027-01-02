"""A separate GPU has to be watched and loaded, or there is no cooling test and no
curves."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from cooling_rig import CHECKED, GPU, HALF, PROPOSED, WHOLE, CoolingRig
from test_ui_session import EXHAUST, INTAKE, result_with

from acousticurve.fancontrol.model import FanControlError, Finding, Temperature
from acousticurve.measure.cooling import GpuTrouble
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingTestPlan,
    Load,
)
from acousticurve.settings import load_settings
from acousticurve.ui.pages import CoolingPage, Next
from acousticurve.ui.services import GpuFound, InUse, SavedCooling, SavedResult

OFF = Finding("card-temperature", "protect", "It is off.", ("GPU", "NvAPI", "ADLX"))


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[CoolingRig]:
    rig = CoolingRig(tmp_path)
    yield rig
    rig.let_go.set()
    rig.session.close()


def hide_gpu(rig: CoolingRig) -> None:
    shown = [t for t in rig.link.temperatures() if t.identifier != GPU]
    vars(rig.link)["temperatures"] = lambda: shown


def before(rig: CoolingRig) -> CoolingPage:
    rig.with_sound()
    rig.session.show("cooling")
    return rig.session.cooling_page()


def unseen(result: CoolingResult) -> CoolingResult:
    """The same from a test that left the GPU out, as earlier versions did."""
    loads: tuple[Load, ...] = ("cpu", "ram")
    steps = [
        replace(
            step,
            loads=loads,
            temperatures={s: c for s, c in step.temperatures.items() if s != GPU},
        )
        for step in result.steps
    ]
    return replace(
        result,
        plan=replace(result.plan, loads=(loads,)),
        limits={s: c for s, c in result.limits.items() if s != GPU},
        steps=steps,
        has_gpu=None,
    )


@pytest.mark.parametrize(
    ("gaps", "title", "first"),
    [
        ([OFF], "FanControl is not set to read your GPU", "Turn on a GPU source"),
        ([], "FanControl shows no GPU temperature", "Try another GPU source"),
    ],
)
def test_without_its_temperature_no_test_can_start(
    rig: CoolingRig, gaps: list[Finding], title: str, first: str
) -> None:
    hide_gpu(rig)
    rig.link.gaps = gaps
    page = before(rig)
    assert page.title == title and page.steps[0].title == first
    assert "The sound test still works." in page.text
    assert page.steps_title == "What to do"
    said = " ".join(step.text for step in page.steps)
    for source in ("GPU", "NvAPI for NVIDIA", "ADLX for AMD"):
        assert source in said
    assert "curves" in said and "Save" in " ".join(s.title for s in page.steps)
    assert page.next == Next("Check again")
    assert not page.tests and not page.limits, "nothing can be started here"
    rig.session.begin_cooling_afresh()
    assert rig.session.cooling_page().title == title
    rig.session.show_next()
    rig.later(1)
    assert not rig.session.testing and not rig.setups


def test_check_again_looks_anew(rig: CoolingRig) -> None:
    usual = rig.link.temperatures
    hide_gpu(rig)
    rig.link.gaps = [OFF]
    before(rig)
    session, connects, looks = rig.session, rig.connects, rig.looks_for_gpu
    session.show_next()
    assert session.cooling_page().next == Next("Check again", "Checking...", False)
    rig.until(lambda: session.cooling_page().next.enabled)
    assert rig.connects > connects and rig.looks_for_gpu > looks
    page = session.cooling_page()
    assert page.messages[0].fact == "FanControl is still not set to read your GPU."
    vars(rig.link)["temperatures"] = usual
    rig.link.gaps = []
    session.show_next()
    rig.until(lambda: session.cooling_page().next.label == "Start the cooling test")
    rig.until(lambda: session.cooling_page().next.enabled)


def test_the_steps_stay_while_fancontrol_restarts(rig: CoolingRig) -> None:
    hide_gpu(rig)
    rig.link.gaps = [OFF]
    title = before(rig).title
    rig.link.broken = True
    rig.connect_error = FanControlError("FanControl is not running.")
    session = rig.session
    rig.ahead_s += 2
    rig.until(lambda: session.status().lamp == "lost")
    page = session.cooling_page()
    assert page.title == title
    assert page.next == Next("Check again", "Start FanControl first.")
    session.show_next()
    rig.until(lambda: session.cooling_page().next.enabled)
    assert session.cooling_page().title == title
    rig.link.broken, rig.connect_error = False, None
    session.show_next()
    rig.until(lambda: session.cooling_page().next == Next("Check again"))


def test_without_a_load_no_test_can_start(rig: CoolingRig) -> None:
    rig.gpu = GpuFound(separate=True, runs_load=False)
    page = before(rig)
    assert page.title == "Your GPU cannot be put under load"
    assert page.steps[0].title == "Update the GPU driver"
    assert page.next == Next("Check again")
    assert "sound test still works" in page.text


def test_an_integrated_gpu_is_not_mentioned(rig: CoolingRig) -> None:
    hide_gpu(rig)
    rig.link.gaps = [OFF]
    rig.gpu = GpuFound(separate=False, runs_load=False)
    page = before(rig)
    assert page.next.enabled and page.next.label == "Start the cooling test"
    assert page.question is None
    assert "GPU" not in f"{page.messages}"
    rig.begin_cooling()
    assert rig.setups[0].has_gpu is False


def test_if_windows_cannot_tell_people_are_asked(rig: CoolingRig) -> None:
    hide_gpu(rig)
    rig.gpu = GpuFound(separate=None, runs_load=False)
    page = before(rig)
    session = rig.session
    assert page.question is not None and page.gpu == "ask"
    assert page.question.fact == "Does your PC have a separate GPU?"
    assert page.next == Next(
        "Start the cooling test", "Answer the question about your GPU first.", False
    )
    session.show_next()
    assert not session.testing
    session.answer_gpu("yes")
    assert session.cooling_page().title == "FanControl shows no GPU temperature"
    assert session.cooling_page().gpu == "yes", "the answer can be changed"
    session.answer_gpu("no")
    page = session.cooling_page()
    assert page.next.enabled and page.gpu == "no"
    assert load_settings(rig.folder / "settings.json").has_gpu is False
    rig.begin_cooling()
    assert rig.setups[0].has_gpu is False


def test_what_windows_says_counts_more_than_an_answer(rig: CoolingRig) -> None:
    rig.gpu = GpuFound(separate=True, runs_load=True)
    rig.session.answer_gpu("no")
    assert before(rig).question is None
    rig.begin_cooling()
    assert rig.setups[0].has_gpu is True


@pytest.mark.parametrize("result", [HALF, WHOLE])
def test_no_earlier_test_goes_on_without_it(
    rig: CoolingRig, result: CoolingResult
) -> None:
    hide_gpu(rig)
    rig.link.gaps = [OFF]
    rig.with_cooling(result)
    session = rig.session
    session.show("cooling")
    page = session.cooling_page()
    assert page.next == Next(
        "Show what to do", "FanControl is not set to read your GPU."
    )
    session.show_next()
    assert session.cooling_page().title == "FanControl is not set to read your GPU"
    session.back()
    assert session.cooling_page().fans, "the result is still there"
    if result is WHOLE:
        session.show("curves")
        rig.until(lambda: session.curves_page().state == "ready")
        assert session.curves_page().next == page.next
        session.show_next()
        assert session.page == "cooling"
        assert session.cooling_page().next == Next("Check again")
    assert not session.testing


def test_a_result_without_a_seen_gpu_gives_no_curves(rig: CoolingRig) -> None:
    rig.with_cooling(unseen(CHECKED))
    session = rig.session
    session.show("cooling")
    page = session.cooling_page()
    assert page.next == Next("Start a new test") and page.again == ""
    assert page.messages[0].fact == "This test gives no curves."
    session.show("curves")
    rig.later(1)
    curves = session.curves_page()
    assert (curves.state, curves.title) == ("none", "No curves from this test")
    assert "separate GPU" in curves.messages[0].text
    assert curves.next == Next("Go to the cooling test")
    assert rig.asked.proposed == 0
    session.show_next()
    assert session.page == "cooling"
    session.show_next()
    assert session.cooling_page().next.label == "Start the cooling test"


def test_a_gpu_that_came_after_the_test_needs_a_new_one(rig: CoolingRig) -> None:
    rig.with_cooling(replace(unseen(CHECKED), has_gpu=False))
    rig.session.show("curves")
    rig.until(lambda: rig.session.curves_page().state != "making")
    assert rig.session.curves_page().title == "No curves from this test"


def test_no_curves_are_offered_before_windows_has_told_of_a_gpu(
    rig: CoolingRig,
) -> None:
    """One may have been added since the test. Going back does not need to know."""
    rig.gpu_is_known.clear()
    rig.proposed = lambda: replace(PROPOSED, ours="AcoustiCurve quiet", own="Mine")
    rig.used = InUse(rig.folder / "AcoustiCurve quiet.json", "Mine", ours=True)
    path = rig.folder / "Cooling 27 December.json"
    rig.latest_cooling = SavedCooling(replace(unseen(CHECKED), has_gpu=False), path)
    saved = result_with(EXHAUST, INTAKE)
    rig.latest = SavedResult(saved, rig.folder / "Results 28 December.json")
    rig.connected()
    session = rig.session
    rig.until(lambda: session.cooling_result is not None and session.sound is not None)
    session.show("curves")
    rig.until(lambda: session.own_config == "Mine")
    page = session.curves_page()
    assert (page.state, page.title) == ("making", "Calculating your new curves")
    assert "still being calculated" in session.why_not_save()
    assert session.proposed_curves() is None and session.why_not_switch()
    session.show_next()
    session.save_curves()
    session.use_new_curves()
    rig.later(0.1)
    assert rig.asked.saved == rig.asked.used == 0
    assert session.why_not_go_back() == ""
    went_back: list[str] = []
    session.use_own_config(went_back.append)
    rig.until(lambda: went_back == [""])
    rig.gpu_is_known.set()
    rig.until(lambda: session.curves_page().state == "none")
    assert session.curves_page().title == "No curves from this test"


def test_if_windows_cannot_tell_the_curves_are_offered(rig: CoolingRig) -> None:
    rig.gpu = GpuFound(None, runs_load=False)
    rig.with_cooling(replace(unseen(CHECKED), has_gpu=False))
    rig.session.show("curves")
    rig.until(lambda: rig.session.curves_page().state == "ready")


def test_nor_can_curves_be_saved_while_its_source_is_off(rig: CoolingRig) -> None:
    hide_gpu(rig)
    rig.link.gaps = [OFF]
    rig.with_cooling(CHECKED)
    rig.session.show("curves")
    rig.until(lambda: rig.session.curves_page().state == "ready")
    page = rig.session.curves_page()
    assert page.next == Next(
        "Save as a new config", "FanControl is not set to read your GPU.", False
    )
    rig.session.show_next()
    assert rig.asked.saved == 0


def test_after_saving_the_source_has_to_stay_on(rig: CoolingRig) -> None:
    rig.with_cooling(CHECKED)
    session = rig.session
    session.show("curves")
    rig.until(lambda: session.curves_page().state == "ready")
    keep = "Keep the GPU source turned on in FanControl."
    assert keep not in f"{session.curves_page().messages}"
    session.show_next()
    rig.until(lambda: session.curves_page().state == "saved")
    assert keep in [m.fact for m in session.curves_page().messages]
    session.show_next()
    rig.until(lambda: session.curves_page().state == "in-use")
    (message,) = [m for m in session.curves_page().messages if m.fact == keep]
    assert message.text == (
        "Without it, your fans may not speed up when the GPU gets hot."
    )


def test_a_source_that_is_off_for_ram_or_drives_is_only_recommended(
    rig: CoolingRig,
) -> None:
    text = "RAM temperature is not monitored."
    slow = Finding("drives", "judge", "Read every 5 minutes.", ("Interval",))
    rig.link.gaps = [Finding("memory", "protect", text, ("Memory",)), slow]
    page = before(rig)
    assert page.next.enabled
    (message,) = [m for m in page.messages if "RAM" in m.fact]
    assert message.mark == "unknown"
    assert message.fact == "FanControl is not set to read your RAM."
    assert "turn on Memory in FanControl's settings" in message.text


def test_the_curves_name_the_parts_that_they_do_not_know(rig: CoolingRig) -> None:
    rig.with_cooling(CHECKED)
    rig.session.show("curves")
    rig.until(lambda: rig.session.curves_page().state == "ready")
    assert rig.session.curves_page().notes[0] == (
        "The curves cannot take the RAM and the drives into account, because "
        "FanControl showed no temperature for them in the test."
    )


@pytest.mark.parametrize(
    ("trouble", "title"),
    [
        ("no-value", "FanControl shows no GPU temperature"),
        ("no-load", "Your GPU cannot be put under load"),
    ],
)
@pytest.mark.parametrize("measured", [None, HALF])
def test_what_only_the_test_finds_out_is_put_right_the_same_way(
    rig: CoolingRig,
    trouble: GpuTrouble,
    title: str,
    measured: CoolingResult | None,
) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.gpu_trouble = trouble
    rig.end_cooling(measured, "The GPU shows no temperature.")
    session = rig.session
    assert session.cooling_page().next.label == "Show what to do"
    session.show_next()
    page = session.cooling_page()
    assert (page.title, page.next) == (title, Next("Check again"))
    session.show_next()
    rig.until(lambda: session.cooling_page().next.label != "Check again")
    label = "Start the cooling test" if measured is None else "Continue the test"
    assert session.cooling_page().next.label == label


def test_a_temperature_that_was_lost_only_continues(rig: CoolingRig) -> None:
    rig.with_sound()
    rig.begin_cooling()
    rig.gpu_trouble = "lost"
    rig.end_cooling(HALF, "The GPU temperature was lost.")
    assert rig.session.cooling_page().next.label == "Continue the test"


def test_a_full_test_can_go_on_before_it_came_to_the_gpu(rig: CoolingRig) -> None:
    loads: tuple[Load, ...] = ("cpu",)
    plan = CoolingTestPlan(HALF.plan.fans)
    steps = [replace(step, loads=loads) for step in HALF.steps]
    rig.with_cooling(replace(HALF, plan=plan, steps=steps))
    rig.session.show("cooling")
    assert rig.session.cooling_page().next.label == "Continue the test"


def test_an_integrated_gpu_does_not_stand_in_for_a_separate_one(
    rig: CoolingRig,
) -> None:
    shown = [t for t in rig.link.temperatures() if t.identifier != GPU]
    own = Temperature("/gpu-amd/0/temperature/0", "AMD Radeon(TM) Graphics", 80)
    vars(rig.link)["temperatures"] = lambda: [*shown, own]
    assert before(rig).title == "FanControl shows no GPU temperature"
