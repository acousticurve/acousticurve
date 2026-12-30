import numpy as np
import pytest

from acousticurve.curves.averaging import (
    LONGEST_S,
    FullLoad,
    choose_averaging,
    find_averaged_sensor,
    heats_suddenly,
    moving_average,
)
from acousticurve.dsp.arrays import Floats
from acousticurve.measure.cooling_model import TemperatureLog

CPU = "/cpu/0/temperature/0"


def log(values: Floats, interval_s: float = 1.0) -> TemperatureLog:
    return TemperatureLog(interval_s, {CPU: values})


def spiky(every_s: int = 40, long_s: int = 4, high: float = 20) -> TemperatureLog:
    """Short spikes at uneven times on a steady 45 degrees."""
    rng = np.random.default_rng(1)
    values: Floats = np.full(3600, 45.0)
    at = 10
    while at < 3500:
        values[at : at + long_s] += high * rng.uniform(0.5, 1.5)
        at += int(every_s * rng.uniform(0.5, 1.5))
    return log(values)


def rise(
    slow_c: float = 15, slow_s: float = 200, sudden_c: float = 25
) -> TemperatureLog:
    """A chip that jumps when the load starts at 20 s, on a cooler that warms slowly."""
    t: Floats = np.maximum(np.arange(900.0) - 20, 0)
    values = 40 + sudden_c * (1 - np.exp(-t / 1.5)) + slow_c * (1 - np.exp(-t / slow_s))
    return log(values)


def no_chip(slow_c: float = 15) -> TemperatureLog:
    """A part that only warms slowly, such as memory."""
    return rise(slow_c, sudden_c=0)


NOTHING = TemperatureLog(1, {})
"""Nobody recorded everyday use, which is optional."""


def test_moving_average_only_looks_back() -> None:
    values: Floats = np.array([0, 0, 6, 0, 0, 0], dtype=np.float64)
    assert moving_average(values, 3).tolist() == [0, 0, 2, 2, 2, 0]


@pytest.mark.parametrize("everyday", [NOTHING, spiky()])
def test_a_part_that_does_not_jump_with_its_load_is_not_averaged(
    everyday: TemperatureLog,
) -> None:
    choice = choose_averaging(CPU, everyday, [no_chip()], 85)
    assert choice.seconds is None and choice.why == "calm"


def boosted(more: float, for_s: float, noise: float = 0) -> TemperatureLog:
    """A CPU that draws so many times the power for a while when its load starts."""
    chip = cooler = 0.0
    values: list[float] = []
    for second in range(900):
        power = 0 if second < 20 else more if second < 20 + for_s else 1
        chip += (20 * power - chip) * 0.4
        cooler += (15 * power - cooler) / 150
        values.append(40 + chip + cooler)
    noises = np.random.default_rng(2).normal(0, noise, len(values))
    return log(np.array(values) + noises)


@pytest.mark.parametrize("more", [1.3, 1.6, 2.0])
@pytest.mark.parametrize("for_s", [10, 14, 28, 56])
def test_no_average_for_a_cpu_that_draws_more_power_at_first(
    more: float, for_s: float
) -> None:
    """It heats its cooler faster than what comes after that shows."""
    warms = [boosted(more, for_s, noise=0.5)]
    choice = choose_averaging(CPU, NOTHING, warms, 85, FullLoad(75, 80))
    assert choice.seconds is None and choice.why == "boost"


def test_small_ups_and_downs_are_no_boost() -> None:
    warms = [boosted(1, 0, noise=1.0)]
    choice = choose_averaging(CPU, NOTHING, warms, 85, FullLoad(75, 80))
    assert choice.seconds is not None and choice.seconds > 10


def test_a_cooler_that_warms_quickly_shortens_the_average() -> None:
    everyday = spiky(every_s=60, long_s=8, high=15)
    slow = choose_averaging(CPU, everyday, [rise(slow_c=5)])
    quick = choose_averaging(CPU, everyday, [rise(slow_c=5), rise(slow_c=25)])
    assert slow.seconds is not None and quick.seconds is not None
    assert quick.seconds < slow.seconds
    assert quick.delay_c < 2


def test_the_jump_of_the_chip_itself_does_not_count_as_delay() -> None:
    small = choose_averaging(CPU, spiky(), [rise(sudden_c=5)])
    large = choose_averaging(CPU, spiky(), [rise(sudden_c=45)])
    assert small.seconds == large.seconds


def test_no_averaging_where_it_would_cost_too_much() -> None:
    choice = choose_averaging(CPU, spiky(), [rise(slow_c=400, slow_s=100)])
    assert choice.seconds is None and choice.why == "too quick"


def test_without_a_measured_rise_nothing_is_averaged() -> None:
    choice = choose_averaging(CPU, spiky(), [])
    assert choice.seconds is None and choice.why == "not measured"
    unknown = choose_averaging("/other", spiky(), [rise()])
    assert unknown.seconds is None and unknown.why == "not measured"


