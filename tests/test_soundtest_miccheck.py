import re

import numpy as np
import pytest
from scipy.signal import resample_poly
from synth import RATE, fan_audio

from acousticurve.dsp.arrays import Floats
from acousticurve.measure.miccheck import MicrophoneCheck, check_microphone
from acousticurve.measure.model import MicrophoneKind

ROOM: Floats = fan_audio(375, seed=1)
"""Not silent: some other fan turns."""
FULL: Floats = fan_audio(1500, seed=2)
RMS_FULL = float(np.std(FULL))


def check(
    room: Floats, full: Floats, kind: MicrophoneKind = "webcam"
) -> MicrophoneCheck:
    return check_microphone(room, full, RATE, kind)


def stopped_by(result: MicrophoneCheck) -> str:
    assert not result.usable
    (warning,) = result.warnings
    return warning


def noted(result: MicrophoneCheck) -> str:
    assert result.usable
    (warning,) = result.warnings
    return warning


def level_volume(samples: Floats, target: float, seconds: float) -> Floats:
    """Automatic gain: the volume drifts to where the sound has the target strength."""
    size = RATE // 100
    blocks = samples[: len(samples) // size * size].reshape(-1, size).copy()
    gain = 1.0
    for block in blocks:
        wanted = target / np.sqrt(np.mean(block**2))
        gain *= (wanted / gain) ** (0.01 / seconds)
        block *= gain
    return blocks.reshape(-1)


def remove_noise(samples: Floats, depth_db: float) -> Floats:
    """Steady noise is let through for a second, then fades within two."""
    seconds = np.arange(len(samples)) / RATE
    return samples * 10 ** (-depth_db * np.clip((seconds - 1) / 2, 0, 1) / 20)


def band_limited(samples: Floats, rate: int) -> Floats:
    """As from a headset that sends its sound at a lower sample rate."""
    down = RATE // rate
    low: Floats = resample_poly(resample_poly(samples, 1, down), down, 1)
    return low + np.random.default_rng(3).normal(size=len(low)) * 1e-5


def test_good_microphone_has_no_warnings() -> None:
    assert check(ROOM, FULL) == MicrophoneCheck((), usable=True)


def test_muted_microphone_stops_the_test() -> None:
    silence = np.zeros_like(ROOM)
    assert "no sound" in stopped_by(check(silence, silence))


def test_almost_silent_microphone_stops_the_test() -> None:
    assert "no sound" in stopped_by(check(ROOM * 1e-6, FULL * 1e-6))


def test_noise_gate_stops_the_test() -> None:
    text = stopped_by(check(np.zeros_like(ROOM), FULL))
    assert "goes silent when there is little to hear" in text
    assert "noise removal" in text


def test_a_microphone_that_goes_silent_at_full_speed_stops_the_test() -> None:
    assert "sound is steady" in stopped_by(check(ROOM, np.zeros_like(ROOM)))


def test_fans_that_are_not_heard_stop_the_test() -> None:
    noise = fan_audio(2, seed=5)
    text = stopped_by(check(ROOM, ROOM + 0.1 * noise))
    assert "quieter than your room" in text
    levels = re.findall(r"(?:off|speed): (-\d+\.\d) dB", text)
    assert len(levels) == 2 and abs(float(levels[0]) - float(levels[1])) < 3
    assert "At least 3 dB more" in text


def test_a_room_that_gets_quieter_is_no_fault_of_the_microphone() -> None:
    assert check(remove_noise(ROOM, 6), FULL).warnings == ()


@pytest.mark.parametrize("depth_db", [6, 20])
def test_noise_removal_is_noticed(depth_db: float) -> None:
    result = check(remove_noise(ROOM, depth_db), remove_noise(FULL, depth_db))
    assert "fade" in noted(result) and "maker's app" in noted(result)


def test_slow_automatic_gain_is_noticed() -> None:
    result = check(ROOM, level_volume(FULL, target=RMS_FULL / 10, seconds=4))
    assert "fade" in noted(result)


def test_fast_automatic_gain_stops_the_test() -> None:
    room, full = (level_volume(x, target=1e-2, seconds=0.2) for x in (ROOM, FULL))
    text = stopped_by(check(room, full))
    assert "automatic volume" in text


def test_a_cough_is_not_taken_for_fading() -> None:
    cough = FULL.copy()
    cough[: RATE // 2] *= 10
    assert check(ROOM, cough).warnings == ()


@pytest.mark.parametrize(("rate", "khz"), [(8000, 4), (16000, 8)])
def test_narrow_bandwidth_is_noticed(rate: int, khz: int) -> None:
    result = check(band_limited(ROOM, rate), band_limited(FULL, rate), "bluetooth")
    assert f"above about {khz} kHz" in noted(result)
    assert "webcam" in noted(result) and "cable" in noted(result)


def test_low_sample_rate_is_narrow_too() -> None:
    room, full = (resample_poly(x, 1, 3) for x in (ROOM, FULL))
    result = check_microphone(room, full, 16000, "headset")
    assert "above about 8 kHz" in noted(result)


def test_clipping_is_noticed() -> None:
    result = check(ROOM, np.clip(FULL / RMS_FULL / 2, -1, 1))
    assert "too loud" in noted(result)


def test_clipping_all_the_time_stops_the_test() -> None:
    room, full = (np.clip(x * 5000, -1, 1) for x in (ROOM, FULL))
    assert "too loud" in stopped_by(check(room, full))


def test_headset_is_to_lie_near_the_pc() -> None:
    for kind in ("headset", "bluetooth"):
        text = stopped_by(check(ROOM, ROOM, kind))
        assert "next to the PC" in text and "wear" in text
    assert "wear" not in stopped_by(check(ROOM, ROOM, "webcam"))


def test_measurement_microphone_has_no_makers_app() -> None:
    assert "app" not in stopped_by(check(ROOM, ROOM, "measurement"))
