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


def noticed_after(
    cpu: Course,
    *,
    core: Course = lambda s: 45.0,
    power: Course | None = None,
    usage: Course | None = None,
) -> int | None:
    """Seconds until the test would end, or None within ten minutes."""
    check = FrozenProcessor([Temperature(CPU, "Some CPU Package", 90)], 0.0)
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
    signs: dict[str, Course],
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


def test_a_faster_fan_lets_a_capped_processor_use_more_power() -> None:
    """It is held at its highest temperature, so only its power can rise."""
    assert (
        noticed_after(
            stands_still, power=after(100, 120, 140), usage=lambda s: 98.0 + s % 3
        )
        is None
    )


def test_one_core_may_get_warmer_than_a_processor_in_whole_degrees() -> None:
    assert (
        noticed_after(
            stands_still, core=after(100, 45, 52), usage=lambda s: 20.0 + s % 5
        )
        is None
    )


def test_power_and_a_little_more_usage_show_a_frozen_processor() -> None:
    seconds = noticed_after(
        stands_still, power=after(100, 20, 60), usage=after(100, 3, 18)
    )
    assert seconds is not None and 100 < seconds < 115
