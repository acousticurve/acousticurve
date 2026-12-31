from dataclasses import replace

import pytest

from acousticurve.curves.effects import CoolingModel
from acousticurve.measure.cooling_model import CoolingStep, LeftOutStep, Load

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
    def between(settled: bool) -> float:
        last = step(50, 50, {CPU: 72}, settled=settled)
        model = model_of(step(50, 50, {CPU: 70}), last)
        return model.temperature(CPU, {FRONT: 50, REAR: 50})

    # The PC may have got warmer as well, and then the last one is right.
    assert 71 <= between(True) < 72
    # With a rise that is left, the first one counts more.
    assert 71 < between(False) < between(True)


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


def own(fan: str, front: float, rear: float, cpu: float, part: int = 0) -> CoolingStep:
    speeds = {FRONT: front, REAR: rear}
    return CoolingStep(("cpu",), speeds, {CPU: cpu}, True, fan=fan, asked=40, part=part)


def together(percent: float, cpu: float, part: int = 0) -> CoolingStep:
    speeds = {FRONT: percent, REAR: percent}
    asked = percent
    return CoolingStep(("cpu",), speeds, {CPU: cpu}, True, asked=asked, part=part)


FROM_60 = [
    together(100, 60),
    together(60, 64),
    own(FRONT, 30, 60, 69),
    own(REAR, 60, 30, 69),
]
"""Each adds 3 degrees for every 1/speed more."""


def test_fans_that_were_slowed_together_add_up_by_one_over_their_speed() -> None:
    model = CoolingModel(FROM_60)
    assert model.temperature(CPU, {FRONT: 40, REAR: 40}) == pytest.approx(69)
    assert model.temperature(CPU, {FRONT: 100, REAR: 25}) == pytest.approx(69)
    assert model.effect(FRONT, CPU, 25).degrees == pytest.approx(9)
    for one in FROM_60:
        assert model.under_load(("cpu",), CPU, one.percents) == pytest.approx(
            one.temperatures[CPU]
        )


def test_no_fan_makes_a_part_warmer_by_running_faster() -> None:
    """Such a difference is noise, or the room."""
    steps = [*FROM_60[:3], own(REAR, 60, 30, 63)]
    model = CoolingModel(steps)
    assert 0 <= model.effect(REAR, CPU, 25).degrees < 0.5
    assert model.effect(FRONT, CPU, 25).degrees > 5


def test_a_later_part_of_the_test_has_its_own_room_and_its_own_shared_speed() -> None:
    later = [together(100, 65, 1), together(80, 66.5, 1), own(REAR, 80, 40, 70.25, 1)]
    model = CoolingModel([*FROM_60[:3], *later])
    assert model.effect(FRONT, CPU, 25).degrees == pytest.approx(9, abs=0.5)
    assert model.effect(REAR, CPU, 25).degrees == pytest.approx(9, abs=0.5)
    both = {FRONT: 40.0, REAR: 40.0}
    assert model.temperature(CPU, both) == pytest.approx(65 + 9, abs=0.5)


def test_a_speed_that_got_too_warm_counts_as_at_least_so_warm() -> None:
    at = {FRONT: 60.0, REAR: 30.0}
    left = LeftOutStep(("cpu",), REAR, 40, "too-warm", CPU, at, reached_c=74)
    steps = [*FROM_60[:3], own(REAR, 60, 45, 65)]
    without, model = CoolingModel(steps), CoolingModel(steps, [left])
    assert without.temperature(CPU, {FRONT: 60, REAR: 31}) < 70
    assert model.temperature(CPU, {FRONT: 60, REAR: 31}) > 71
    # It says nothing about this fan alone with the others at 100%.
    assert model.slowest_safe(REAR) == 0


def test_a_fan_is_only_known_by_a_step_of_its_own() -> None:
    model = CoolingModel(FROM_60[:3])
    assert model.knows(FRONT, ("cpu",))
    assert not model.knows(REAR, ("cpu",)), "it only ran slower with the others"


def test_a_load_without_a_shared_speed_is_estimated_as_before() -> None:
    gpu = [
        step(p, 100, {CPU: 50 + warmer}, loads=("gpu",))
        for p, warmer in ((40, 6), (100, 0))
    ]
    alone, model = CoolingModel(gpu), CoolingModel([*FROM_60, *gpu])
    for front in (25, 40, 70, 100):
        speeds = {FRONT: float(front), REAR: 100.0}
        assert model.under_load(("gpu",), CPU, speeds) == pytest.approx(
            alone.under_load(("gpu",), CPU, speeds)
        )


def test_what_is_noticeable_comes_from_how_steady_the_test_was() -> None:
    nothing_repeated = CoolingModel(ONE_AT_A_TIME)
    assert nothing_repeated.noticeable_c(CPU) == pytest.approx(1)

    def repeated(difference: float) -> CoolingModel:
        again = [step(50, 50, {CPU: 70 + d}) for d in (difference, -difference) * 3]
        return CoolingModel([*ONE_AT_A_TIME, *again])

    assert repeated(0.1).noticeable_c(CPU) < 0.8
    assert repeated(2).noticeable_c(CPU) > 2


def test_a_warmer_room_later_in_the_test_is_no_noise() -> None:
    later = [replace(s, temperatures={CPU: 73.0}, part=1) for s in ONE_AT_A_TIME[:1]]
    model = CoolingModel([*ONE_AT_A_TIME, *later * 4])
    assert model.noticeable_c(CPU) < 1


def test_slower_speeds_are_searched_with_the_warmest_round_of_a_check() -> None:
    model = CoolingModel(ONE_AT_A_TIME)
    both = {FRONT: 25.0, REAR: 25.0}
    estimated = model.temperature(CPU, both)

    def round_of(percent: float, degrees: float) -> CoolingStep:
        speeds = {FRONT: percent, REAR: percent}
        return step(percent, percent, {CPU: model.temperature(CPU, speeds) + degrees})

    # 40 and 60% slower in sum, so 0.05 degrees for each percent count and not 0.02.
    checks = [round_of(80, 2), round_of(70, 1.2)]
    found = model.no_cooler_than(checks).temperature(CPU, both)
    assert found == pytest.approx(estimated + 150 * 0.05)
    cooler = model.no_cooler_than([round_of(80, -2)])
    assert cooler.temperature(CPU, both) == pytest.approx(estimated)


def test_fans_that_each_do_too_little_can_matter_together() -> None:
    def warmer(per_fan: float) -> CoolingModel:
        slow = [
            step(40, 100, {CPU: 70 + per_fan}),
            step(100, 40, {CPU: 70 + per_fan}),
        ]
        return CoolingModel([step(100, 100, {CPU: 70}), *slow])

    slowest = {FRONT: 40.0, REAR: 40.0}
    for degrees, together in ((0.8, True), (0.6, False)):
        model = warmer(degrees)
        assert not model.effect(FRONT, CPU, 40).matters
        assert model.matter_together(CPU, slowest) is together
