import numpy as np
import pytest
from synth import RATE

from acousticurve.dsp.spectrum import compute_spectrum


def test_sine_peaks_at_its_frequency() -> None:
    s = compute_spectrum(
        0.1 * np.sin(2 * np.pi * 440 * np.arange(8 * RATE) / RATE), RATE
    )
    assert abs(s.freqs[np.argmax(s.excess_db)] - 440) < 1.5


def test_short_recording_is_refused() -> None:
    with pytest.raises(ValueError, match="shorter than 2 seconds"):
        compute_spectrum(np.zeros(RATE), RATE)


def test_silence_is_finite() -> None:
    s = compute_spectrum(np.zeros(8 * RATE), RATE)
    assert np.isfinite(s.level_db).all() and np.isfinite(s.excess_db).all()


def test_correction_is_subtracted() -> None:
    x = np.random.default_rng(0).normal(size=8 * RATE)
    plain, corrected = (
        compute_spectrum(x, RATE),
        compute_spectrum(x, RATE, lambda f: np.full_like(f, 3.0)),
    )
    assert plain.level_db - corrected.level_db == pytest.approx(3.0)
