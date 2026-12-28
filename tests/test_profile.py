import json
from pathlib import Path

import numpy as np
import pytest

from acousticurve.analysis import FanResult, StepResult
from acousticurve.dsp.badspeeds import BadRange, FixedTone
from acousticurve.dsp.pulsing import Pulse
from acousticurve.dsp.spectrum import Spectrum
from acousticurve.dsp.tones import Series, Tone
from acousticurve.profile.store import Profile, load_profile, save_profile

FAN = FanResult(
    name="Exhaust",
    identifier="/lpc/it87952e/control/2",
    steps=[
        StepResult(
            45,
            700,
            -60.5,
            1.5,
            False,
            True,
            [Tone(105.2, -70, 12.5)],
            [Pulse(105, 2, 9)],
        ),
        StepResult(50, None, -58, 9, True, False, [], []),
    ],
    series=[Series(9.02, 14)],
    bad=[BadRange(45, 50, 700, None)],
    fixed=[FixedTone(700, (0, 1), False)],
    unavoidable=[FixedTone(440, (0,), True)],
    notes=["The recording at 50 % was unsteady"],
)
PROFILE = Profile("Desktop Microphone", "webcam", "exclusive", None, [FAN])
SPECTRA = {"Exhaust/45": Spectrum(np.arange(3.0), np.array([-90.0, -80.0, -85.0]))}


def test_profile_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    save_profile(PROFILE, SPECTRA, path)
    assert load_profile(path) == PROFILE


def test_only_spectra_are_kept(tmp_path: Path) -> None:
    save_profile(PROFILE, SPECTRA, tmp_path / "result.json")
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["result.json", "result.spectra.npz"]
    with np.load(tmp_path / "result.spectra.npz") as saved:
        assert sorted(saved.files) == ["Exhaust/45/freqs", "Exhaust/45/level_db"]


def test_other_version_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    path.write_text(json.dumps({"format_version": 2}), encoding="utf-8")
    with pytest.raises(ValueError, match="version 2"):
        load_profile(path)


def test_damaged_profile_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    path.write_text('{"format_version": 1, "fans": 3}', encoding="utf-8")
    with pytest.raises(ValueError, match=r"result\.json"):
        load_profile(path)
