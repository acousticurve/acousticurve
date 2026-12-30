import numpy as np
import pytest
from synth import RATE, fan_audio

from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.audible import critical_band_hz, swell_db
from acousticurve.dsp.pulsing import find_pulse, find_swelling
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


def two_tones(
    apart_hz: float, weaker_db: float, *, seed: int = 1, noise: float = 2e-2
) -> Floats:
    """At 180 Hz, as two fans that run together sound."""
    time = np.arange(11 * RATE) / RATE
    rng = np.random.default_rng(seed)
    first, second = rng.uniform(0, 6, 2)
    sound: Floats = noise * rng.normal(size=len(time))
    sound += 2e-3 * np.sin(2 * np.pi * 180 * time + first)
    other = 2e-3 * 10 ** (-weaker_db / 20)
    sound += other * np.sin(2 * np.pi * (180 + apart_hz) * time + second)
    return sound


@pytest.mark.parametrize("apart_hz", [0.8, 2.5, 7.0])
@pytest.mark.parametrize("weaker_db", [6, 12])
def test_a_swelling_that_is_looked_for_is_found(
    apart_hz: float, weaker_db: float
) -> None:
    sound = two_tones(apart_hz, weaker_db)
    middle = 180 + apart_hz / 2
    found = find_swelling(sound, RATE, middle, apart_hz - 1, apart_hz + 1)
    assert found is not None
    assert found.rate_hz == pytest.approx(apart_hz, abs=0.1)
    tone, noise = 2e-3**2 / 2, 2e-2**2 / (RATE / 2) * critical_band_hz(180)
    depth_db = swell_db(tone, tone * 10 ** (-weaker_db / 10), noise)
    assert found.depth_db == pytest.approx(depth_db, rel=0.25)
    assert found.regular > 12 and found.audible


def test_one_tone_in_noise_does_not_swell_regularly() -> None:
    regular = [
        found.regular
        for seed in range(40)
        for rate in (1.0, 2.5, 5.0)
        if (
            found := find_swelling(
                two_tones(3, 200, seed=seed), RATE, 180, rate - 1, rate + 1
            )
        )
    ]
    assert len(regular) == 120
    assert sum(value > 6 for value in regular) <= 0.05 * 120


def test_tones_that_the_noise_hides_are_not_audible() -> None:
    for noise, audible in ((2e-2, True), (4e-2, False)):
        found = find_swelling(two_tones(2.5, 0, noise=noise), RATE, 181, 1.5, 3.5)
        assert found is not None and found.audible is audible


def test_silence_has_no_swelling() -> None:
    assert find_swelling(np.zeros(8 * RATE), RATE, 180, 1, 3) is None
