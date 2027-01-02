"""The window with the real microphone, FanControl and sound test behind it."""

import logging
import platform
import sys
import threading
from collections.abc import Callable
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

from ..audio.devices import InputDevice, list_inputs, refresh_inputs
from ..audio.hotplug import DeviceWatch
from ..audio.recorder import Recorder
from ..dsp.thresholds import Thresholds
from ..fancontrol import link as fancontrol
from ..fancontrol import single
from ..fancontrol.model import FanControlError, FanLink, LongTestLink, Told
from ..log import log_to
from ..measure.graphics_load import has_only_an_nvidia_card
from ..measure.model import Progress, SoundTestPlan, SoundTestResult
from ..measure.power import NvidiaPower
from ..measure.processor_cores import ProcessorCores
from ..measure.soundtest import CheckedPlace, SoundTest
from ..paths import DataFolderError, data_folder
from ..profile.store import Profile, load_profile, save_profile
from ..report import save_report
from ..sensors.recorder import Recorder as SensorRecorder
from ..updates import look_for_update
from .free_name import free_path
from .library import (
    SOUND_TESTS,
    DataFolder,
    measured_at,
    read_saved,
    with_spectra,
)
from .own_config import OWN_CONFIGS, OwnConfigs
from .real_cooling import real_cooling
from .services import LiveMicrophone, OnBlock, SavedResult, Services
from .session import Session
from .state import day_name

_logger = logging.getLogger(__name__)


def open_window() -> int:
    if not single.claim():
        _show_error("AcoustiCurve is already open.")
        return 1
    from .window import show_pages

    try:
        folder = data_folder()
    except DataFolderError as error:
        _show_error(str(error))
        return 1
    # The window program has no console, so this file is the only trace of a fault.
    with log_to(folder / "acousticurve.log"):
        _logger.info(
            "AcoustiCurve %s on %s", version("acousticurve"), platform.platform()
        )
        session = Session(real_services(folder))
        try:
            return show_pages(session, folder)
        except Exception:
            _logger.exception("The window stopped")
            text = f"AcoustiCurve stopped unexpectedly. The logs in {folder} show why."
            if (left := session.fans_left) is not None:
                text = f"{left.fact} {left.text}\n\n{text}"
            _show_error(text)
            return 1
        finally:
            _logger.info("AcoustiCurve ends")


def real_services(folder: Path) -> Services:
    """folder: where the app keeps everything it writes."""
    work = folder / "fancontrol"

    recorder = SensorRecorder(
        folder / "sensors.sqlite3", lambda: ProcessorCores().sensors
    )
    connected: list[fancontrol.FanControlLink] = []

    def connect(told: Told) -> LongTestLink:
        fancontrol.recover(work)
        connected[:] = [
            fancontrol.connect(work, told, has_only_an_nvidia_card, recorder)
        ]
        return connected[0]

    def own_config() -> Path:
        if not connected:
            raise FanControlError("FanControl is not connected. Try again.")
        return connected[0].user_config()

    return Services(
        list_microphones=list_inputs,
        refresh_microphones=refresh_inputs,
        watch_microphones=lambda changed: DeviceWatch(changed).end,
        open_microphone=_open_microphone,
        connect=connect,
        run_sound_test=_run_sound_test,
        check_position=_check_position,
        save_profile=lambda result, path: _save(result, path, folder),
        load_latest=lambda: _load_latest(folder),
        save_report=lambda place, result, said: save_report(
            place, folder, result, said
        ),
        cooling=real_cooling(folder, work, own_config),
        library=DataFolder(folder, lambda: OwnConfigs(folder / OWN_CONFIGS)),
        recorder=recorder,
        settings_path=folder / "settings.json",
        look_for_update=look_for_update,
    )


def _open_microphone(device: InputDevice, on_block: OnBlock) -> LiveMicrophone:
    recorder = Recorder(device, on_block)
    recorder.start()
    return recorder


def _run_sound_test(
    link: FanLink,
    microphone: LiveMicrophone,
    plan: SoundTestPlan,
    on_progress: Callable[[Progress], None],
    cancelled: threading.Event,
) -> SoundTestResult:
    test = SoundTest(link, microphone, plan, Thresholds(), graphics_power=NvidiaPower())
    return test.run(on_progress, cancelled)


def _check_position(
    link: FanLink,
    microphone: LiveMicrophone,
    plan: SoundTestPlan,
    on_progress: Callable[[Progress], None],
    cancelled: threading.Event,
) -> CheckedPlace:
    test = SoundTest(link, microphone, plan, Thresholds())
    return test.check_place(on_progress, cancelled)


def _save(result: SoundTestResult, path: Path | None, folder: Path) -> Path:
    if path is None:
        day = measured_at(result.profile) or datetime.now()
        path = free_path(folder, f"Results {day_name(day)}")
    save_profile(result.profile, result.spectra, path)
    return path


def _load_latest(folder: Path) -> SavedResult | None:
    found: list[tuple[datetime, Path, Profile]] = []
    for path in (p for pattern in SOUND_TESTS for p in folder.glob(pattern)):
        try:
            profile = read_saved(path, load_profile)
            saved = datetime.fromtimestamp(path.stat().st_mtime)
        except (OSError, OverflowError, ValueError) as error:
            _logger.warning("skipped a result: %s", error)
        else:
            found.append((measured_at(profile) or saved, path, profile))
    if not found:
        return None
    _, path, profile = max(found, key=lambda one: one[0])
    return SavedResult(with_spectra(profile, path), path)


def _show_error(text: str) -> None:
    _logger.warning("Shown: %s", text)
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "AcoustiCurve", 0x10)
    else:
        print(text, file=sys.stderr)
