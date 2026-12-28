import numpy as np
import pytest
from synth import RATE, fan_audio

from acousticurve.dsp.pulsing import find_pulse
from acousticurve.dsp.thresholds import Thresholds

TH = Thresholds()


@pytest.mark.parametrize("rpm", [700, 1000, 1300, 1700])
@pytest.mark.parametrize("percent_faster", [0.5, 1, 2, 3])
def test_two_nearly_equal_fans_pulse(rpm: float, percent_faster: float) -> None:
    ratio = 1 + percent_faster / 100
    audio = fan_audio(rpm, seed=1, second_fan=True, second_ratio=ratio)
    blade_hz = rpm / 60 * 9
    pulse = find_pulse(audio, RATE, blade_hz, TH)
    assert pulse is not None
    assert pulse.rate_hz == pytest.approx(blade_hz * percent_faster / 100, abs=0.15)
    assert pulse.depth_db > 6


@pytest.mark.parametrize("rpm", [500, 1000, 1500])
@pytest.mark.parametrize("clicks", [False, True])
def test_one_fan_does_not_pulse(rpm: float, *, clicks: bool) -> None:
    audio = fan_audio(rpm, seed=2, clicks=clicks)
    assert find_pulse(audio, RATE, rpm / 60 * 9, TH) is None


def test_fans_far_apart_do_not_pulse() -> None:
    audio = fan_audio(1300, seed=3, second_fan=True, second_ratio=1.15)
    assert find_pulse(audio, RATE, 1300 / 60 * 9, TH) is None


def test_three_swells_are_too_few() -> None:
    audio = fan_audio(1000, seed=4, second_fan=True, second_ratio=1 + 0.375 / 150)
    assert find_pulse(audio, RATE, 150, TH) is None


def test_silence_does_not_pulse() -> None:
    assert find_pulse(np.zeros(8 * RATE), RATE, 150, TH) is None
