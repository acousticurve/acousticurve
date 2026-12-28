from dataclasses import replace

import pytest
from test_curves_samples import FRONT, sound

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
