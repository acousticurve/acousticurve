from pathlib import Path

import numpy as np
import pytest
from synth import RATE

from acousticurve.audio.calibration import estimated_dba_offset, load_calibration
from acousticurve.dsp.loudness import measure_loudness

MADE_UP = """"Sens Factor =-1.50dB, SERNO: 0000000"
20.0\t-3.0
1000.0\t3.0
20000.0\t6.0
"""


@pytest.fixture
def path(tmp_path: Path) -> Path:
    path = tmp_path / "mic.txt"
    path.write_text(MADE_UP, encoding="utf-8")
    return path


def test_reads_the_table(path: Path) -> None:
    calibration = load_calibration(path)
    assert calibration.sensitivity_db == -1.5
    wanted = np.array([10.0, 20.0, 1000.0, 20000.0, 24000.0])
    assert calibration.correction_db(wanted).tolist() == [-3, -3, 3, 6, 6]


def test_corrects_a_tone(path: Path) -> None:
    tone = 0.1 * np.sin(2 * np.pi * 1000 * np.arange(8 * RATE) / RATE)
    plain = measure_loudness(tone, RATE)
    corrected = measure_loudness(tone, RATE, load_calibration(path).correction_db)
    assert plain.level_db - corrected.level_db == pytest.approx(3, abs=0.1)


def test_file_without_sensitivity(tmp_path: Path) -> None:
    path = tmp_path / "plain.txt"
    path.write_text("* comment\n20 0\n20000 1\n", encoding="utf-8")
    assert load_calibration(path).sensitivity_db is None


def test_other_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "letter.txt"
    path.write_text("Dear reader,\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"letter\.txt"):
        load_calibration(path)


def test_offset_only_for_a_umik_1_at_full_volume(path: Path) -> None:
    calibration = load_calibration(path)
    umik = "Microphone (Umik-1  Gain: 18dB)"
    assert estimated_dba_offset(
        umik, calibration, volume_confirmed=True
    ) == pytest.approx(101.5)
    assert estimated_dba_offset(umik, calibration, volume_confirmed=False) is None
    other_gain = "Microphone (Umik-1  Gain: 12dB)"
    assert estimated_dba_offset(other_gain, calibration, volume_confirmed=True) is None
    assert estimated_dba_offset(umik, None, volume_confirmed=True) is None
    assert estimated_dba_offset("Headset", calibration, volume_confirmed=True) is None
