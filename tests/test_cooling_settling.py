import numpy as np
import pytest

from acousticurve.measure.settling import Recording


def filled(values: dict[str, list[float]]) -> Recording:
    recording = Recording(values)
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
