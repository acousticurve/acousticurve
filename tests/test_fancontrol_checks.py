from collections.abc import Callable

import pytest

from acousticurve.fancontrol.checks import FrozenProcessor
from acousticurve.fancontrol.model import Temperature
from acousticurve.fancontrol.rpc import Sensor

CPU = "/intelcpu/0/temperature/4"
CORE = "/intelcpu/0/temperature/0"
POWER = "/intelcpu/0/power/0"
USAGE = "/intelcpu/0/load/0"

type Course = Callable[[int], float]
"""What a sensor shows, by the second."""

type Signs = dict[str, Course]


def noticed_after(
    cpu: Course,
    long_test: bool = False,
    /,
    *,
    core: Course = lambda s: 45.0,
    power: Course | None = None,
    usage: Course | None = None,
) -> int | None:
    """Seconds until the test would end, or None within ten minutes."""
    guard = Temperature(CPU, "Some CPU Package", 90)
    check = FrozenProcessor([guard], 0.0, {CPU: 90} if long_test else {})
    for second in range(600):
        sensors = [
            Sensor(CPU, "Temperature", "CPU Package", "Some CPU", cpu(second)),
            Sensor(CORE, "Temperature", "Core Max", "Some CPU", core(second)),
            Sensor("/lpc/x/temperature/1", "Temperature", "Board", "", 30 + second / 9),
        ]
        if power is not None:
            sensors.append(Sensor(POWER, "Power", "CPU Package", "", power(second)))
        if usage is not None:
            sensors.append(
                Sensor(USAGE, "UsagePercent", "CPU Total", "", usage(second))
            )
        shown = {s.identifier: s for s in sensors}
        for look in (second, second + 0.5):  # the test looks as well as the watch
            if check.look(shown, look) is not None:
                return second
    return None


def stands_still(second: int) -> float:
    return 45.0


def after(start: int, before: float, then: float) -> Course:
    return lambda second: then if second >= start else before


@pytest.mark.parametrize(
    "signs",
    [
        {"power": after(100, 20, 60)},
        {"usage": after(100, 3, 50)},
        {"core": after(100, 45, 62)},
    ],
    ids=["power", "usage", "another sensor"],
)
def test_a_frozen_processor_is_noticed_once_it_should_get_warmer(
    signs: Signs,
) -> None:
    seconds = noticed_after(stands_still, **signs)
    assert seconds is not None and 100 < seconds < 115


def test_a_busy_minute_is_waited_for() -> None:
    seconds = noticed_after(stands_still, power=after(20, 20, 60))
    assert seconds is not None and 55 <= seconds <= 65


def spikes(low: float, high: float) -> Course:
    """For a few seconds, twice a minute."""
    return lambda second: high if second % 30 < 4 else low


def test_whole_degrees_that_stand_still_on_an_idle_pc_are_fine() -> None:
    assert noticed_after(stands_still) is None
    assert (
        noticed_after(
            stands_still,
            core=lambda s: 44.0 + s % 3,
            power=spikes(18, 60),
            usage=spikes(2, 60),
        )
        is None
    )


def test_a_reading_of_nothing_is_no_sign() -> None:
    glitch = after(3, 0, 40)
    assert noticed_after(stands_still, power=glitch, usage=glitch) is None


def test_a_processor_that_gets_warmer_is_fine() -> None:
    """The chip follows its power within seconds, and its cooler within minutes."""

    def warmer(second: int) -> float:
        return 45.0 if second < 100 else 46.0 + (second - 100) // 20

    assert noticed_after(warmer, power=after(100, 20, 60)) is None


def test_a_processor_at_work_all_the_time_is_fine() -> None:
    """It may be cooled to one whole degree."""
    assert (
        noticed_after(stands_still, power=lambda s: 80.0, usage=lambda s: 90.0) is None
    )


def around(percent: float) -> Course:
    return lambda second: percent + second % 3


FASTER_FAN: Signs = {"power": after(100, 120, 140), "usage": around(97)}
OTHER_CORE: Signs = {"core": after(100, 75, 82), "usage": around(20)}


@pytest.mark.parametrize("signs", [FASTER_FAN, OTHER_CORE], ids=["fan", "core"])
def test_a_hot_processor_can_keep_its_temperature_in_a_long_test(
    signs: Signs,
) -> None:
    """One that is held at its highest temperature uses more power when a fan gets
    faster. And one core can get warmer while the whole stays at the same degree."""

    def hot(second: int) -> float:
        return 75.0

    assert noticed_after(hot, True, **signs) is None
    seconds = noticed_after(hot, **signs)
    assert seconds is not None, "the sound test runs no load, so there it is a sign"


@pytest.mark.parametrize("signs", [FASTER_FAN, OTHER_CORE], ids=["fan", "core"])
def test_a_cool_processor_that_keeps_its_temperature_is_frozen(
    signs: Signs,
) -> None:
    """Nothing holds it there."""
    assert noticed_after(lambda s: 74.0, True, **signs) is not None


@pytest.mark.parametrize("long_test", [True, False])
def test_two_busy_threads_of_many_show_a_frozen_processor(long_test: bool) -> None:
    """They are only 6% of the usage of 32 threads."""
    seconds = noticed_after(
        stands_still,
        long_test,
        power=after(100, 40, 85),
        core=after(100, 45, 70),
        usage=after(100, 2, 8),
    )
    assert seconds is not None and 100 < seconds < 115


def test_more_usage_shows_a_hot_frozen_processor_in_a_long_test() -> None:
    seconds = noticed_after(
        lambda s: 80.0,
        True,
        power=after(100, 20, 60),
        usage=after(100, 3, 18),
    )
    assert seconds is not None and 100 < seconds < 115
