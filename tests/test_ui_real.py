import os
import platform
import sys
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pytest
from demo_states import until
from fake_sounddevice import FakeSoundDevice
from PySide6.QtGui import QGuiApplication

from acousticurve import updates
from acousticurve.audio.devices import InputDevice
from acousticurve.dsp.arrays import Floats
from acousticurve.dsp.spectrum import Spectrum
from acousticurve.fancontrol import link as link_module
from acousticurve.fancontrol.model import FanControlError, Told
from acousticurve.measure import graphics_load
from acousticurve.measure.model import SoundTestResult
from acousticurve.profile.store import Profile, load_profile, save_profile
from acousticurve.settings import Settings, save_settings
from acousticurve.ui.bridge import Bridge
from acousticurve.ui.demo import DemoPc, demo_services
from acousticurve.ui.real import open_window, real_services
from acousticurve.ui.services import Services
from acousticurve.ui.session import Session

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


def test_only_the_real_window_can_go_online(tmp_path: Path) -> None:
    assert real_services(tmp_path).look_for_update is updates.look_for_update
    assert demo_services(tmp_path).look_for_update is not updates.look_for_update


def test_gives_fans_back_from_a_crash_before_connecting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, Path]] = []

    def recover(folder: Path) -> bool:
        calls.append(("recover", folder))
        return False

    def connect(
        folder: Path, told: Told, only_nvidia: Callable[[], bool], recorder: object
    ) -> link_module.FanControlLink:
        assert recorder is not None
        assert told == Told("some/sensor", {"A CPU": 95})
        assert only_nvidia is graphics_load.has_only_an_nvidia_card
        calls.append(("connect", folder))
        raise FanControlError("not running")

    monkeypatch.setattr(link_module, "recover", recover)
    monkeypatch.setattr(link_module, "connect", connect)
    with pytest.raises(FanControlError):
        real_services(tmp_path).connect(Told("some/sensor", {"A CPU": 95}))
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


def test_a_fault_in_the_window_does_not_hide_that_the_fans_are_not_back(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    pc = DemoPc(pace=0, gives_back=False)

    def services(folder: Path) -> Services:
        return demo_services(folder, pc=pc)

    def broken_window(session: Session, folder: Path) -> int:
        session.start()
        until(session, lambda: session.microphone_page().state == "off")
        until(session, lambda: session.fans_page().fans != ())
        session.answer_water("no")
        session.start_microphone()
        until(session, lambda: session.test_page().next.enabled)
        session.start_test()
        session.close()
        raise RuntimeError("No graphics")

    monkeypatch.setattr("acousticurve.fancontrol.single.claim", lambda: True)
    monkeypatch.setattr("acousticurve.ui.real.data_folder", lambda: tmp_path)
    monkeypatch.setattr("acousticurve.ui.real.real_services", services)
    monkeypatch.setattr("acousticurve.ui.window.show_pages", broken_window)
    monkeypatch.setattr(sys, "platform", "linux")
    assert open_window() == 1
    shown = capsys.readouterr().err
    assert "Your fans are still using the test config" in shown
    assert "load your config" in shown and "AcoustiCurve stopped" in shown


def test_the_log_says_what_people_saw(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, application: QGuiApplication
) -> None:
    pc = DemoPc(pace=0)

    def services(folder: Path) -> Services:
        return demo_services(folder, pc=pc)

    def window(session: Session, folder: Path) -> int:
        bridge = Bridge(session)
        cpu = ("demo/cpu", "demo/rear", "demo/front", "demo/top")
        known = (*cpu, "demo/pump", "demo/chassis")
        answered = Settings(water_cooled=True, water_fans=known)
        save_settings(answered, folder / "settings.json")
        session.start()
        until(session, lambda: session.microphone_page().state == "off", bridge.tick)
        for fan in cpu[:3]:
            session.tick(fan, True)
        session.start_microphone()
        until(session, lambda: session.test_page().next.enabled, bridge.tick)
        session.start_test()
        until(session, lambda: "CPU" in session.test_page().title, bridge.tick)
        pc.cpu_c = 84
        until(session, lambda: not session.testing, bridge.tick)
        bridge.tick()
        session.close()
        return 0

    monkeypatch.setattr("acousticurve.fancontrol.single.claim", lambda: True)
    monkeypatch.setattr("acousticurve.ui.real.data_folder", lambda: tmp_path)
    monkeypatch.setattr("acousticurve.ui.real.real_services", services)
    monkeypatch.setattr("acousticurve.ui.window.show_pages", window)
    assert open_window() == 0
    log = (tmp_path / "acousticurve.log").read_text(encoding="utf-8")
    for text in (
        f"AcoustiCurve {version('acousticurve')} on {platform.platform()}",
        "Fan: CPU cooler",
        "Fan: System Fan 5 / Pump, could be a pump",
        "Fan: System Fan 6 / Pump, no RPM reading, could be a pump",
        "Temperature: CPU package 45 °C, limit 85 °C",
        "Microphone: HD Webcam, webcam, exclusive, 48000 Hz",
        "Sound test of CPU cooler, Rear exhaust and Front intake, webcam",
        "Checking your microphone",
        "The sound test ended: The test stopped because the CPU got too hot.",
        "Shown: Your fan settings are restored. Close demanding programs",
    ):
        assert text in log, log
    assert str(tmp_path) not in log


def test_settings_are_in_the_data_folder(tmp_path: Path) -> None:
    assert real_services(tmp_path).settings_path == tmp_path / "settings.json"
