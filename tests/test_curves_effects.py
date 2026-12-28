import pytest

from acousticurve.curves.effects import CoolingModel
from acousticurve.measure.cooling_model import CoolingStep, Load

CPU, GPU, RAM = "/cpu/0/temperature/0", "/gpu/0/temperature/0", "/ram/0/temperature/0"
FRONT, REAR = "/chip/control/0", "/chip/control/1"


def step(
    front: float,
    rear: float,
    temperatures: dict[str, float],
    settled: bool = True,
    loads: tuple[Load, ...] = ("cpu",),
) -> CoolingStep:
    return CoolingStep(loads, {FRONT: front, REAR: rear}, temperatures, settled)


ONE_AT_A_TIME = [
    step(50, 50, {CPU: 70, RAM: 45}),
    step(25, 50, {CPU: 78, RAM: 45.4}),
    step(100, 50, {CPU: 66, RAM: 45}),
    step(50, 25, {CPU: 71, RAM: 51}),
    step(50, 100, {CPU: 69.5, RAM: 42}),
]


def test_tested_combinations_give_what_was_measured() -> None:
    model = CoolingModel(ONE_AT_A_TIME)
    for one in ONE_AT_A_TIME:
        assert model.was_tested(one.percents)
        for sensor, measured in one.temperatures.items():
            assert model.temperature(sensor, one.percents) == pytest.approx(measured)


def test_untested_combinations_add_the_effect_of_each_fan() -> None:
    model = CoolingModel(ONE_AT_A_TIME)
    both_slow = {FRONT: 25.0, REAR: 25.0}
    assert not model.was_tested(both_slow)
    assert model.temperature(CPU, both_slow) == pytest.approx(70 + 8 + 1)
    assert model.temperature(RAM, both_slow) == pytest.approx(45 + 0.4 + 6)


def test_between_measured_speeds_it_stays_on_the_warm_side() -> None:
    model = CoolingModel(ONE_AT_A_TIME)
    # A fan gains most at low speeds, so the true value is below the straight line.
    assert model.temperature(CPU, {FRONT: 75, REAR: 50}) == pytest.approx(68)
    # Below the slowest measured speed it warms faster and faster.
    slower = model.temperature(CPU, {FRONT: 20, REAR: 50})
    assert slower == pytest.approx(78 + 8 / (1 / 25 - 1 / 50) * (1 / 20 - 1 / 25))


def test_effect_of_every_fan_on_every_temperature() -> None:
    model = CoolingModel(ONE_AT_A_TIME)
    assert model.effect(FRONT, CPU, 25).degrees == pytest.approx(12)
    assert model.effect(REAR, RAM, 25).degrees == pytest.approx(9)
    assert model.effect(REAR, CPU, 25).degrees == pytest.approx(1.5)
    assert model.effect(FRONT, CPU, 50).degrees == pytest.approx(4)


def test_under_one_degree_is_no_effect() -> None:
    effect = CoolingModel(ONE_AT_A_TIME).effect(FRONT, RAM, 25)
    assert effect.degrees == pytest.approx(0.4) and not effect.matters
    assert CoolingModel(ONE_AT_A_TIME).effect(REAR, CPU, 25).matters


def test_effect_is_taken_where_it_is_largest() -> None:
    gpu_load = [
        step(p, 50, {CPU: 50 + warmer}, loads=("gpu",))
        for p, warmer in ((25, 20), (50, 5), (100, 0))
    ]
    model = CoolingModel([*ONE_AT_A_TIME, *gpu_load])
    assert model.effect(FRONT, CPU, 25).degrees == pytest.approx(20)


def test_the_warmest_load_counts() -> None:
    gaming = step(50, 50, {CPU: 60, GPU: 72}, loads=("gpu",))
    model = CoolingModel([*ONE_AT_A_TIME, gaming])
    held = {FRONT: 50.0, REAR: 50.0}
    assert model.temperature(CPU, held) == pytest.approx(70)
    assert model.temperature(GPU, held) == pytest.approx(72)


def test_repeated_steps_are_averaged_and_unsettled_ones_count_less() -> None:
    same = model_of(step(50, 50, {CPU: 70}), step(50, 50, {CPU: 72}))
    assert same.temperature(CPU, {FRONT: 50, REAR: 50}) == pytest.approx(71)
    unsure = model_of(step(50, 50, {CPU: 70}), step(50, 50, {CPU: 72}, settled=False))
    assert 70 < unsure.temperature(CPU, {FRONT: 50, REAR: 50}) < 71


def model_of(*steps: CoolingStep) -> CoolingModel:
    return CoolingModel(steps)


def test_says_which_effects_rest_on_unsettled_steps() -> None:
    steps = [
        step(25, 50, {CPU: 78}, settled=False),
        step(50, 50, {CPU: 70}),
        step(100, 50, {CPU: 66}),
        step(50, 25, {CPU: 71}),
        step(50, 100, {CPU: 69}),
    ]
    model = CoolingModel(steps)
    assert not model.effect(FRONT, CPU, 25).settled
    assert model.effect(REAR, CPU, 25).settled


def test_knows_which_fans_and_temperatures_were_measured() -> None:
    model = CoolingModel(ONE_AT_A_TIME)
    assert model.fans == (FRONT, REAR)
    assert model.sensors == (CPU, RAM)
    assert model.slowest(FRONT) == 25
    assert CoolingModel([]).fans == ()
