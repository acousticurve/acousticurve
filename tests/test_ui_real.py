import re
import sys
from pathlib import Path

import pytest
from fake_sounddevice import FakeSoundDevice

from acousticurve.audio.devices import InputDevice
from acousticurve.dsp.arrays import Floats
from acousticurve.fancontrol import link as link_module
from acousticurve.fancontrol.model import FanControlError
from acousticurve.measure.model import SoundTestResult
from acousticurve.profile.store import Profile, load_profile
from acousticurve.ui.real import real_services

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


def test_saves_each_result_on_its_own(tmp_path: Path) -> None:
    save = real_services(tmp_path).save_profile
    profile = Profile("Desk Mic", "desk", "shared", None, [])
    first, second = (save(SoundTestResult(profile, {})) for _ in range(2))
    assert first != second
    assert re.fullmatch(r"sound-test-\d{4}-\d\d-\d\d-\d{4}(-\d+)?\.json", first.name)
    assert load_profile(second) == profile


def test_settings_are_in_the_data_folder(tmp_path: Path) -> None:
    assert real_services(tmp_path).settings_path == tmp_path / "settings.json"
