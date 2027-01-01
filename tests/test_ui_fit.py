"""Whether the PC still has the fans and parts that a saved result is from."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime

import numpy as np
import pytest
from cooling_results import CPU, EVERYTHING, FULL_C, GPU, NOTHING

from acousticurve.analysis import FanResult, StepResult
from acousticurve.fancontrol.model import Fan, Readings, Temperature
from acousticurve.measure.cooling_model import CoolingResult, CoolingTestPlan
from acousticurve.measure.cooling_step import MeasuredStep
from acousticurve.profile.store import Profile
from acousticurve.ui.fit import (
    FansSeen,
    Fit,
    SameFan,
    SteadyReadings,
    disproved,
    fit_of,
    said_the_same,
)

INTAKE: Mapping[float, float] = {100: 2000, 80: 1670, 60: 1330, 40: 915}
EXHAUST: Mapping[float, float] = {100: 1480, 80: 1260, 60: 1010, 40: 710}
SLOW_MODEL: Mapping[float, float] = {100: 1470, 80: 1180, 60: 890, 40: 590}
NAMES = {"in": "Intake", "out": "Exhaust"}
SOUND_PERCENTS = (100.0, 90.0, 80.0, 70.0, 60.0, 50.0, 40.0, 30.0, 25.0, 20.0)


def step(percent: float, rpm: Mapping[str, float]) -> MeasuredStep:
    """All fans at the same percentage. The pump is not in the test."""
    return MeasuredStep(
        EVERYTHING,
        dict.fromkeys(NAMES, percent),
        FULL_C,
        settled=True,
        asked=percent,
        rpm={**rpm, "pump": 2800.0},
        others={"pump": 100.0},
    )


def saved(
    intake: Mapping[float, float] = INTAKE,
    exhaust: Mapping[float, float] = EXHAUST,
    *,
    keeps_rpm: bool = True,
) -> CoolingResult:
    """keeps_rpm: not if an earlier version made the test."""
    steps = [step(p, {"in": intake[p], "out": exhaust[p]}) for p in intake]
    if not keeps_rpm:
        steps = [replace(one, rpm={}, others={}) for one in steps]
    return CoolingResult(
        CoolingTestPlan.quick(tuple(NAMES)),
        NAMES,
        {CPU: "CPU Package", GPU: "GPU Core", "/lpc/x/temperature/0": "Board"},
        {CPU: 85.0, GPU: 80.0},
        steps,
        NOTHING,
        (),
    )


FANS = [
    Fan("in", "Intake", has_speed_signal=True, maybe_pump=False),
    Fan("out", "Exhaust", has_speed_signal=True, maybe_pump=False),
    Fan("pump", "Pump", has_speed_signal=True, maybe_pump=True),
]
PARTS = [
    Temperature(CPU, "CPU Package", 85),
    Temperature(GPU, "GPU Core", 80),
    Temperature("/lpc/x/temperature/0", "Board", 80, guarded=False),
]


def now(**fans: tuple[float | None, float | None]) -> Readings:
    """percent and RPM of each fan."""
    shown = {"in": (40.0, 915.0), "out": (40.0, 710.0), "pump": (100.0, 2800.0)} | fans
    return Readings(
        {fan: rpm for fan, (_, rpm) in shown.items()},
        {fan: percent for fan, (percent, _) in shown.items()},
        {CPU: 45.0, GPU: 40.0},
    )


def fit(readings: Readings, sound: Profile | None = None) -> Fit:
    return fit_of(saved(), FANS, PARTS, readings, sound)


def heard(rpm: Mapping[float, float | None], fan: str = "in") -> Profile:
    steps = [
        StepResult(p, r, -60, 1, at_background=False, steady=True, tones=[], pulses=[])
        for p, r in rpm.items()
    ]
    result = FanResult(NAMES[fan], fan, steps, [], [], [], [], [])
    return Profile("Desk Mic", "desk", "shared", None, [result])


def test_the_same_fans_fit() -> None:
    found = fit(now())
    assert (found.answer, found.why, found.notes) == ("fits", (), ())
    assert [(one.key, one.answer) for one in found.fans] == [
        (("in", "Intake"), "fits"),
        (("out", "Exhaust"), "fits"),
    ]


@pytest.mark.parametrize("off", [0.95, 0.97, 1.03, 1.05])
def test_what_changes_from_day_to_day_still_fits(off: float) -> None:
    assert fit(now(**{"in": (40, 915 * off), "out": (80, 1260 * off)})).answer == "fits"


def test_a_model_with_another_speed_is_noticed() -> None:
    found = fit(now(**{"in": (40, 590)}))
    assert found.answer == "check"
    assert found.why == (
        "Intake runs at about 590 RPM at 40%. In the test it was about 920 RPM.",
    )


def test_two_fans_on_each_others_headers_are_both_named() -> None:
    found = fit(now(**{"in": (40, 710), "out": (40, 915)}))
    assert found.answer == "check"
    assert [text.split()[0] for text in found.why] == ["Intake", "Exhaust"]


def test_two_models_can_have_one_speed_at_one_percentage() -> None:
    """These two only differ by 1% at 100%, and by 17% at 40%."""
    result = saved(intake=EXHAUST)
    assert fit_of(result, FANS, PARTS, now(**{"in": (100, 1470)})).answer == "fits"
    assert fit_of(result, FANS, PARTS, now(**{"in": (40, 590)})).answer == "check"


def test_another_fan_of_the_same_model_fits() -> None:
    assert fit(now(**{"in": (40, 921)})).answer == "fits"


def rechecked(
    rpm: float, percent: float = 40, *, confirmed: bool = True
) -> CoolingResult:
    """The intake had this RPM in a later check, maybe as another fan."""
    round_ = replace(step(percent, {"in": rpm, "out": EXHAUST[percent]}), part=1)
    speeds = dict.fromkeys(NAMES, float(percent)) if confirmed else {}
    return replace(saved(), checks=[round_], checked=speeds)


def test_the_latest_round_counts() -> None:
    """Somebody cleaned the filter, and checked the speeds again."""
    again = now(**{"in": (40, 1090)})
    assert fit_of(rechecked(1100), FANS, PARTS, again).answer == "fits"
    assert fit_of(saved(), FANS, PARTS, again).answer == "check"


@pytest.mark.parametrize(("rpm", "answer"), [(1130, "fits"), (700, "check")])
def test_between_two_measured_percentages_the_line_counts(
    rpm: float, answer: str
) -> None:
    assert fit(now(**{"in": (50, rpm)})).answer == answer


@pytest.mark.parametrize("percent", [39.0, 25.0, 0.0])
def test_nothing_is_compared_beyond_what_was_measured(percent: float) -> None:
    found = fit(now(**{"in": (percent, 600)}))
    assert found.answer == "cannot-tell"
    assert found.why == (
        f"Intake runs at {percent:.0f}%, and the tests have no RPM for that.",
    )


def test_the_sound_test_knows_the_slow_speeds() -> None:
    sound = heard({40: 925, 30: 700, 20: 478})
    assert fit(now(**{"in": (25, 588)}), sound).answer == "fits"
    assert fit(now(**{"in": (25, 380)}), sound).answer == "check"
    assert fit(now(**{"in": (18, 380)}), sound).answer == "cannot-tell"


def test_the_cooling_test_counts_before_the_sound_test() -> None:
    """It is the later one, with all fans running."""
    sound = heard({50: 1210, 40: 990, 30: 760})
    assert fit(now(**{"in": (40, 870)}), sound).answer == "fits"


@pytest.mark.parametrize("percent", [25.0, 32.0, 20.0])
def test_nothing_is_compared_where_the_fan_stood_still(percent: float) -> None:
    """Whether it turns there depends on the speed that it had before."""
    sound = heard({40: 925, 35: 820, 30: 0, 25: 0, 20: 0})
    for rpm in (0.0, 640.0):
        assert fit(now(**{"in": (percent, rpm)}), sound).answer == "cannot-tell"


def test_a_step_in_which_the_fan_stood_still_is_no_speed_of_it() -> None:
    """The cooling test keeps 0% for it, whatever the fan was asked for."""
    stood = replace(step(25, {"in": 3, "out": 500}), percents={"in": 0.0, "out": 25.0})
    result = replace(saved(), checks=[stood])
    for shown in ((0.0, 500.0), (20.0, 480.0), (0.0, 0.0)):
        found = fit_of(result, FANS, PARTS, now(**{"in": shown}))
        assert found.answer == "cannot-tell"


def test_a_fan_that_no_longer_turns_is_noticed() -> None:
    found = fit(now(**{"in": (80, 0)}))
    assert found.answer == "check"
    assert found.why == (
        "Intake does not turn at 80%. In the test it ran at about 1670 RPM.",
    )


def test_a_slow_fan_that_has_not_started_says_nothing() -> None:
    """It turned at 40% in the test, as it came from a faster speed."""
    found = fit(now(**{"in": (40, 0)}))
    assert found.answer == "cannot-tell" and "stands still" in found.why[0]


@pytest.mark.parametrize("rpm", [None, 0.0])
def test_a_fan_without_rpm_cannot_be_told(rpm: float | None) -> None:
    silent = dict.fromkeys(INTAKE, 0.0)
    for result in (saved(), saved(intake=silent)):
        if rpm is not None and result.steps[0] != saved(intake=silent).steps[0]:
            continue
        found = fit_of(result, FANS, PARTS, now(**{"in": (80, rpm)}))
        assert found.answer == "cannot-tell"
        assert found.why == ("FanControl shows no RPM for Intake.",)


def test_a_fan_whose_rpm_the_app_reads_only_now_is_no_other_fan() -> None:
    """Earlier versions did not know the sensors that FanControl pairs by itself."""
    steps = [step(percent, {"out": rpm}) for percent, rpm in EXHAUST.items()]
    result = replace(saved(), steps=steps)
    found = fit_of(result, FANS, PARTS, now(**{"in": (40, 2500)}))
    assert found.answer == "cannot-tell"
    assert found.why == ("The tests have no RPM of Intake.",)
    assert [one.answer for one in found.fans] == ["cannot-tell", "fits"]
    sound = heard(dict.fromkeys(SOUND_PERCENTS))
    assert fit_of(result, FANS, PARTS, now(), sound).answer == "cannot-tell"


def test_a_result_without_any_rpm_cannot_be_told() -> None:
    """Of an earlier version, and of fans that had no RPM then."""
    found = fit_of(saved(keeps_rpm=False), FANS, PARTS, now())
    assert found.answer == "cannot-tell" and len(found.why) == 2
    assert found.why[0].startswith("The tests have no RPM of Intake.")


def test_a_fan_that_changes_its_speed_never_counts_as_another_one() -> None:
    """Nor does it need a sentence, as that is over soon."""
    for readings in (now(**{"in": (None, 1900)}), SteadyReadings().latest()):
        found = fit(readings)
        assert (found.answer, found.why) == ("cannot-tell", ())
    found = fit(now(**{"in": (None, 1900), "out": (None, None)}))
    assert found.why == ("FanControl shows no RPM for Exhaust.",)


@pytest.mark.parametrize(("rpm", "answer"), [(430, "fits"), (480, "check")])
def test_a_slow_fan_may_be_off_by_more_percent(rpm: float, answer: str) -> None:
    """A real one had these 430 RPM after 380 at the same percentage."""
    sound = heard({25: 380, 20: 341})
    assert fit(now(**{"in": (25, rpm)}), sound).answer == answer


# Fans and parts that are there or not


def test_a_fan_that_is_gone_needs_a_new_test() -> None:
    found = fit_of(saved(), FANS[1:], PARTS, now())
    assert found == Fit("test", ("FanControl no longer shows Intake.",))


def test_a_new_fan_needs_a_new_test() -> None:
    more = [*FANS, Fan("x", "Side fan", has_speed_signal=True, maybe_pump=False)]
    found = fit_of(saved(), more, PARTS, now(x=(40, 700)))
    assert found == Fit("test", ("Side fan was not there in the test.",))


def test_a_pump_that_was_left_out_of_the_test_is_not_new() -> None:
    assert fit(now(pump=(70, 1900))).answer == "fits"


def test_an_old_result_does_not_call_other_fans_new() -> None:
    """It does not say which fans were there and not in the test."""
    found = fit_of(saved(keeps_rpm=False), FANS, PARTS, now())
    assert not any("Pump" in text for text in found.why)


def test_another_name_on_the_same_header_needs_a_new_test() -> None:
    """FanControl can number its sensors anew after an update."""
    other = [replace(FANS[0], name="Radiator"), *FANS[1:]]
    found = fit_of(saved(), other, PARTS, now())
    assert found.answer == "test"
    assert found.why == (
        'FanControl now shows "Radiator" in place of "Intake". If you only '
        + "renamed it, give it its old name in FanControl.",
    )


def test_a_part_that_is_gone_or_another_one_needs_a_new_test() -> None:
    gone = fit_of(saved(), FANS, PARTS[:1], now())
    assert gone == Fit("test", ("FanControl no longer shows GPU Core.",))
    other = [PARTS[0], replace(PARTS[1], name="Other GPU Core"), PARTS[2]]
    found = fit_of(saved(), FANS, other, now())
    assert found.answer == "test" and '"Other GPU Core"' in found.why[0]


def test_only_a_new_part_that_would_get_a_limit_is_worth_a_note() -> None:
    """Such as a portable SSD. The curves are as good as before for the others."""
    drive = Temperature("/nvme/3/temperature/0", "New Drive", 70)
    found = fit_of(saved(), FANS, [*PARTS, drive], now())
    assert found.answer == "fits"
    assert found.notes == ("No curve watches New Drive yet.",)
    board = Temperature("/lpc/x/temperature/7", "Temperature #7", 80, guarded=False)
    mixed = Temperature("Mix/My mix", "My mix", 80)
    assert fit_of(saved(), FANS, [*PARTS, board, mixed], now()).notes == ()


def test_a_part_without_a_limit_may_go() -> None:
    assert fit_of(saved(), FANS, PARTS[:2], now()).answer == "fits"


def test_the_worst_answer_counts() -> None:
    both = now(**{"in": (40, 590), "out": (25, 400)})
    assert fit(both).answer == "check" and len(fit(both).why) == 1
    assert fit_of(saved(), FANS[1:], PARTS, both).answer == "test"


def test_a_result_that_names_no_fans_needs_a_new_test() -> None:
    """There is nobody to ask about."""
    plan = replace(saved().plan, fans=())
    nothing = replace(saved(), fans={}, plan=plan)
    assert fit_of(nothing, FANS, PARTS, now()).answer == "test"


# Fans that were changed between two parts of the tests

SWAPPED = {percent: rpm * 1.3 for percent, rpm in INTAKE.items()}


@pytest.mark.parametrize("percent", [100.0, 80.0, 60.0, 50.0, 40.0, 25.0])
@pytest.mark.parametrize("checked_at", [100.0, 60.0, 40.0])
def test_a_confirmed_check_with_other_fans_ends_the_warning(
    percent: float, checked_at: float
) -> None:
    """Else it came back at each speed that only the tests from before had."""
    result = rechecked(SWAPPED[checked_at], checked_at)
    sound = heard({**INTAKE, 30: 700, 20: 478})
    rpm = float(np.interp(percent, sorted(SWAPPED), sorted(SWAPPED.values())))
    readings = now(**{"in": (percent, rpm if percent >= 40 else 750)})
    found = fit_of(result, FANS, PARTS, readings, sound, sound_is_newer=False)
    assert found.answer == ("fits" if percent == checked_at else "cannot-tell")
    assert found.notes == (
        "The sound test seems to be from other fans: Intake ran at another RPM "
        + "there. Other speeds can hum now. Run the sound test again.",
    )


def test_a_check_that_confirmed_nothing_does_not_end_it() -> None:
    result = rechecked(SWAPPED[60], 60, confirmed=False)
    for percent in (60, 40):
        other = now(**{"in": (percent, SWAPPED[percent])})
        assert fit_of(result, FANS, PARTS, other).answer == "check"


def test_after_a_check_the_old_fan_is_the_other_one() -> None:
    result = rechecked(SWAPPED[60], 60)
    back = fit_of(result, FANS, PARTS, now(**{"in": (60, INTAKE[60])}))
    assert back.answer == "check"


def test_a_check_with_the_same_fans_keeps_what_was_known_before() -> None:
    """People only changed a limit."""
    result = rechecked(INTAKE[60] * 1.02, 60)
    sound = heard({40: 925, 30: 700, 20: 478})
    for percent, rpm in ((80, 1670), (40, 915), (25, 588)):
        readings = now(**{"in": (percent, rpm)})
        assert fit_of(result, FANS, PARTS, readings, sound).answer == "fits"


def test_fans_that_only_differ_at_other_speeds_than_the_checked_one() -> None:
    """Before the last check, or after it? Only people know that."""
    result = rechecked(INTAKE[80] * 1.03, 80)
    found = fit_of(result, FANS, PARTS, now(**{"in": (40, 590)}))
    assert found.answer == "cannot-tell"
    assert found.why == (
        "Intake runs at about 590 RPM at 40%. Before the last check it was about 920.",
    )


def test_a_test_that_went_on_with_other_fans_counts_from_there() -> None:
    steps = [
        *saved().steps[:2],
        *(replace(one, part=1) for one in saved(intake=SWAPPED).steps[2:]),
    ]
    last = replace(step(60, {"in": SWAPPED[60], "out": EXHAUST[60]}), part=1)
    result = replace(
        saved(), steps=steps, checks=[last], checked=dict.fromkeys(NAMES, 60.0)
    )
    for percent in (40, 60):
        new = now(**{"in": (percent, SWAPPED[percent])})
        assert fit_of(result, FANS, PARTS, new).answer == "fits"
        old = now(**{"in": (percent, INTAKE[percent])})
        assert fit_of(result, FANS, PARTS, old).answer == "check"


@pytest.mark.parametrize("newer", [True, None])
def test_a_newer_sound_test_of_other_fans_is_noticed_at_once(
    newer: bool | None,
) -> None:
    """Also if nobody can tell which one is newer. No fan has to run for that."""
    sound = heard({p: INTAKE[40] * 1.6 * p / 40 for p in SOUND_PERCENTS})
    result = rechecked(INTAKE[60], 60)
    note = {
        True: "The cooling test seems to be from before the fans were changed: Intake "
        + "ran at another RPM in the newer sound test.",
        None: "The sound test and the cooling test differ: Intake did not have the "
        + "same RPM in both.",
    }[newer]
    for readings in (now(), now(**{"in": (None, None)})):
        found = fit_of(result, FANS, PARTS, readings, sound, sound_is_newer=newer)
        assert found.answer == "check" and found.notes == (note,)
        assert found.why == (
            "Intake ran at about 2200 RPM at 60% in the sound test, and at about "
            + "1330 RPM in the cooling test.",
        )


def test_an_older_sound_test_of_other_fans_waits_for_confirmed_speeds() -> None:
    sound = heard({p: INTAKE[40] * 1.6 * p / 40 for p in SOUND_PERCENTS})
    found = fit_of(saved(), FANS, PARTS, now(), sound, sound_is_newer=False)
    assert found.answer == "check"
    result = rechecked(INTAKE[40])
    found = fit_of(result, FANS, PARTS, now(), sound, sound_is_newer=False)
    assert found.answer == "fits" and len(found.notes) == 1


def test_one_strange_step_of_a_sound_test_is_no_other_fan() -> None:
    """A real one was off by 11%."""
    sound = heard({100: 2000, 80: 1670, 60: 1180, 40: 915})
    only = replace(saved(), steps=saved().steps[2:3])
    for result, percent, rpm in ((saved(), 40, 915), (only, 60, 1330)):
        readings = now(**{"in": (percent, rpm), "out": (60, 1010)})
        found = fit_of(result, FANS, PARTS, readings, sound, sound_is_newer=True)
        assert (found.answer, found.notes) == ("fits", ())


# What is found out over time

MOVING = now(**{"in": (None, 1900), "out": (None, 900)})


def seen(*several: Readings, sound: Profile | None = None) -> FansSeen:
    """One reading each second."""
    fans = FansSeen()
    for second, readings in enumerate(several):
        fans.add(fit(readings, sound), float(second), 0.0)
    return fans


YESTERDAY = datetime(2026, 12, 31, 12)
SAID = {("in", "Intake"): YESTERDAY, ("out", "Exhaust"): YESTERDAY}


def test_every_fan_keeps_its_own_answer() -> None:
    """A fan that follows a busy part is seldom steady at the same time as another."""
    one = now(out=(None, 900))
    other = now(**{"in": (None, 1900)})
    assert seen(one).fit().answer == "cannot-tell"
    assert seen(one, MOVING).fit().fans[0].answer == "fits"
    assert seen(one, MOVING, other, MOVING).fit().answer == "fits"


def test_a_difference_counts_more_than_all_else() -> None:
    other = now(**{"in": (40, 590)})
    fans = seen(now(), other, now())
    fans.add(fit(now()), 100.0, 0.0)
    assert fans.fit(SAID).answer == "check"
    assert fans.to_ask() == ()
    fans.connected_anew()
    fans.add(fit(MOVING), 200.0, 200.0)
    assert fans.fit().answer == "check"


def test_a_new_connection_compares_again() -> None:
    fans = seen(now())
    fans.connected_anew()
    assert fans.fit().answer == "cannot-tell" and fans.to_ask() == ()
    fans.add(fit(MOVING), 500.0, 500.0)
    assert fans.fit().answer == "cannot-tell"
    fans.add(fit(MOVING), 559.0, 500.0)
    assert fans.to_ask() == ()
    fans.add(fit(MOVING), 560.0, 500.0)
    assert len(fans.to_ask()) == 2


def test_after_a_sleep_everything_is_compared_again() -> None:
    """Somebody may have changed a fan. Only what was different stays."""
    steady, fans = after(40, 40, 915), FansSeen()
    fans.add(fit(steady.latest()), 39.0, steady.began)
    assert fans.fit().answer == "fits"
    steady.add(now(**{"in": (40, 1550)}), 30000.0)
    fans.add(fit(steady.latest()), 30000.0, steady.began)
    assert fans.fit().answer == "cannot-tell"
    assert fans.to_ask() == ()
    other = seen(now(**{"in": (40, 590)}))
    other.add(fit(MOVING), 30000.0, 30000.0)
    assert other.fit().answer == "check"


def test_results_that_are_looked_at_in_turn_do_not_begin_again() -> None:
    """With many saved results, minutes can go by between two looks at the same one."""
    fans = seen(now())
    fans.add(fit(MOVING), 90.0, 0.0)
    assert fans.fit().answer == "fits"


def test_people_are_asked_about_a_fan_that_is_never_steady() -> None:
    readings = now(out=(None, 900))
    fans = seen(readings)
    fans.add(fit(readings), 59.0, 0.0)
    assert fans.to_ask() == ()
    fans.add(fit(readings), 60.0, 0.0)
    (asked,) = fans.to_ask()
    assert asked.key == ("out", "Exhaust")
    assert asked.why == "Exhaust did not keep one speed for long enough."
    assert fans.to_ask(SAID) == ()
    assert fans.fit(SAID).answer == "fits"
    assert [fan.said for fan in fans.fit(SAID).fans] == [None, YESTERDAY]
    assert fans.fit({("out", "Another name"): YESTERDAY}).answer == "cannot-tell"


def test_what_people_said_waits_until_the_fans_were_compared() -> None:
    """Somebody may have changed one since. Then its RPM shows that within a minute."""
    fans = seen(MOVING)
    assert fans.fit(SAID).answer == "cannot-tell"
    fans.add(fit(MOVING), 59.0, 0.0)
    assert fans.fit(SAID).answer == "cannot-tell" and fans.to_ask(SAID) == ()
    fans.add(fit(MOVING), 60.0, 0.0)
    assert fans.fit(SAID).answer == "fits"
    fans.add(fit(now(**{"in": (40, 1550)})), 61.0, 0.0)
    assert fans.fit(SAID).answer == "check"


def test_people_are_asked_at_once_about_a_fan_without_rpm() -> None:
    silent = saved(intake=dict.fromkeys(INTAKE, 0.0))
    for rpm in (None, 0.0):
        readings = now(**{"in": (80, rpm), "out": (None, 900)})
        fans = FansSeen()
        found = fit_of(silent, FANS, PARTS, readings)
        fans.add(found, 0.0, 0.0)
        (asked,) = fans.to_ask()
        assert asked.why == "FanControl shows no RPM for Intake."
        assert fans.to_ask(SAID) == ()
        assert [fan.answer for fan in fans.fit(SAID).fans] == ["fits", "cannot-tell"]
        fans.add(found, 60.0, 0.0)
        assert len(fans.to_ask()) == 2


def test_who_says_that_a_fan_was_changed_is_right() -> None:
    fans = seen(now())
    fans.say_changed([("in", "Intake")])
    found = fans.fit(SAID)
    assert found.answer == "check"
    assert found.why == ("You said that Intake is another fan now.",)


def test_what_is_gone_counts_only_while_it_is_gone() -> None:
    fans = seen(now())
    fans.add(fit_of(saved(), FANS[1:], PARTS, now()), 100.0, 0.0)
    assert fans.fit(SAID).answer == "test"
    assert fans.to_ask() == ()
    fans.add(fit(MOVING), 101.0, 0.0)
    assert fans.fit().answer == "fits"


def test_an_answer_without_fans_counts_as_a_whole() -> None:
    fans = FansSeen()
    fans.add(Fit("cannot-tell"), 0.0, 0.0)
    assert fans.fit() == Fit("cannot-tell")
    fans.add(Fit("fits", notes=("New.",)), 1.0, 0.0)
    assert fans.fit() == Fit("fits", notes=("New.",))


@pytest.mark.parametrize(
    ("made", "counts"),
    [
        (datetime(2026, 1, 5), False),
        (datetime(2026, 2, 5), True),
        (datetime(2026, 2, 20), True),
        (datetime(2026, 3, 5), True),
        (datetime(2026, 3, 6), False),
        (None, False),
    ],
)
def test_an_answer_counts_for_results_between_that_one_and_the_answer(
    made: datetime | None, counts: bool
) -> None:
    """A Yes in March at a result from February. Before that, nobody knows."""
    key = ("in", "Intake")
    answers = {key: SameFan(result=datetime(2026, 2, 5), said=datetime(2026, 3, 5))}
    assert said_the_same(answers, made) == (
        {key: datetime(2026, 3, 5)} if counts else {}
    )
    other = fit(now(**{"in": (40, 590)}))
    assert disproved(answers, made, other) == ({key} if counts else frozenset())
    assert disproved(answers, made, fit(now())) == frozenset()


# The readings to compare


def after(
    seconds: int, percent: float, rpm: float, more: SteadyReadings | None = None
) -> SteadyReadings:
    readings = more or SteadyReadings()
    start = 0 if more is None else 1000
    for second in range(seconds):
        readings.add(now(**{"in": (percent, rpm)}), float(start + second))
    return readings


def shown(readings: SteadyReadings) -> tuple[float | None, float | None]:
    found = readings.latest()
    return found.percent["in"], found.rpm["in"]


def test_a_short_look_decides_nothing() -> None:
    assert SteadyReadings().latest().percent == {}
    assert shown(after(20, 40, 590)) == (None, 590)
    assert fit(after(20, 40, 590).latest()).answer == "cannot-tell"
    assert shown(after(32, 40, 590)) == (40, 590)
    assert fit(after(32, 40, 590).latest()).answer == "check"


def test_a_fan_on_its_way_to_another_speed_waits_again() -> None:
    readings = after(60, 100, 2000)
    for second in range(60, 120):
        slowing = 915 + 1085 * 0.8 ** (second - 60)
        readings.add(now(**{"in": (40, slowing)}), float(second))
        assert fit(readings.latest()).answer in ("fits", "cannot-tell")
    assert fit(readings.latest()).answer == "fits"


def test_one_strange_reading_decides_nothing() -> None:
    readings = after(60, 40, 915)
    readings.add(now(**{"in": (40, 0)}), 60.0)
    readings.add(now(**{"in": (40, 30000)}), 61.0)
    assert fit(readings.latest()).answer == "fits"


@pytest.mark.parametrize("seconds", [1, 3, 6, 9, 15, 25])
@pytest.mark.parametrize("wrong", [0.0, 450.0, 30000.0])
def test_an_rpm_that_drops_out_never_counts_as_another_fan(
    seconds: int, wrong: float
) -> None:
    readings = after(60, 80, 1670)
    for second in range(60, 120):
        out = second < 60 + seconds
        rpm = wrong if out and (wrong == 0 or seconds < 10 or second % 2) else 1670
        readings.add(now(**{"in": (80, rpm)}), float(second))
        assert fit(readings.latest()).answer in ("fits", "cannot-tell")
    assert fit(readings.latest()).answer == "fits"


def test_a_fan_that_stopped_for_good_is_noticed() -> None:
    readings = after(100, 80, 0)
    assert fit(readings.latest()).answer == "check"


def test_a_curve_that_moves_by_a_percent_is_steady_enough() -> None:
    readings = SteadyReadings()
    for second in range(60):
        percent = 50.0 + second // 8 % 2
        readings.add(now(**{"in": (percent, 20.8 * percent + 82)}), float(second))
    assert fit(readings.latest()).answer == "fits"


def test_a_pause_begins_again() -> None:
    """The PC slept, or FanControl was gone."""
    readings = after(60, 40, 915)
    readings.add(now(**{"in": (40, 2000)}), 500.0)
    assert shown(readings) == (None, 2000)
    assert readings.began == 500.0


def test_readings_without_a_pause_have_one_beginning() -> None:
    assert SteadyReadings().began is None
    assert after(200, 40, 915).began == 0.0


def test_a_gap_in_the_readings_of_one_fan_is_no_speed() -> None:
    readings = after(60, 40, 915)
    for second in range(60, 72):
        readings.add(now(**{"in": (None, None)}), float(second))
    assert shown(readings) == (None, None)


def test_swaps_of_all_fans_are_noticed_at_the_speeds_of_an_idle_pc() -> None:
    """The sound test measured each of them every few percent."""
    curves: Sequence[Mapping[float, float]] = (INTAKE, EXHAUST, SLOW_MODEL)
    for old in curves:
        for new in curves:
            sound = heard({p: old[40] * p / 40 for p in SOUND_PERCENTS if p < 40})
            result = saved(intake=old)
            turning = now(**{"in": (27, new[40] * 27 / 40)})
            found = fit_of(result, FANS, PARTS, turning, sound)
            assert (found.answer == "fits") == (old is new)
