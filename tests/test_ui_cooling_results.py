from dataclasses import replace

import pytest
from cooling_results import (
    CHECKED,
    CPU,
    EXHAUST,
    GPU,
    HALF,
    INTAKE,
    WHOLE,
    full,
    result_of,
    slower,
)

from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    LeftOutStep,
)
from acousticurve.ui.cooling_results import (
    answer,
    checked_message,
    ended_early,
    fan_rows,
    finding,
    finding_text,
    is_unconfirmed,
    notes,
    under_load,
)
from acousticurve.ui.pages import Message


def say(result: CoolingResult, fan: str = "a", *, fahrenheit: bool = False) -> str:
    return finding_text(finding(result, fan), fahrenheit=fahrenheit)


def test_each_fan_has_what_got_warmer_without_it() -> None:
    assert say(WHOLE) == "CPU 6 °C warmer at 40%."
    assert say(WHOLE, "b") == "No part more than 1 °C warmer at 40%."
    assert say(WHOLE, fahrenheit=True) == "CPU 11 °F warmer at 40%."
    assert say(WHOLE, "b", fahrenheit=True) == "No part more than 1.8 °F warmer at 40%."
    assert say(HALF, "b") == "", "it was not measured"


def test_only_temperatures_with_a_limit_say_what_got_warmer() -> None:
    """A processor has many more, such as that of its voltage regulator."""
    warm = slower("a", {CPU: 2, "/amdcpu/0/temperature/8": 9})
    whole = full()
    whole = replace(
        whole, temperatures={**whole.temperatures, "/amdcpu/0/temperature/8": 40.0}
    )
    warm = replace(
        warm, temperatures={**warm.temperatures, "/amdcpu/0/temperature/8": 49.0}
    )
    result = result_of(whole, warm)
    result = replace(
        result,
        names={
            **result.names,
            "/amdcpu/0/temperature/8": "AMD Ryzen 9 9900X VDDCR VDD",
        },
    )
    assert say(result) == "CPU 2 °C warmer at 40%."


def together(percent: float, warmer: float) -> CoolingStep:
    """All fans at this speed."""
    step = full(warmer)
    speeds = dict.fromkeys(step.percents, percent)
    return replace(step, percents=speeds, asked=percent)


def beside(fan: str, percent: float, others: float, cpu: float) -> CoolingStep:
    """One fan at its own speed, and the processor so much warmer than at 100%."""
    step = slower(fan, {CPU: cpu}, 40)
    speeds = dict.fromkeys(step.percents, others) | {fan: percent}
    return replace(step, percents=speeds)


def test_a_fan_is_compared_with_the_speed_of_all_fans_before_it() -> None:
    result = result_of(
        full(),
        together(60, 5),
        beside("a", 30, 60, 11),
        beside("b", 30, 60, 5.4),
        together(60, 5),
    )
    assert say(result) == "CPU 6 °C warmer at 30% than at 60%."
    assert say(result, "b") == "No part more than 1 °C warmer at 30% than at 60%."


def test_a_fan_that_cannot_run_slower_is_compared_with_its_full_speed() -> None:
    faster = beside("a", 100, 60, 1)
    faster = replace(faster, temperatures={CPU: 71, GPU: 70})
    result = result_of(full(), together(60, 5), faster)
    assert say(result) == "CPU 4 °C warmer at 60% than at 100%."
    (warmer,) = finding(result, "a").warmer
    assert (warmer.percent, warmer.than, warmer.others) == (60, 100, 60)


def test_a_speed_that_got_too_hot_says_what_the_others_ran_at() -> None:
    left = LeftOutStep(
        EXHAUST.loads, "a", 40, "too-warm", CPU, {"a": 30, "b": 60}, reached_c=83
    )
    result = replace(result_of(full(), together(60, 5)), left_out=[left])
    assert say(result) == (
        "CPU got close to its limit at 30%, with the other fans at 60%."
    )


def test_the_heat_at_full_speed_is_not_that_of_a_shared_speed() -> None:
    result = result_of(full(), together(60, 5), beside("a", 30, 60, 11))
    title, rows = under_load(result, fahrenheit=False)
    assert title.endswith("all fans at 100%") and rows[0].reading == "70 °C"


def test_the_largest_difference_under_any_load_counts() -> None:
    plan = CoolingTestPlan(("a", "b"), (("cpu",), ("gpu",)), (25.0, 50.0))
    result = result_of(
        full(loads=("cpu",)),
        slower("a", {CPU: 9}, 25, loads=("cpu",)),
        slower("a", {CPU: 3}, 50, loads=("cpu",)),
        full(10, loads=("gpu",)),
        slower("a", {CPU: 12, GPU: 14}, 50, loads=("gpu",)),
        plan=plan,
    )
    assert say(result) == "CPU 9 °C warmer at 25%. GPU 4 °C warmer at 50%."


def test_a_speed_that_got_too_hot_is_said() -> None:
    left = LeftOutStep(EXHAUST.loads, "a", 40.0, "too-warm", CPU)
    result = replace(result_of(full(), INTAKE, full()), left_out=[left])
    assert say(result) == "CPU got close to its limit at 40%."
    assert fan_rows(result, fahrenheit=False, spins={})[0].name == "Exhaust"