@pytest.mark.parametrize("everyday", [NOTHING, log(np.full(3600, 45.0)), spiky()])
def test_a_chip_is_always_averaged_as_it_jumps_with_its_load(
    everyday: TemperatureLog,
) -> None:
    choice = choose_averaging(CPU, everyday, [rise(slow_c=5)], 85)
    assert choice.seconds == LONGEST_S and choice.why == "jumps"


def test_the_average_may_be_longer_where_the_load_leaves_room() -> None:
    warms = [rise(slow_c=25)]
    seconds = [
        choose_averaging(CPU, NOTHING, warms, limit).seconds
        for limit in (None, 80, 100, 110)
    ]
    assert None not in seconds
    known = [s for s in seconds if s is not None]
    assert known == sorted(known)
    assert known[0] == known[1] < known[2] <= known[3] == LONGEST_S


def test_everyday_use_that_is_warm_leaves_less_room() -> None:
    warms = [rise(slow_c=25)]
    cool = choose_averaging(CPU, NOTHING, warms, 105).seconds
    warm = choose_averaging(CPU, log(np.full(3600, 65.0)), warms, 105).seconds
    assert cool is not None and warm is not None
    assert warm < cool


def test_no_average_where_a_hot_room_takes_all_the_room_below_the_limit() -> None:
    def seconds(fast_c: float) -> int | None:
        full = FullLoad(fast_c, fast_c)
        return choose_averaging(CPU, NOTHING, [rise(slow_c=5)], 85, full).seconds

    assert seconds(82) is None
    near = seconds(79.5)
    assert near is not None and near < LONGEST_S
    assert seconds(70) == LONGEST_S


def test_the_more_the_fans_help_the_shorter_the_average() -> None:
    warms = [rise(slow_c=15)]
    seconds = [
        choose_averaging(CPU, NOTHING, warms, 85, FullLoad(70, 70 + more)).seconds or 0
        for more in (0, 10, 30)
    ]
    assert seconds[0] == choose_averaging(CPU, NOTHING, warms, 85).seconds
    assert seconds[0] > seconds[1] > seconds[2] > 0


def test_a_small_cooler_gets_a_short_average() -> None:
    """It is nearly as warm as it gets before the chip has settled, so what is left to
    see then looks slow."""
    small = choose_averaging(CPU, NOTHING, [rise(slow_c=20, slow_s=12)], 85)
    large = choose_averaging(CPU, NOTHING, [rise(slow_c=20, slow_s=150)], 85)
    assert large.seconds is not None and large.seconds > 20
    assert small.seconds is None or small.seconds <= 5
    assert small.warming_c_per_s > 20 / 12 / 2


def test_other_intervals_and_missing_readings() -> None:
    values = spiky().values[CPU].copy()
    every_second = choose_averaging(CPU, log(values), [rise()])
    halves = np.repeat(values, 2)
    halves[100:110] = np.nan
    twice = choose_averaging(CPU, log(halves, 0.5), [rise()])
    assert every_second.seconds is not None and twice.seconds is not None
    assert abs(every_second.seconds - twice.seconds) <= 2


def test_tells_chips_from_slow_parts() -> None:
    assert heats_suddenly(CPU, [rise()])
    assert not heats_suddenly(CPU, [rise(sudden_c=0)])
    assert heats_suddenly(CPU, [])  # unknown: the quicker times are safer


def time_sensor(name: str, seconds: float, source: str = CPU) -> dict[str, object]:
    return {
        "SelectedTempSource": {"Identifier": source},
        "NickName": name,
        "Identifier": f"Time/{name}",
        "SelectedTime": seconds,
    }


def config(*sensors: dict[str, object]) -> dict[str, object]:
    return {"FanControl": {"CustomSensors": [*sensors]}}


def test_finds_a_fitting_sensor_of_the_user() -> None:
    choice = choose_averaging(CPU, spiky(), [rise()])
    assert choice.seconds is not None
    near = choice.seconds - 1
    sensors = config(
        time_sensor("Far too long", 300),
        time_sensor("Other part", near, "/gpu/0/temperature/0"),
        time_sensor("Mine", near),
    )
    found = find_averaged_sensor(sensors, CPU, choice)
    assert found is not None
    assert found.identifier == "Time/Mine" and found.seconds == near


def test_ignores_sensors_that_do_not_fit() -> None:
    choice = choose_averaging(CPU, spiky(), [rise()])
    assert find_averaged_sensor(config(time_sensor("Long", 300)), CPU, choice) is None
    assert find_averaged_sensor(config(), CPU, choice) is None
    assert find_averaged_sensor({}, CPU, choice) is None
    calm = choose_averaging(CPU, NOTHING, [no_chip()])
    assert find_averaged_sensor(config(time_sensor("Any", 5)), CPU, calm) is None
