import math

import numpy as np
import pytest

from acousticurve.measure.settling import Recording


def filled(
    values: dict[str, list[float]], read_every_s: dict[str, float] | None = None
) -> Recording:
    recording = Recording(values, read_every_s or {})
    for reading in zip(*values.values(), strict=True):
        recording.add(dict(zip(values, reading, strict=True)), {})
    return recording


def ramp(per_minute: float, seconds: int) -> list[float]:
    return [50 + per_minute * second / 60 for second in range(seconds)]


@pytest.mark.parametrize(
    ("per_minute", "settled"), [(0.0, True), (0.09, True), (-0.11, False), (0.5, False)]
)
def test_settled_below_a_tenth_of_a_degree_a_minute(
    per_minute: float, settled: bool
) -> None:
    assert filled({"cpu": ramp(per_minute, 200)}).settled() is settled


def test_a_sensor_with_whole_degrees_is_recognised() -> None:
    values = {
        "whole": [59.0] * 100 + [60.0] * 100,
        "other": [52.85] * 100 + [53.85] * 100,
        "still": [40.0] * 200,
        "exact": [50.0] * 100 + [50.25] * 100,
    }
    recording = filled(values)
    assert [s for s in values if recording.shows_whole_degrees(s)] == [
        "whole",
        "other",
        "still",
    ]


def test_what_a_part_has_risen_by_since_the_middle_of_a_step() -> None:
    values = {"slow": ramp(0.2, 1200), "still": [40.0] * 1200}
    risen = filled(values).risen(values)
    assert risen == {"slow": pytest.approx(0.2 * 9), "still": 0}
    assert filled({"cpu": [50.0]}).risen(["cpu"]) == {"cpu": 0}


def test_every_temperature_must_settle() -> None:
    assert not filled({"cpu": ramp(0, 200), "ram": ramp(0.2, 200)}).settled()


def test_two_minutes_are_needed() -> None:
    assert not filled({"cpu": ramp(0, 119)}).settled()
    assert filled({"cpu": ramp(0, 120)}).settled()


def test_noise_does_not_hide_a_steady_temperature() -> None:
    noise = np.random.default_rng(1).normal(50, 0.25, 200).round(1)
    assert filled({"cpu": noise.tolist()}).settled()


def test_only_the_last_two_minutes_are_averaged() -> None:
    assert filled({"cpu": [90.0] * 50 + [50.0] * 60 + [52.0] * 60}).averages() == {
        "cpu": 51.0
    }


def test_a_new_step_does_not_count_what_came_before() -> None:
    recording = filled({"cpu": [40.0] * 300})
    recording.start_step()
    assert recording.step_length == 0
    assert not recording.settled()
    for _ in range(10):
        recording.add({"cpu": 60.0}, {})
    assert recording.step_length == 10
    assert recording.averages() == {"cpu": 60.0}
    assert len(recording.log().values["cpu"]) == 310
    assert recording.log().interval_s == 1.0


def test_a_drive_that_was_just_read_again_has_not_settled() -> None:
    """Nearly the whole window still repeats the reading before."""
    drive = [40.0] * 119 + [41.0]
    assert filled({"drive": drive}).settled()
    minutely = {"drive": 60.0}
    assert not filled({"drive": drive + [41.0] * 119}, minutely).settled()
    assert filled({"drive": drive + [41.0] * 120}, minutely).settled()


def test_a_drive_that_was_not_read_twice_has_not_settled() -> None:
    values = {"cpu": [50.0] * 600, "drive": [40.0] * 600}
    assert not filled(values, {"drive": 300.0}).settled()
    values = {"cpu": [50.0] * 601, "drive": [40.0] * 601}
    assert filled(values, {"drive": 300.0}).settled()


def test_a_drive_does_not_make_the_others_settle() -> None:
    values = {"cpu": ramp(0.5, 200), "drive": [40.0] * 200}
    assert not filled(values, {"drive": 60.0}).settled()


def warming(towards: float, minutes: float, seconds: int = 1800) -> list[float]:
    """From 50, by a cooler that takes this long."""
    return [
        towards - (towards - 50) * math.exp(-second / 60 / minutes)
        for second in range(seconds)
    ]


