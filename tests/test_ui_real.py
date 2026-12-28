import os
import sys
from pathlib import Path

import numpy as np
import pytest
from fake_sounddevice import FakeSoundDevice

from acousticurve.audio.devices import InputDevice
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.spectrum import Spectrum
from acousticurve.fancontrol import link as link_module
from acousticurve.fancontrol.model import FanControlError
from acousticurve.measure.model import SoundTestResult
from acousticurve.profile.store import Profile, load_profile, save_profile
from acousticurve.ui.real import open_window, real_services

MIC = InputDevice(23, "Desk Mic", 1, 48000)


def test_microphone_runs_when_opened(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeSoundDevice({(False, 48000, 1)})
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    blocks: list[Floats] = []
    services = real_services(tmp_path)
    microphone = services.open_microphone(MIC, lambda block, _: blocks.append(block))
    assert (microphone.name, microphone.mode, microphone.rate) == (
        "Desk Mic",
        "shared",
        48000,
    )
    assert fake.streams[0].active
    microphone.stop()
    assert not fake.streams[0].active


def test_gives_fans_back_from_a_crash_before_connecting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, Path]] = []

    def recover(folder: Path) -> bool:
        calls.append(("recover", folder))
        return False

    def connect(folder: Path) -> link_module.FanControlLink:
        calls.append(("connect", folder))
        raise FanControlError("not running")

    monkeypatch.setattr(link_module, "recover", recover)
    monkeypatch.setattr(link_module, "connect", connect)
    with pytest.raises(FanControlError):
        real_services(tmp_path).connect()
    assert [name for name, _ in calls] == ["recover", "connect"]
    assert calls[0][1] == calls[1][1] and tmp_path in calls[0][1].parents


def result(measured: str | None, microphone: str = "Desk Mic") -> SoundTestResult:
    profile = Profile(microphone, "desk", "shared", None, [], measured=measured)
    spectrum = Spectrum(np.arange(3.0), np.array([-90.0, -80.0, -85.0]))
    return SoundTestResult(profile, {"room": spectrum})


def test_saves_each_result_under_its_day(tmp_path: Path) -> None:
    services = real_services(tmp_path)
    december = result("2026-12-28T14:32")
    first, second = (services.save_profile(december, None) for _ in range(2))
    assert first.name == "Results 28 December.json"
    assert second.name == "Results 28 December (2).json"
    assert load_profile(second) == december.profile
    longer = result("2026-12-28T14:32", "Other")
    assert services.save_profile(longer, first) == first
    assert load_profile(first) == longer.profile


def test_opens_the_newest_result_that_can_be_read(tmp_path: Path) -> None:
    services = real_services(tmp_path)
    assert services.load_latest() is None
    newest = result("2027-01-02T09:00")
    services.save_profile(result("2026-12-28T14:32"), None)
    path = services.save_profile(newest, None)
    older = tmp_path / "sound-test-2026-12-01-0900.json"
    save_profile(result(None).profile, {}, older)
    os.utime(older, (0, 0))
    (tmp_path / "Results 3 January.json").write_text("{", encoding="utf-8")
    latest = services.load_latest()
    assert latest is not None
    assert latest.path == path
    assert latest.result.profile == newest.profile
    assert latest.result.spectra["room"].level_db.tolist() == [-90, -80, -85]


def test_a_result_without_its_spectra_still_opens(tmp_path: Path) -> None:
    services = real_services(tmp_path)
    path = services.save_profile(result("2026-12-28T14:32"), None)
    path.with_suffix(".spectra.npz").write_bytes(b"PK")
    latest = services.load_latest()
    assert latest is not None and latest.result.spectra == {}


def test_a_second_copy_does_not_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("acousticurve.fancontrol.single.claim", lambda: False)

    def started() -> Path:
        raise AssertionError("it went on")

    monkeypatch.setattr("acousticurve.ui.real.data_folder", started)
    monkeypatch.setattr(sys, "platform", "linux")
    assert open_window() == 1
    assert "AcoustiCurve is already open." in capsys.readouterr().err


def test_settings_are_in_the_data_folder(tmp_path: Path) -> None:
    assert real_services(tmp_path).settings_path == tmp_path / "settings.json"
