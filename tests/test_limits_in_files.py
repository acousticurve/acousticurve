"""The limits in a saved cooling test have to be ones that people can set."""

from dataclasses import replace

import pytest
from fake_fancontrol import DIMM, sensors
from fake_fancontrol import user_config as own_config
from test_cooling_to_curves import SOUNDS, measure

from acousticurve.curves.builder import build_plan
from acousticurve.curves.plan import CurveError
from acousticurve.fancontrol.guards import list_temperatures
from acousticurve.ui.cooling_limits import too_high


@pytest.mark.parametrize("limit", [90.0, 250.0])
def test_a_result_raises_no_limit_of_the_ram(limit: float) -> None:
    """The page allows 65 degrees."""
    found = list_temperatures(own_config(), sensors())
    assert too_high({DIMM: 65.0}, found, {}) == ((), ())
    assert too_high({DIMM: limit}, found, {}) != ((), ())


def test_a_result_raises_no_limit_of_the_board() -> None:
    """Where nobody knows a maximum, people can still set no more than 97 degrees."""
    board = replace(
        next(t for t in list_temperatures(own_config(), sensors())),
        identifier="/lpc/chip/0/temperature/3",
        name="VRM",
        own_name="VRM",
        maximum_c=None,
    )
    assert too_high({board.identifier: 97.0}, [board], {}) == ((), ())
    assert too_high({board.identifier: 250.0}, [board], {}) != ((), ())


@pytest.mark.parametrize("limit", [0.0, -5.0, 250.0])
def test_no_curves_for_a_limit_that_nobody_can_set(limit: float) -> None:
    measured = measure({"cpu": 80.0, "gpu": 80.0, "ram": 65.0})
    assert build_plan(SOUNDS, measured, {})
    wrong = replace(measured, limits={**measured.limits, "ram": limit})
    with pytest.raises(CurveError, match="damaged"):
        build_plan(SOUNDS, wrong, {})
