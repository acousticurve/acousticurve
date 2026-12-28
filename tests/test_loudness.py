import numpy as np
import pytest
from synth import RATE, fan_audio

from acousticurve.dsp.loudness import above_background, is_steady, measure_loudness
from acousticurve.dsp.thresholds import Thresholds


def test_doubling_amplitude_adds_6_db() -> None:
    x = fan_audio(1000, seed=1)
    assert measure_loudness(2 * x, RATE).level_db - measure_loudness(
        x, RATE
    ).level_db == pytest.approx(6.02, abs=0.01)


def test_clicks_barely_change_loudness() -> None:
    a, b = (
        measure_loudness(fan_audio(1000, seed=1, clicks=c), RATE) for c in (False, True)
    )
    assert abs(a.level_db - b.level_db) < 0.5


def test_noise_burst_makes_it_unsteady() -> None:
    x = fan_audio(600, seed=1)
    assert is_steady(measure_loudness(x, RATE), Thresholds())
    x[: 3 * RATE] *= 10
    assert not is_steady(measure_loudness(x, RATE), Thresholds())


def test_silence_is_reported_not_measured() -> None:
    m = measure_loudness(np.zeros(8 * RATE), RATE)
    assert m.silent and np.isfinite(m.level_db) and not is_steady(m, Thresholds())


def test_correction_is_subtracted() -> None:
    x = fan_audio(1000, seed=1)
    plain, corrected = (
        measure_loudness(x, RATE),
        measure_loudness(x, RATE, lambda f: np.full_like(f, 3.0)),
    )
    assert plain.level_db - corrected.level_db == pytest.approx(3.0)


def test_background_subtraction() -> None:
    assert above_background(-60.0, -70.0, Thresholds()) == (
        pytest.approx(-60.46, abs=0.01),
        False,
    )
    assert above_background(-68.0, -70.0, Thresholds()) == (-68.0, True)
