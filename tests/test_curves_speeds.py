import math
from dataclasses import replace

import pytest
from test_curves_samples import FRONT, PERCENTS, sound

from acousticurve.analysis import FanResult, StepResult
from acousticurve.curves.speeds import Gap, total_level, usable_speeds


def test_quiet_is_the_quietest_measured_speed() -> None:
    speeds = usable_speeds(sound(FRONT), slowest_cooled=25)
    assert speeds.quiet == 20
    assert speeds.allowed[0] == 20 and speeds.allowed[-1] == 100
    assert speeds.gaps == () and speeds.hums_everywhere is False


def test_quiet_is_not_always_the_slowest() -> None:
    fan = sound(FRONT)
    loud_start = [replace(fan.steps[0], level_db=-50), *fan.steps[1:]]
    assert usable_speeds(replace(fan, steps=loud_start), 25).quiet == 25


def test_a_fan_that_stands_still_does_not_count_as_quiet() -> None:
    assert usable_speeds(sound(FRONT, stops_below=35), 25).quiet == 35


def test_without_a_speed_signal_only_speeds_that_were_seen_to_cool() -> None:
    assert usable_speeds(sound(FRONT, signal=False), 25).quiet == 25
    # 0 rpm at every speed is a missing signal, not a fan that never turns.
    assert usable_speeds(sound(FRONT, stops_below=200), 25).quiet == 25


def masked(fan: FanResult, *percents: float) -> FanResult:
    """The background noise covers it at these speeds."""
    return replace(
        fan,
        steps=[
            replace(s, level_db=-70, at_background=s.percent in percents)
            if s.percent in percents
            else s
            for s in fan.steps
        ],
    )


def test_without_rpm_a_masked_speed_may_be_a_stopped_fan() -> None:
    fan = masked(sound(FRONT, signal=False), 20, 25, 30, 35)
    assert usable_speeds(fan, 25).allowed[0] == usable_speeds(fan, 25).quiet == 40


def test_without_rpm_a_noise_at_a_slower_speed_than_a_masked_one_is_not_the_fan() -> (
    None
):
    fan = masked(sound(FRONT, signal=False), 20, 30, 35)
    assert usable_speeds(fan, 25).quiet == 40


def test_a_fan_without_rpm_that_nobody_heard_runs_at_full_speed() -> None:
    fan = masked(sound(FRONT, signal=False), *PERCENTS)
    speeds = usable_speeds(fan, 25)
    assert speeds.quiet == 100 and speeds.allowed == (100,)
    assert not speeds.hums_everywhere


def test_with_rpm_a_masked_speed_is_a_quiet_one() -> None:
    assert usable_speeds(masked(sound(FRONT), 20, 25, 30), 25).quiet == 20


def test_a_humming_range_reaches_to_the_next_good_speeds() -> None:
    speeds = usable_speeds(sound(FRONT, bad=[(45, 50)]), 25)
    assert speeds.gaps == (Gap(40, 55),)
    assert 45 not in speeds.allowed and 50 not in speeds.allowed


def test_humming_at_the_slowest_speeds_moves_the_quiet_speed() -> None:
    speeds = usable_speeds(sound(FRONT, bad=[(20, 30)]), 25)
    assert speeds.quiet == 35 and speeds.gaps == ()


def test_full_speed_is_always_allowed() -> None:
    speeds = usable_speeds(sound(FRONT, bad=[(90, 100)]), 25)
    assert speeds.allowed[-2:] == (85, 100)
    assert speeds.gaps == (Gap(85, 100),)


def test_full_speed_is_allowed_when_the_test_did_not_reach_it() -> None:
    speeds = usable_speeds(sound(FRONT, percents=(20, 40, 60, 80)), 25)
    assert speeds.allowed == (20, 40, 60, 80, 100)
    assert speeds.levels[100] > speeds.levels[80]


def test_a_fan_that_always_hums_keeps_its_quietest_speed() -> None:
    speeds = usable_speeds(sound(FRONT, bad=[(20, 100)]), 25)
    assert speeds.quiet == 20 and speeds.hums_everywhere


def test_spoiled_recordings_are_not_trusted() -> None:
    fan = sound(FRONT)
    spoiled = [replace(fan.steps[0], steady=False), *fan.steps[1:]]
    assert usable_speeds(replace(fan, steps=spoiled), 25).quiet == 25


def test_a_spoiled_recording_does_not_make_full_speed_look_quiet() -> None:
    fan = sound(FRONT)
    muted = replace(fan.steps[-1], level_db=float("-inf"), steady=False)
    speeds = usable_speeds(replace(fan, steps=[*fan.steps[:-1], muted]), 25)
    assert speeds.levels[100] == pytest.approx(-40, abs=0.1)


def test_speeds_hidden_by_the_room_count_as_equally_quiet() -> None:
    fan = sound(FRONT)
    hidden = [
        replace(s, level_db=level, at_background=True)
        for s, level in zip(fan.steps, (-70, -72, -71), strict=False)
    ]
    assert usable_speeds(replace(fan, steps=[*hidden, *fan.steps[3:]]), 25).quiet == 20


def test_loudness_adds_as_power() -> None:
    assert total_level([-50, -50]) == pytest.approx(-46.99, abs=0.01)
    assert total_level([-50, -80]) == pytest.approx(-50, abs=0.01)


def levels(*steps: tuple[float, float, bool]) -> FanResult:
    """Percent, dB, and whether the room hides it."""
    return replace(
        sound(FRONT),
        steps=[StepResult(p, p * 15, db, 1.3, at, True, [], []) for p, db, at in steps],
    )


def test_a_speed_that_the_room_hides_is_no_louder_than_a_faster_one() -> None:
    # The room is in the level where it hides the fan, and taken out where it does not.
    fan = levels((25, -64, True), (65, -61, True), (85, -63, False), (100, -58, False))
    speeds = usable_speeds(fan, 20)
    assert speeds.levels[65] == -61
    assert speeds.sounds[65] == pytest.approx(-63 + 50 * math.log10(65 / 85))
    assert speeds.sounds[25] < speeds.sounds[65] < speeds.sounds[85] == -63


def test_a_fan_that_was_never_heard_still_counts_as_quieter_when_slower() -> None:
    fan = levels((25, -64, True), (65, -64.2, True), (100, -64.1, True))
    sounds = usable_speeds(fan, 20).sounds
    assert sounds[25] < sounds[65] < sounds[100]


def test_a_faster_speed_is_quieter_only_if_that_is_more_than_chance() -> None:
    fan = levels(
        (25, -60, False), (50, -50, False), (70, -50.9, False), (100, -45, False)
    )
    assert usable_speeds(fan, 20).sounds[70] == -50
    fan = levels(
        (25, -60, False), (50, -50, False), (70, -53, False), (100, -45, False)
    )
    assert usable_speeds(fan, 20).sounds[70] == -53


def test_the_quiet_speed_is_the_slowest_of_those_that_sound_alike() -> None:
    fan = levels((25, -50, False), (65, -50.4, False), (100, -45, False))
    assert usable_speeds(fan, 20).quiet == 25
