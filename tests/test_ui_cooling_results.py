from collections.abc import Mapping, Sequence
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

from acousticurve.measure.board_sensors import wrong_sensors
from acousticurve.measure.cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    FewCores,
    LeftOutStep,
)
from acousticurve.ui.cooling_results import (
    answer,
    checked_message,
    ended_early,
    fan_rows,
    few_cores_message,
    finding,
    finding_text,
    is_unconfirmed,
    may_be_quieter,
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
        "CPU got above its limit at 30%, with the other fans at 60%."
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
    assert say(result) == "CPU got above its limit at 40%."
    assert fan_rows(result, fahrenheit=False, spins={})[0].name == "Exhaust"


def test_a_speed_that_got_too_hot_is_the_real_one() -> None:
    """The test runs no fan slower than it is known to spin, whatever it planned."""
    left = LeftOutStep(EXHAUST.loads, "a", 40.0, "too-warm", CPU)
    result = replace(result_of(full(), INTAKE, full()), left_out=[left])
    row = fan_rows(result, fahrenheit=False, spins={"a": 45.0, "b": 20.0})[0]
    assert row.message.text == "CPU got above its limit at 45%."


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


def test_new_speeds_of_100_percent_are_no_plain_good_news() -> None:
    note = (
        "Under the load of this test, all fans have to run at 100%. With slower fans, "
        "the RAM got above its limit."
    )
    full = replace(CHECKED, checked=dict.fromkeys(CHECKED.checked, 100.0), notes=[note])
    said = checked_message(full, fahrenheit=False)
    assert said.mark == "unknown"
    assert said.fact == "Under the load of this test, all fans have to run at 100%."
    assert said.text.startswith("With slower fans, the RAM got above its limit. ")
    assert not may_be_quieter(full) and not may_be_quieter(CHECKED)
    assert "Closest to its limit" in said.text
    assert notes(full) == ()


def test_an_old_result_at_100_percent_does_not_say_that_it_has_to_be() -> None:
    """Versions before this went from the first round that was too warm to 100%."""
    old = replace(CHECKED, checked=dict.fromkeys(CHECKED.checked, 100.0), notes=[])
    assert may_be_quieter(old)
    said = checked_message(old, fahrenheit=False)
    assert said.mark == "unknown" and "have to" not in said.fact + said.text
    assert "Slower fans may be enough" in said.text
    assert "Check the new speeds" in said.text


def test_speeds_from_when_a_limit_was_not_used_up_say_so() -> None:
    """The CPU was at 82 °C with them, and its limit is 85."""
    old = replace(CHECKED, up_to_limits=False)
    assert may_be_quieter(old)
    said = checked_message(old, fahrenheit=False)
    assert said.mark == "unknown" and "earlier version" in said.text
    assert "Check the new speeds" in said.text
    (step,) = CHECKED.checks
    at_limit = replace(step, temperatures={**step.temperatures, CPU: 84.0})
    assert not may_be_quieter(replace(old, checks=[at_limit]))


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


def on_few_cores(reached_c: float, *, too_hot: bool = False) -> CoolingResult:
    """All cores got the CPU to 70 °C with all fans at 100%. Its limit is 85."""
    loads = full().loads
    hot = replace(full(), temperatures={**full().temperatures, CPU: reached_c})
    few = FewCores(loads, 4, (CPU,), (hot,))
    if too_hot:
        few = FewCores(loads, 4, (CPU,), too_hot=CPU, reached_c=reached_c)
    return replace(WHOLE, few_cores=few)


def test_a_few_busy_cores_that_get_hotter_are_one_line_in_the_notes() -> None:
    result = on_few_cores(76)
    assert few_cores_message(result, fahrenheit=False) is None
    (line,) = [n for n in notes(result) if "busy cores" in n]
    assert line == (
        "With only 4 busy cores, as in many games, your CPU gets 6 °C hotter than with "
        "all cores busy."
    ), "nothing was checked yet"
    assert "11 °F hotter" in notes(result, fahrenheit=True)[0]
    (close,) = [n for n in notes(on_few_cores(84)) if "busy cores" in n]
    assert "reaches 84 °C even with all fans at 100%" in close
    assert "close to its limit of 85 °C" in close and "nearly 100%" in close


@pytest.mark.parametrize(
    ("result", "reaches"),
    [
        (on_few_cores(85.2), "85 °C"),
        (on_few_cores(88), "88 °C"),
        (on_few_cores(87.4, too_hot=True), "at least 87 °C"),
    ],
)
def test_what_no_fan_can_prevent_is_said_plainly(
    result: CoolingResult, reaches: str
) -> None:
    about = few_cores_message(result, fahrenheit=False)
    assert about is not None
    assert about.fact == (
        f"With only 4 busy cores, your CPU reaches {reaches} even with all fans at "
        "100%."
    )
    assert about.text.startswith("Faster fans can't prevent that.")
    assert not any("busy cores" in note for note in notes(result))


@pytest.mark.parametrize(
    ("checked_c", "taken"), [(82.0, True), (85.4, True), (86.0, False), (None, False)]
)
def test_only_what_the_check_confirmed_is_said_to_be_taken_into_account(
    checked_c: float | None, taken: bool
) -> None:
    """It can also find no speeds that are enough, or be stopped before that."""
    result = on_few_cores(76)
    few = result.few_cores
    assert few is not None
    if checked_c is not None:
        hot = {**few.steps[0].temperatures, CPU: checked_c}
        few = replace(few, check=replace(few.steps[0], temperatures=hot))
    result = replace(result, few_cores=few, checked=CHECKED.checked)
    (line,) = [n for n in notes(result) if "busy cores" in n]
    assert ("take that into account" in line) == taken
    assert ("only confirmed for all cores" in line) != taken


def test_a_higher_limit_than_that_of_the_test_leaves_it_open() -> None:
    result = on_few_cores(78, too_hot=True)
    about = few_cores_message(result, fahrenheit=False)
    assert about is not None and about.mark == "unknown"
    assert about.fact == (
        "With only 4 busy cores, your CPU got to 78 °C with all fans at 100%."
    )
    assert about.text == (
        "The test stopped this load there, so your limit of 85 °C was not tried with "
        "it. Many games keep only a few cores busy. A new test shows how hot your CPU "
        "gets then."
    ), "nothing was checked yet"
    assert not any("busy cores" in note for note in notes(result))


def test_a_load_that_was_stopped_below_the_limit_is_not_shown_at_it() -> None:
    about = few_cores_message(on_few_cores(84.6, too_hot=True), fahrenheit=False)
    assert about is not None
    assert "got to 84 °C" in about.fact and "limit of 85 °C was not tried" in about.text


def test_a_check_with_a_higher_limit_is_only_confirmed_for_all_cores() -> None:
    result = replace(on_few_cores(78, too_hot=True), checked=CHECKED.checked)
    about = few_cores_message(result, fahrenheit=False)
    assert about is not None
    assert "your limit of 85 °C was not tried" in about.text
    assert "The new speeds are only confirmed for all cores." in about.text
    assert "run the fans that cool it faster, up to 100%" in about.text


def test_nothing_is_said_about_a_few_cores_without_a_finding() -> None:
    for few in (None, FewCores(full().loads)):
        result = replace(WHOLE, few_cores=few)
        assert few_cores_message(result, fahrenheit=False) is None
        assert not any("busy core" in note for note in notes(result))


VRM, CASE, SOCKET = (f"/lpc/x/temperature/{n}" for n in (4, 0, 2))
ON_BOARD = {VRM: "A Board VRM MOS", CASE: "A Board System #1", SOCKET: "A Board CPU"}


def with_board(
    fan_does: Mapping[str, float],
    *,
    warmed_c: float = 0.0,
    limits: Mapping[str, float] | None = None,
    notes: Sequence[str] = (),
) -> CoolingResult:
    """fan_does: what the exhaust changes. warmed_c: the case, until the last step."""

    def also(step: CoolingStep, warmer: Mapping[str, float]) -> CoolingStep:
        shown = {s: 40.0 + warmer.get(s, 0.0) for s in ON_BOARD}
        return replace(step, temperatures={**step.temperatures, **shown})

    last = full(warmed_c)
    calm = replace(EXHAUST, temperatures=full().temperatures)
    steps = [
        also(full(), {}),
        also(calm, fan_does),
        also(INTAKE, {VRM: 0.4, CASE: 1.0}),
        also(last, dict.fromkeys(ON_BOARD, warmed_c)),
    ]
    result = result_of(*steps, notes=notes)
    return replace(
        result,
        names={**result.names, **ON_BOARD},
        limits={**result.limits, **(limits or {})},
    )


def test_a_fan_that_only_cools_the_board_makes_a_difference() -> None:
    result = with_board({VRM: 5.3, CASE: 4.1, SOCKET: 9.0})
    assert say(result) == "Motherboard: VRM 5 °C and System #1 4 °C warmer at 40%."
    assert answer(result, fahrenheit=False)[0] == "1 of your 2 fans makes a difference"


def test_the_parts_of_the_board_come_after_the_others() -> None:
    result = with_board({VRM: 5.3})
    warm = replace(
        result.steps[1], temperatures={**result.steps[1].temperatures, CPU: 73.0}
    )
    result = replace(result, steps=[result.steps[0], warm, *result.steps[2:]])
    assert say(result) == "CPU 3 °C warmer at 40%. Motherboard: VRM 5 °C warmer at 40%."


def test_one_degree_on_the_board_tells_nothing() -> None:
    result = with_board({CASE: 1.5})
    assert say(result) == "No part more than 2 °C warmer at 40%."
    title, text = answer(result, fahrenheit=False)
    assert title.startswith("None of your") and "No part got 2 °C warmer" in text


def test_board_sensors_that_cannot_be_right_are_left_out() -> None:
    result = with_board({CASE: 4.0})
    still = {VRM: 40.0}
    steps = [replace(s, temperatures={**s.temperatures, **still}) for s in result.steps]
    assert "VRM" not in say(replace(result, steps=steps))
    assert VRM in wrong_sensors(replace(result, steps=steps))
    steps[1] = replace(steps[1], temperatures={**steps[1].temperatures, VRM: 118.0})
    assert "VRM" not in say(replace(result, steps=steps))


def test_a_pc_that_warmed_is_one_plain_sentence() -> None:
    old = [
        f"CPU, GPU and RAM load: {name} was warmer at the end than at the start with "
        "the same fan speeds. The room may have changed."
        for name in ("CPU", "A Board VRM MOS", "DIMM A2")
    ]
    result = with_board({VRM: 5.0}, warmed_c=3.1, notes=["Something else.", *old])
    assert notes(result) == (
        "Something else.",
        (
            "Your PC was about 3 °C warmer at the end of the test than at the start, "
            "with the same fan speeds. The results allow for that."
        ),
    )
    assert "about 5 °F" in notes(result, fahrenheit=True)[-1]
    assert notes(with_board({}, warmed_c=0.9, notes=old)) == ()


def test_the_board_is_shown_without_a_limit_too() -> None:
    result = with_board({VRM: 5.0, CASE: 3.0}, warmed_c=1, limits={VRM: 90.0})
    _, rows = under_load(result, fahrenheit=False)
    assert [(r.name, r.limit_text, r.group) for r in rows] == [
        ("CPU", "Your limit: 85 °C", ""),
        ("GPU", "Your limit: 80 °C", ""),
        ("VRM", "Your limit: 90 °C", "Motherboard"),
        ("System #1", "No limit", "Motherboard"),
    ]
