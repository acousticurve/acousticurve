import pytest

from acousticurve.advice import header_advice
from acousticurve.analysis import FanResult, StepResult
from acousticurve.dsp.pulsing import Pulse
from acousticurve.dsp.tones import Series
from acousticurve.fancontrol.model import UnusedHeader

FREE = UnusedHeader("/chip/control/2", "System Fan #2")
ALSO_FREE = UnusedHeader("/chip/control/3", "System Fan #3")
PULSE = Pulse(150, 2, 12)


def fan(*, pulsing: int = 0, orders: tuple[float, ...] = (9,)) -> FanResult:
    steps = [
        StepResult(p, p * 15, -60, 1, False, True, [], [PULSE] if i < pulsing else [])
        for i, p in enumerate((40, 50, 60, 70))
    ]
    series = [Series(order, 4) for order in orders]
    return FanResult("Exhaust", "/chip/control/4", steps, series, [], [], [], [])


def test_pulsing_fans_can_move_to_a_free_header() -> None:
    (advice,) = header_advice(fan(pulsing=2), [FREE])
    assert "Exhaust" in advice and "System Fan #2" in advice
    assert "looks unused" in advice and "check" in advice.lower()


def test_names_every_free_header() -> None:
    (advice,) = header_advice(fan(pulsing=2), [FREE, ALSO_FREE])
    assert "System Fan #2 and System Fan #3 look unused" in advice


def test_without_a_free_header_no_move_is_suggested() -> None:
    (advice,) = header_advice(fan(pulsing=2), [])
    assert "pulse" in advice and "move" not in advice.lower()


@pytest.mark.parametrize("quiet", [fan(), fan(pulsing=1), fan(orders=(9, 18))])
def test_nothing_to_advise(quiet: FanResult) -> None:
    assert header_advice(quiet, [FREE]) == []