@pytest.mark.parametrize("minutes", [10, 15, 25, 40])
def test_where_a_slow_cooler_ends_up_is_estimated(minutes: float) -> None:
    recording = filled({"cpu": warming(80, minutes)})
    assert 79.7 < recording.ends_at()["cpu"] < 82


def test_the_estimate_is_no_lower_with_a_fast_part_in_front() -> None:
    fast, slow = warming(65, 1), warming(65, 20)
    both = [a + b for a, b in zip(fast, slow, strict=True)]
    assert 129.7 < filled({"cpu": both}).ends_at()["cpu"] < 132


def test_a_rise_that_does_not_slow_down_ends_far_higher() -> None:
    recording = filled({"cpu": ramp(0.5, 1800)})
    assert recording.ends_at()["cpu"] > 65 + 20


def test_a_card_whose_own_fans_stop_for_a_moment_does_not_end_far_higher() -> None:
    """As on a real PC: at 55 °C its fans stopped, and it was 5 °C warmer at once."""
    values = [55.0] * 1680 + [55 + 4.5 * min(s / 60, 1) for s in range(120)]
    assert 58 < filled({"gpu": values}).ends_at()["gpu"] < 65


def test_the_estimate_is_never_below_the_last_value() -> None:
    values = [*warming(80, 15), 95.0]
    assert filled({"cpu": values}).ends_at()["cpu"] >= 95


def test_a_part_that_does_not_get_warmer_stays_at_its_average() -> None:
    recording = filled({"cpu": [70.0] * 1800, "ram": ramp(-0.5, 1800)})
    assert recording.ends_at() == pytest.approx(recording.averages())


def test_noise_hardly_changes_the_estimate() -> None:
    noise = np.random.default_rng(2).normal(0, 0.5, 1800)
    values = (np.array(warming(80, 15)) + noise).tolist()
    assert 78.5 < filled({"cpu": values}).ends_at()["cpu"] < 82.5


@pytest.mark.parametrize("minutes", [1, 2, 3])
def test_about_where_a_part_ends_up_shows_after_two_minutes(minutes: float) -> None:
    recording = filled({"cpu": warming(80, minutes, seconds=120)})
    assert recording.about_ends_at("cpu") == pytest.approx(80, abs=11)


def test_nobody_can_tell_from_a_few_readings() -> None:
    assert filled({"cpu": warming(80, 2, seconds=50)}).about_ends_at("cpu") is None
    drive = filled({"drive": [40.0] * 60 + [45.0] * 60}, {"drive": 60.0})
    assert drive.about_ends_at("drive") is None


CORES = [f"/amdcpu/0/temperature/{n}" for n in range(20)]


def recorded(
    rng: np.random.Generator, rises_per_minute: float, *, as_chip: bool
) -> Recording:
    """20 cores for six minutes. Each jumps by itself, as on a real processor."""
    chips = dict.fromkeys(CORES, "/amdcpu/0") if as_chip else {}
    recording = Recording(CORES, chips=chips)
    for second in range(360):
        around = 70 + rises_per_minute * second / 60
        jumps = rng.normal(around, 1.0, len(CORES)).tolist()
        recording.add(dict(zip(CORES, jumps, strict=True)), {})
    return recording


@pytest.mark.parametrize("windows", [1, 3])
def test_the_cores_of_a_chip_may_jump(windows: int) -> None:
    rng = np.random.default_rng(3)
    for _ in range(20):
        assert recorded(rng, 0.0, as_chip=True).settled(windows)
    if windows == 1:
        assert not recorded(rng, 0.0, as_chip=False).settled(windows)


@pytest.mark.parametrize("windows", [1, 2, 3])
def test_a_chip_that_gets_warmer_is_noticed_all_the_same(windows: int) -> None:
    rng = np.random.default_rng(4)
    for _ in range(20):
        recording = recorded(rng, 0.25, as_chip=True)
        assert not recording.settled(windows)
        assert recording.changing(CORES[:12], windows) == {*CORES[:12]}


def test_nothing_is_steady_in_six_minutes_before_there_are_so_many() -> None:
    recording = Recording(["a", "drive"], {"drive": 60.0})
    for _ in range(121):
        recording.add({"a": 50.0, "drive": 40.0}, {})
    assert recording.settled()
    assert recording.changing(["a", "drive"], 3) == {"a", "drive"}
