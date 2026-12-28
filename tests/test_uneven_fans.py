"""Fans whose speed is not proportional to the percent, with and without a hum."""

import pytest
from uneven_fans import ALL, SHAPES, analyse_uneven, floor

from acousticurve.analysis import FanResult
from acousticurve.ui.results import judge


def humming(result: FanResult) -> list[tuple[float, float]]:
    """At every speed counts too."""
    assert result.unavoidable == []
    return [(b.low_percent, b.high_percent) for b in result.bad]


@pytest.mark.parametrize("name", ALL)
def test_a_hum_is_found_and_none_made_up(name: str) -> None:
    for signal in (True, False):
        plain = analyse_uneven(name, signal=signal)
        assert humming(plain) == [] and plain.followed
        hums = analyse_uneven(name, signal=signal, hums_at=(60,))
        assert humming(hums) == [(60, 60)]


@pytest.mark.parametrize("seed", [9, 13])
def test_no_hum_where_the_tones_of_two_fans_cross(seed: int) -> None:
    """At 60 % the third multiple of one is hidden by the second of the other."""
    plain = analyse_uneven("two unequal fans", signal=False, seed=seed)
    assert humming(plain) == []
    hums = analyse_uneven("two unequal fans", signal=False, hums_at=(60,), seed=seed)
    assert humming(hums) == [(60, 60)]


@pytest.mark.parametrize("signal", [True, False])
def test_a_hum_at_several_steps_of_one_speed(signal: bool) -> None:
    hums_at = tuple(float(p) for p in range(65, 101, 5))
    result = analyse_uneven("flat from 65 %", signal=signal, hums_at=hums_at)
    assert humming(result) == [(65, 100)]


@pytest.mark.parametrize("signal", [True, False])
def test_a_quiet_fan_never_hums_by_chance(signal: bool) -> None:
    """Its tones come out of the room one by one."""
    seed = 3
    plain = analyse_uneven("percent^1.3", signal=signal, seed=seed, gain=0.2)
    assert humming(plain) == []
    hums = analyse_uneven(
        "percent^1.3", signal=signal, hums_at=(60,), seed=seed, gain=0.2
    )
    assert humming(hums) == [(60, 60)]


@pytest.mark.parametrize("signal", [True, False])
def test_a_tone_that_only_comes_out_of_the_room_is_no_hum(signal: bool) -> None:
    """So quiet that it is heard at its top speed alone, which it has from 65 %."""
    result = analyse_uneven("flat from 65 %", signal=signal, seed=3, gain=0.05)
    assert humming(result) == []
    assert judge(result).verdict == "unknown"


@pytest.mark.parametrize("signal", [True, False])
@pytest.mark.parametrize("lowest", [85, 100])
def test_a_fan_that_hardly_changes_its_speed_is_not_judged(
    lowest: float, signal: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(SHAPES, "stubborn", floor(lowest))
    result = analyse_uneven("stubborn", signal=signal)
    assert humming(result) == []
    assert judge(result).verdict == "unknown"
