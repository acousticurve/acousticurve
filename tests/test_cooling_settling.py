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


@pytest.mark.parametrize("minutes", [2, 4])
def test_where_a_slow_part_ends_up_is_known_long_before_it_gets_there(
    minutes: float,
) -> None:
    """Once an earlier step has shown how slow it is."""
    recording = filled({"ram": warming(58, minutes, 180)})
    ends_c, off_c = recording.ends({"ram": 60 * minutes})["ram"]
    assert ends_c == pytest.approx(58, abs=0.2)
    assert recording.averages()["ram"] < 57
    assert off_c < 4.5


def test_the_longer_a_step_the_better_its_end_is_known() -> None:
    off = [
        filled({"ram": warming(58, 4, seconds)}).ends({"ram": 240.0})["ram"][1]
        for seconds in (90, 150, 300, 600)
    ]
    assert off == sorted(off, reverse=True)
    assert off[-1] < 1


def test_the_end_is_within_what_is_said_for_a_part_nobody_knows() -> None:
    ends_c, off_c = filled({"ram": warming(58, 3, 240)}).ends({})["ram"]
    assert abs(ends_c - 58) <= off_c


def test_a_reading_that_jumps_about_ends_at_its_average() -> None:
    """As that of a processor does. A curve through the jumps would lead anywhere."""
    noise = np.random.default_rng(3).normal(0, 1.5, 120)
    ends_c, _ = filled({"cpu": (68 + noise).tolist()}).ends({"cpu": 200.0})["cpu"]
    assert ends_c == pytest.approx(float(np.mean(68 + noise[-60:])), abs=0.1)


def test_nobody_knows_the_end_from_one_reading_of_a_drive() -> None:
    values = {"cpu": [50.0] * 121, "drive": [40.0] * 121}
    known = filled(values, {"drive": 61.0}).ends({})
    assert known["cpu"] == (50, 0) and known["drive"][1] == math.inf
    assert filled(values, {"drive": 60.0}).ends({})["drive"] == (40, 0)


def test_the_first_minute_does_not_tell_where_anything_ends_up() -> None:
    assert filled({"cpu": warming(60, 1, 59)}).ends({})["cpu"][1] == math.inf


@pytest.mark.parametrize("minutes", [1, 2, 5])
def test_a_step_shows_how_slow_a_part_is(minutes: float) -> None:
    noise = np.random.default_rng(4).normal(0, 0.1, 600)
    values = (np.array(warming(60, minutes, 600)) + noise).tolist()
    assert filled({"ram": values}).slowness()["ram"] == pytest.approx(
        60 * minutes, rel=0.2
    )


def test_the_end_of_a_big_water_loop_stays_unknown() -> None:
    """After some minutes it warms nearly as fast as in the first."""
    recording = filled({"cpu": warming(90, 30, 600)})
    assert recording.slowness() == {"cpu": math.inf}
    assert recording.ends(recording.slowness())["cpu"][1] == math.inf


def test_a_slight_rise_can_be_the_start_of_a_long_one() -> None:
    """In the first step of a load, before anything has shown how slow the part is."""
    recording = filled({"cpu": warming(77, 40, 120)})
    assert not recording.slowness()
    assert recording.ends({})["cpu"][1] < 5
    assert recording.ends({}, first=True)["cpu"][1] > 10
    known = {"cpu": 100.0}
    assert recording.ends(known, first=True) == recording.ends(known)


def test_small_or_unclear_changes_do_not_show_how_slow_a_part_is() -> None:
    noise = np.random.default_rng(5).normal(0, 1.5, 600)
    values = {
        "little": warming(51, 2, 600),
        "jumps": (np.array(warming(53, 2, 600)) + noise).tolist(),
        "steady": [50.0] * 600,
    }
    assert not filled(values).slowness()
    assert not filled({"short": warming(60, 1, 100)}).slowness()
