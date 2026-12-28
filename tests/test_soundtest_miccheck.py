import numpy as np
import pytest
from scipy.signal import resample_poly
from synth import RATE, fan_audio

from acousticurve.dsp.arrays import Floats
from acousticurve.measure.miccheck import (
    MicrophoneFaults,
    cutoff_text,
    fades_text,
    find_faults,
    hardly_heard_text,
)
from acousticurve.measure.placement import judge_place

ROOM: Floats = fan_audio(375, seed=1)
"""Not silent: some other fan turns."""
FULL: Floats = fan_audio(1500, seed=2)
RMS_FULL = float(np.std(FULL))


def faults(room: Floats, full: Floats) -> MicrophoneFaults:
    return find_faults(room, full, RATE)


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


def test_a_good_microphone_has_no_faults() -> None:
    assert faults(ROOM, FULL) == MicrophoneFaults(
        silent=False, goes_silent=False, clipped=False, fades=False, cutoff_hz=None
    )


@pytest.mark.parametrize("volume", [0, 1e-6])
def test_a_muted_microphone_is_silent(volume: float) -> None:
    assert faults(ROOM * volume, FULL * volume).silent


def test_a_noise_gate_goes_silent() -> None:
    silence = np.zeros_like(ROOM)
    for room, full in ((silence, FULL), (ROOM, silence)):
        found = faults(room, full)
        assert found.goes_silent and not found.silent


def test_a_room_that_gets_quieter_is_no_fault_of_the_microphone() -> None:
    assert not faults(remove_noise(ROOM, 6), FULL).fades


@pytest.mark.parametrize("depth_db", [6, 20])
def test_noise_removal_is_noticed(depth_db: float) -> None:
    assert faults(remove_noise(ROOM, depth_db), remove_noise(FULL, depth_db)).fades
    assert "microphone's software" in fades_text("webcam")


def test_slow_automatic_gain_is_noticed() -> None:
    assert faults(ROOM, level_volume(FULL, target=RMS_FULL / 10, seconds=4)).fades


def test_after_fast_automatic_gain_the_fans_do_not_stand_out() -> None:
    room, full = (level_volume(x, target=1e-2, seconds=0.2) for x in (ROOM, FULL))
    assert not judge_place(room, full, RATE).can_go_on
    assert "automatic gain" in hardly_heard_text("webcam")


def test_a_cough_is_not_taken_for_fading() -> None:
    cough = FULL.copy()
    cough[: RATE // 2] *= 10
    assert not faults(ROOM, cough).fades


@pytest.mark.parametrize(("rate", "khz"), [(8000, 4), (16000, 8)])
def test_narrow_bandwidth_is_noticed(rate: int, khz: int) -> None:
    cutoff_hz = faults(band_limited(ROOM, rate), band_limited(FULL, rate)).cutoff_hz
    assert cutoff_hz is not None
    text = cutoff_text(cutoff_hz, "bluetooth")
    assert f"above about {khz} kHz" in text
    assert "webcam" in text and "wired" in text


def test_low_sample_rate_is_narrow_too() -> None:
    room, full = (resample_poly(x, 1, 3) for x in (ROOM, FULL))
    assert find_faults(room, full, 16000).cutoff_hz == 8000


def test_clipping_is_noticed() -> None:
    assert faults(ROOM, np.clip(FULL / RMS_FULL / 2, -1, 1)).clipped


def test_clipping_all_the_time_hides_the_fans() -> None:
    room, full = (np.clip(x * 5000, -1, 1) for x in (ROOM, FULL))
    place = judge_place(room, full, RATE)
    assert place.findings[0] == "too loud" and not place.can_go_on


def test_headset_is_to_lie_near_the_pc() -> None:
    for kind in ("headset", "bluetooth"):
        text = hardly_heard_text(kind)
        assert "next to the PC" in text and "Take the headset off" in text
    assert "Take the headset off" not in hardly_heard_text("webcam")


def test_measurement_microphone_has_no_makers_app() -> None:
    assert "app" not in hardly_heard_text("measurement")