def test_a_speed_that_got_too_hot_is_the_real_one() -> None:
    """The test runs no fan slower than it is known to spin, whatever it planned."""
    left = LeftOutStep(EXHAUST.loads, "a", 40.0, "too-warm", CPU)
    result = replace(result_of(full(), INTAKE, full()), left_out=[left])
    row = fan_rows(result, fahrenheit=False, spins={"a": 45.0, "b": 20.0})[0]
    assert row.message.text == "CPU got close to its limit at 45%."


def test_only_what_was_measured_is_claimed() -> None:
    unsettled = replace(EXHAUST, settled=False)
    assert say(result_of(full(), unsettled)) == "CPU at least 6 °C warmer at 40%."
    disturbed = replace(EXHAUST, power_change="disturbed")
    text = "Not measured, because something else changed the load."
    assert say(result_of(full(), disturbed)) == text
    # The overheat protection did not let it run as slowly as asked.
    held = replace(EXHAUST, percents={"a": 62.0, "b": 100.0})
    assert say(result_of(full(), held)) == "CPU 6 °C warmer at 62%."


def test_a_step_is_compared_with_full_speed_in_its_own_part_of_the_test() -> None:
    later = [replace(s, part=1) for s in (full(5), slower("b", {CPU: 8}))]
    assert say(result_of(full(), EXHAUST, *later), "b") == "CPU 3 °C warmer at 40%."


@pytest.mark.parametrize(
    ("steps", "title"),
    [
        ((EXHAUST, INTAKE), "1 of your 2 fans makes a difference"),
        ((EXHAUST, slower("b", {GPU: 3})), "All 2 fans make a difference"),
        (
            (slower("a", {}), INTAKE),
            "None of your 2 fans makes a difference on its own",
        ),
    ],
)
def test_the_title_is_the_answer(steps: tuple[CoolingStep, ...], title: str) -> None:
    result = replace(WHOLE, steps=[full(), *steps, full()])
    assert answer(result, fahrenheit=False)[0] == title


def test_the_speeds_together_are_only_claimed_once_they_were_tried() -> None:
    missing = checked_message(WHOLE, fahrenheit=False)
    assert missing.fact == "The new speeds have not been tried together yet."
    assert "about 21 minutes" in missing.text
    good = checked_message(CHECKED, fahrenheit=False)
    assert (good.mark, good.text) == (
        "good",
        "Closest to its limit of 85 °C was the CPU, at 82 °C.",
    )
    limits = {**CHECKED.limits, "drive": 70.0}
    names = {**CHECKED.names, "drive": "SSD"}
    partly = replace(CHECKED, limits=limits, names=names)
    text = checked_message(partly, fahrenheit=False).text
    assert text.endswith("There was no reading of SSD.")
    note = "The new speeds are not confirmed: with them, CPU Package was too warm."
    failed = replace(CHECKED, checked={}, notes=[note])
    assert is_unconfirmed(failed) and not is_unconfirmed(CHECKED)
    assert checked_message(failed, fahrenheit=False, advice="Do this.") == Message(
        "problem", note, "Do this."
    )
    assert notes(failed) == ()


def test_the_temperatures_are_those_of_the_new_speeds_if_there_are_any() -> None:
    title, rows = under_load(CHECKED, fahrenheit=False)
    assert title == "How hot your PC got with the new speeds"
    assert [(r.name, r.reading, r.limit_text) for r in rows] == [
        ("CPU", "82 °C", "Your limit: 85 °C"),
        ("GPU", "70 °C", "Your limit: 80 °C"),
    ]
    title, rows = under_load(WHOLE, fahrenheit=False)
    assert title.endswith("all fans at 100%") and rows[0].reading == "70 °C"
    assert under_load(result_of(), fahrenheit=False) == ("", ())


def test_why_it_ended_is_apart_from_the_other_notes() -> None:
    result = replace(HALF, notes=[*HALF.notes, "The room may have changed."])
    assert ended_early(result) == "Something."
    assert notes(result) == ("The room may have changed.",)
    assert ended_early(WHOLE) == ""
    less = replace(WHOLE, load_shares={"cpu": 1.0, "gpu": 0.35, "ram": 0.0})
    assert "used 35% of the GPU load and no RAM load, because" in notes(less)[0]
    why = "CPU, GPU and RAM load: DIMM A2 came close, so the test used no RAM load."
    assert notes(replace(less, notes=[why])) == (why,), "not the same thing twice"


def test_a_missing_power_reading_is_one_line_in_the_notes() -> None:
    def about_power(*steps: CoolingStep) -> list[str]:
        return [n for n in notes(result_of(*steps)) if "power reading" in n]

    assert about_power() == [], "nothing was measured yet"
    assert about_power(full(), EXHAUST) == []
    blind = replace(full(), power_w={})
    (line,) = about_power(blind, replace(EXHAUST, power_w={}))
    assert line == (
        "There was no power reading for the CPU and the GPU, so it is harder to notice "
        "if another program changed the load."
    )
    (line,) = about_power(replace(blind, power_w={"cpu": 90.0}), blind)
    assert line.startswith("There was no power reading for the GPU, so")
