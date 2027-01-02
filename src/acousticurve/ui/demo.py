"""The window without hardware: simulated fans, one of which hums.

Run it with: python -m acousticurve.ui.demo [state]
The states are those of the design, such as "too-warm"; see DemoState.
"""

import math
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from copy import copy
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Literal, get_args, override

import numpy as np

from ..analysis import FanResult, StepResult
from ..assistant.protocol import Ask, Call
from ..audio.capture import MicrophoneError
from ..audio.devices import InputDevice
from ..dsp.arrays import Floats
from ..dsp.badspeeds import BadRange, FixedTone
from ..dsp.pulsing import Pulse
from ..dsp.spectrum import Spectrum, compute_spectrum
from ..dsp.thresholds import Thresholds
from ..dsp.tones import Tone
from ..fancontrol.guards import BOARD_MAXIMUM_C
from ..fancontrol.model import (
    Fan,
    FanControlError,
    FanLink,
    Finding,
    LongTestLink,
    PossiblePump,
    Readings,
    Temperature,
    Told,
    UnusedHeader,
    WrongFanControlError,
)
from ..fancontrol.rpc import Sensor
from ..fancontrol.warmth import too_warm
from ..measure.cooling import CoolingProgress
from ..measure.cooling_model import CoolingResult
from ..measure.heat_history import HeatHistory, HeatLog, PhaseKind
from ..measure.model import Progress, SoundTestPlan, SoundTestResult
from ..measure.soundtest import CheckedPlace, SoundTest
from ..pairs import ListenedPair
from ..profile.store import FanToTest, Profile, save_profile
from ..report import save_report
from ..sensors.recorder import Recorder
from ..sensors.samples import Block, Channel, Run, pack
from ..sensors.store import Store
from ..sensors.style import Style
from ..updates import Release
from .demo_cooling import (
    DemoCooling,
    DemoHeat,
    cooling_services,
    example_cooling,
)
from .demo_library import DemoLibrary
from .fit import Fit
from .pages import PlaceNow, PositionCheck
from .services import (
    GpuFound,
    LiveMicrophone,
    OnBlock,
    SavedCooling,
    SavedResult,
    Services,
)
from .session import Session
from .state import day_name

type DemoState = Literal[
    "start",
    "start-update",
    "no-fancontrol",
    "old-fancontrol",
    "too-warm",
    "no-cpu",
    "microphone",
    "microphone-off",
    "microphone-unsure",
    "position-first",
    "position-ready",
    "position-air",
    "position-moved",
    "position-full-speed",
    "position-cooling",
    "position-running",
    "position-place",
    "position-good",
    "position-usable",
    "position-bad",
    "virtual",
    "only-virtual",
    "no-signal",
    "filtered",
    "measurement",
    "unplugged",
    "fans",
    "fans-air",
    "fans-water",
    "fans-warm",
    "fans-none",
    "ordinary-fans",
    "laptop",
    "before",
    "before-warm",
    "before-busy",
    "same-place",
    "same-place-running",
    "checked",
    "test-position",
    "room",
    "place",
    "place-good",
    "running",
    "stopping",
    "stopped",
    "stopped-early",
    "ended",
    "ended-microphone",
    "not-back",
    "results",
    "calibrated",
    "no-hum",
    "unfinished",
    "fan-hums",
    "fan-pulses",
    "fan-fine",
    "live",
    "live-off",
    "recording-off",
    "recording",
    "recording-stopped",
    "recording-exported",
    "recording-delete",
    "settings",
    "settings-update",
    "share",
    "share-several",
    "share-no-hum",
    "share-not-clear",
    "share-unfinished",
    "share-ended",
    "report",
    "report-logs",
    "report-saved",
    "report-failed",
    "cooling-no-sound",
    "cooling",
    "cooling-full",
    "cooling-water",
    "cooling-battery",
    "cooling-gpu-off",
    "cooling-gpu-silent",
    "cooling-gpu-load",
    "cooling-gpu-ask",
    "cooling-ram-off",
    "cooling-board",
    "cooling-board-results",
    "cooling-high",
    "cooling-maximum",
    "cooling-maximum-entered",
    "cooling-limits",
    "cooling-warm",
    "cooling-everyday",
    "cooling-soon",
    "cooling-down",
    "cooling-running",
    "cooling-check",
    "cooling-stopping",
    "cooling-lost",
    "cooling-stopped",
    "cooling-hot",
    "cooling-nothing",
    "cooling-not-back",
    "cooling-unchecked",
    "cooling-check-failed",
    "cooling-results",
    "curves-none",
    "curves-unchecked",
    "curves",
    "curves-saving",
    "curves-saved",
    "curves-in-use",
    "curves-again",
    "curves-gpu-unseen",
    "curves-impossible",
    "curves-other-fans",
    "curves-same-fans",
    "curves-said-same",
    "cooling-other-fan",
    "cooling-same-fans",
    "cooling-earlier",
    "saved",
    "saved-none",
    "saved-other-fans",
    "saved-same-fans",
    "saved-use",
    "saved-in-use",
    "assistants",
    "request",
    "request-sound",
    "request-cooling",
    "request-save",
]

_RELEASES = "https://github.com/acousticurve/acousticurve/releases/tag/"
_RATE = 48000
_BLOCK_S = 0.02
"""Real microphones deliver this often or more."""
_NOISE_S = 11
_BLADES = 9
_WARMS_C = 22.0
"""So much warmer does the CPU get in the end while all fans stand still."""
_WARMS_S = 45.0
_GUARD_PERCENT = 60.0
_TAP_EVERY_BLOCKS = 200
_FAR_DB = 31.0
"""The fans then stand out from the room by a few dB."""
_RATHER_FAR_DB = 26.0
"""Enough for a test, but not for a good position."""
_SETTLED_S = 4.5
"""The live spectrum looks back for two seconds, and a name stays for two more."""
_STILL_THERE = 0.7
"""Of the latest looks at a tone that has a name."""


@dataclass(frozen=True)
class _DemoFan:
    fan: Fan
    full_rpm: int
    everyday_percent: float
    second_fan: float | None = None
    """How much faster a second fan on this header turns."""
    hums_at: tuple[float, float] | None = None


_FANS = (
    _DemoFan(Fan("demo/cpu", "CPU cooler", True, False, for_cpu_cooler=True), 1800, 38),
    _DemoFan(Fan("demo/rear", "Rear exhaust", True, False), 1500, 42, hums_at=(45, 55)),
    _DemoFan(
        Fan("demo/front", "Front intake", True, False), 1400, 35, second_fan=1.012
    ),
    _DemoFan(Fan("demo/top", "Top exhaust", True, False), 1600, 40),
    _DemoFan(Fan("demo/pump", "System Fan 5 / Pump", True, True), 2800, 100),
    _DemoFan(Fan("demo/chassis", "System Fan 6 / Pump", False, True), 1200, 60),
)
_ORDINARY_FANS = (
    _DemoFan(Fan("demo/1", "Fan #1", True, False), 1800, 38),
    _DemoFan(Fan("demo/2", "Fan #2", True, False), 1500, 42, hums_at=(45, 55)),
    _DemoFan(Fan("demo/3", "Fan #3", False, False), 1400, 35),
)
"""As FanControl names them itself, one of them without a speed signal."""
_CPU = Temperature("demo/cpu-temp", "CPU package", 85)
_GPU_ID = "demo/gpu-temp"
_TEMPERATURES = (
    (_CPU, 45.0),
    (Temperature(_GPU_ID, "GPU core", 80), 40.0),
    (Temperature("demo/memory/1", "Memory module 1", 70), 42.0),
    (Temperature("demo/memory/2", "Memory module 2", 70), 41.0),
)
_HIDDEN: Mapping[str, str] = {
    "cooling-gpu-off": _GPU_ID,
    "cooling-gpu-silent": _GPU_ID,
    "curves-gpu-unseen": _GPU_ID,
    "cooling-ram-off": "demo/memory",
}
"""In which states FanControl does not show which temperatures."""
_PLUGIN = Temperature("demo/plugin/1", "Plugin sensor 1", 80, guarded=False)
_DRIVE = Temperature("/nvme/0/temperature/0", "SSD", 80)
_BOARD = tuple(
    (
        Temperature(
            f"/lpc/demo/temperature/{number}",
            f"Demo Board {name}",
            80,
            guarded=False,
            maximum_c=BOARD_MAXIMUM_C if name == "VRM MOS" else None,
            own_name=name,
        ),
        celsius,
    )
    for number, name, celsius in (
        (0, "System #1", 31.0),
        (1, "PCH", 48.0),
        (2, "CPU", 45.0),
        (4, "VRM MOS", 39.0),
        (5, "Temperature #6", 35.0),
    )
)
"""One of them never changes, as nothing is connected there."""

_WEBCAM = InputDevice(1, "Microphone (HD Webcam)", 1, _RATE)
_MEASURING = InputDevice(1, "Measurement Mic (Umik-1  Gain: 18dB)", 1, _RATE)
_UNSURE = InputDevice(3, "Microphone (USB Audio Device)", 1, _RATE)
_REAL = (_WEBCAM, InputDevice(2, "Headset Microphone (USB Headset)", 1, _RATE), _UNSURE)
_VIRTUAL = tuple(
    InputDevice(4 + i, f"{name} (Virtual Audio)", 1, _RATE)
    for i, name in enumerate(("Mixer Out 1", "Mixer Out 2", "Noise Remover"))
)


@dataclass
class DemoPc:
    """The simulated PC: what FanControl sets, the microphone hears and goes wrong."""

    fans: Sequence[_DemoFan] = _FANS
    temperatures: Sequence[tuple[Temperature, float]] = _TEMPERATURES
    unused: tuple[int, ...] = (2, 3)
    pace: float = 0.05
    """1 is as slow as a real test."""
    fancontrol: Literal["running", "missing", "old"] = "running"
    cpu_c: float | None = _TEMPERATURES[0][1]
    cpu_percent: float = 4.0
    microphones: Sequence[InputDevice] = _REAL + _VIRTUAL
    muted: bool = False
    filtered: bool = False
    deaf: bool = False
    """The microphone hears nothing of the fans."""
    far_db: float = 0.0
    """How much weaker it hears them than close to the PC."""
    in_air: bool = False
    """A fan blows on the microphone."""
    unplugged: bool = False
    slow_room: bool = False
    """The background is recorded as slowly as in a real test, whatever the pace."""
    findings: Sequence[Finding] = ()
    gives_back: bool = True
    """Whether FanControl switches back at the end of a test."""
    latest: SavedResult | None = None
    taken: dict[str, float] = field(default_factory=dict)
    long_test: bool = False
    """It is the cooling test that has the fans."""
    hangs: threading.Event | None = None
    """FanControl does not answer at the end of a test until this is set."""
    full_disk: bool = False
    """For what is recorded of the sensors."""
    decimal_comma: bool = False
    """In Windows' regional settings."""
    newer: Release | None = None
    """On GitHub, than this app."""
    _skipped_s: float = 0.0
    _warmer_c: float = 0.0
    _warmed_at: float | None = None

    def __post_init__(self) -> None:
        self.cooling = DemoCooling(DemoHeat(self.clock), self.sleep)

    def warmer_c(self) -> float:
        """Than on the user's own curves."""
        now, before = self.clock(), self._warmed_at
        self._warmed_at = now
        if before is not None:
            percents = self.taken.values()
            slow = 1 - sum(percents) / len(percents) / 100 if percents else 0.0
            self._warmer_c = _nearer(self._warmer_c, slow, now - before)
        return self._warmer_c

    def percents(self) -> dict[str, float]:
        slowest = _GUARD_PERCENT if too_warm(_CPU, self.cpu_c) else 0.0
        everyday = {f.fan.identifier: f.everyday_percent for f in self.fans}
        return everyday | {f: max(p, slowest) for f, p in self.taken.items()}

    def clock(self) -> float:
        return time.monotonic() + self._skipped_s

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds * self.pace)
        self._skipped_s += seconds * (1 - self.pace)


def _off(about: Literal["card-temperature", "memory"], source: str) -> Finding:
    return Finding(about, "protect", f"{source} is turned off.", (source,))


def _nearer(warmer_c: float, slow: float, seconds: float) -> float:
    """slow: 0 with the fans at full speed, 1 with all of them off."""
    goal = _WARMS_C * slow
    return goal + (warmer_c - goal) * math.exp(-seconds / _WARMS_S)


class _DemoLink:
    restart_covered = True

    def __init__(self, pc: DemoPc, told: Told, recorder: Recorder) -> None:
        self._pc = pc
        self._told = told
        self._recorder = recorder

    def fans(self) -> list[Fan]:
        return [f.fan for f in self._pc.fans]

    def unused_headers(self) -> list[UnusedHeader]:
        return [
            UnusedHeader(f"demo/unused/{i}", f"System Fan #{i}")
            for i in self._pc.unused
        ]

    def possible_pumps(self) -> list[PossiblePump]:
        percents = self._pc.percents()
        return [
            PossiblePump(f.fan.identifier, f.fan.name, self._rpm(f, percents))
            for f in self._pc.fans
            if f.fan.maybe_pump
        ]

    def temperatures(self) -> list[Temperature]:
        return [self._as_told(t) for t, _ in self._pc.temperatures]

    def _as_told(self, one: Temperature) -> Temperature:
        if one.identifier == self._told.gpu_sensor:
            one = replace(one, guarded=True, shows_gpu=True)
        entered = self._told.maximums.get(one.entered_for)
        if one.maximum_c is None and entered is not None:
            one = replace(one, maximum_c=entered, entered_c=entered)
        return one

    def findings(self) -> list[Finding]:
        return [*self._pc.findings]

    def uses_fahrenheit(self) -> bool:
        return False

    def read(self) -> Readings:
        percents = self._pc.percents()
        usual = {t.identifier: value for t, value in self._pc.temperatures}
        cpu_c = self._pc.cpu_c
        if cpu_c is not None and self._pc.taken and not self._pc.long_test:
            cpu_c += self._pc.warmer_c()
        shown = usual | {_CPU.identifier: cpu_c}
        if self._pc.long_test:
            warmer = self._pc.cooling.heat.warmer(percents)
            shown = {
                name: None if c is None else c + warmer.get(name, 0.0)
                for name, c in shown.items()
            }
        rpm = {f.fan.identifier: self._rpm(f, percents) for f in self._pc.fans}
        self._recorder.hear(self._sensors(rpm, percents, shown))
        return Readings(
            rpm,
            percents,
            shown,
            {"cpu": 38.0, "gpu": 21.0},
            {"cpu": self._pc.cpu_percent, "gpu": 2.0},
            {"GPU fan": 0.0},
        )

    def _rpm(self, fan: _DemoFan, percents: Mapping[str, float]) -> float | None:
        if not fan.fan.has_speed_signal:
            return None
        return fan.full_rpm * percents[fan.fan.identifier] / 100

    def _sensors(
        self,
        rpm: Mapping[str, float | None],
        percents: Mapping[str, float],
        celsius: Mapping[str, float | None],
    ) -> list[Sensor]:
        fans = {f.fan.identifier: f.fan.name for f in self._pc.fans}
        named = {t.identifier: t.name for t, _ in self._pc.temperatures}
        return [
            *(Sensor(f, "Control", n, "", percents[f]) for f, n in fans.items()),
            *(Sensor(f"{f}/rpm", "Rpm", n, "", rpm[f]) for f, n in fans.items()),
            *(Sensor(t, "Temperature", n, "", celsius[t]) for t, n in named.items()),
            *(
                Sensor(f"windows/cpu/0/core/{i}/power", "Power", f"CPU core {i}", "", 2)
                for i in range(8)
            ),
        ]

    def begin(
        self,
        fans: Sequence[str],
        percent: float,
        limits: Mapping[str, float] | None = None,
        *,
        hold_others: bool = False,
        air_cooled: bool = False,
        cancelled: threading.Event | None = None,
    ) -> None:
        self._pc.taken = dict.fromkeys(fans, percent)
        self._pc.long_test = limits is not None

    def set_percent(self, fan: str, percent: float) -> None:
        self._pc.taken = self._pc.taken | {fan: percent}

    def end(self, on_trouble: Callable[[], None] | None = None) -> None:
        if self._pc.hangs is not None and self._pc.taken:
            if on_trouble is not None:
                on_trouble()
            self._pc.hangs.wait(60)
        if not self._pc.gives_back:
            raise FanControlError(
                "Your fans are still using the test config and may be stopped. "
                "Start FanControl now, or load your config Quiet.json in FanControl."
            )
        self._pc.taken = {}
        self._pc.long_test = False


class _Sound:
    """The PC's sound, continuing from block to block."""

    def __init__(self, fans: Sequence[_DemoFan], seed: int) -> None:
        self._fans = fans
        rng = np.random.default_rng(seed)
        size = _NOISE_S * _RATE
        falling = np.sqrt(1 + np.fft.rfftfreq(size, 1 / _RATE) / 300)

        def noise() -> Floats:
            return np.fft.irfft(np.fft.rfft(rng.normal(size=size)) / falling, size)

        rumble = np.fft.rfft(rng.normal(size=size))
        rumble /= 1 + (np.fft.rfftfreq(size, 1 / _RATE) / 35) ** 4
        self._room = 1e-3 * noise() + 0.1 * np.fft.irfft(rumble, size)
        gusts = np.sin(2 * np.pi * 0.7 * np.arange(size) / _RATE)
        self._wind = 2 * 10 ** (gusts / 2) * np.fft.irfft(rumble, size)[::-1]
        self._air = {f.fan.identifier: noise() for f in fans}
        self._at = 0
        self._phases: dict[tuple[str, float, int], float] = {}

    def apart(self) -> _Sound:
        """The same sound, which goes on by itself."""
        other = copy(self)
        other._phases = {}
        return other

    def render(
        self,
        count: int,
        percents: Mapping[str, float],
        far_db: float = 0,
        *,
        in_air: bool = False,
    ) -> Floats:
        where = (self._at + np.arange(count)) % len(self._room)
        self._at += count
        samples: Floats = np.zeros(count)
        for fan in self._fans:
            percent = percents[fan.fan.identifier]
            if percent == 0 or fan.fan.maybe_pump:
                continue
            strength = (fan.full_rpm * percent / 100 / 1500) ** 2.5
            samples += 2e-2 * strength * self._air[fan.fan.identifier][where]
            for ratio in (1.0, fan.second_fan):
                if ratio is not None:
                    samples += self._blades(count, fan, percent, ratio, strength)
        if in_air:
            blows = percents[self._fans[0].fan.identifier] / 100
            samples += self._wind[where] * blows**3
        return self._room[where] + samples * 10 ** (-far_db / 20)

    def _blades(
        self, count: int, fan: _DemoFan, percent: float, ratio: float, strength: float
    ) -> Floats:
        base_hz = fan.full_rpm * percent / 100 / 60 * _BLADES * ratio
        hums = fan.hums_at is not None and fan.hums_at[0] <= percent <= fan.hums_at[1]
        total: Floats = np.zeros(count)
        for multiple, amplitude in ((1, 3e-3), (2, 1e-3), (3, 6e-4)):
            if hums and multiple == 1:
                amplitude *= 10 ** (16 / 20)
            key = (fan.fan.identifier, ratio, multiple)
            turn = 2 * np.pi * base_hz * multiple / _RATE
            start = self._phases.get(key, 0.0)
            self._phases[key] = (start + turn * count) % (2 * np.pi)
            total += amplitude * strength * np.sin(start + turn * np.arange(count))
        return total


class _DemoMicrophone:
    rate = _RATE

    def __init__(self, device: InputDevice, on_block: OnBlock, pc: DemoPc) -> None:
        self.name = device.name
        self.mode = "shared" if pc.filtered else "exclusive"
        self._on_block = on_block
        self._pc = pc
        self._recorded = _Sound(pc.fans, seed=2)
        self._looks = self._recorded.apart()
        """Short pieces, so that a result does not depend on how many there were."""
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._play, daemon=True)
        self._thread.start()

    @property
    def error(self) -> str | None:
        return f"{self.name} stopped. Was it unplugged?" if self._pc.unplugged else None

    def record(self, seconds: float) -> tuple[Floats, int]:
        taken = self._pc.taken.values()
        if self._pc.slow_room and taken and not any(taken):
            self._pc.pace = 1
        self._pc.sleep(seconds)
        count = int(seconds * _RATE)
        percents = self._pc.percents()
        if self._pc.deaf:
            percents = dict.fromkeys(percents, 0.0)
        pc = self._pc
        sound = self._recorded if seconds > 1 else self._looks
        return sound.render(count, percents, pc.far_db, in_air=pc.in_air), _RATE

    def stop(self) -> None:
        self._stop.set()
        self._thread.join()

    def _play(self) -> None:
        """Somebody taps the desk every few seconds: a busy PC can miss a tap."""
        sound = _Sound(self._pc.fans, seed=1)
        count = int(_BLOCK_S * _RATE)
        played = 0
        while not self._stop.wait(_BLOCK_S):
            pc = self._pc
            samples = sound.render(count, pc.percents(), pc.far_db, in_air=pc.in_air)
            played += 1
            if played % _TAP_EVERY_BLOCKS == 0 and not self._pc.taken:
                samples *= 40
            self._on_block(samples * (not self._pc.muted), False)


def demo_services(
    folder: Path, pace: float = 0.05, pc: DemoPc | None = None
) -> Services:
    """folder: for settings and results. pace: 1 records as slowly as a real test."""
    pc = pc or DemoPc(pace=pace)
    library = pc.cooling.library
    recorder = Recorder(
        folder / "sensors.sqlite3",
        free_bytes=lambda _: 0 if pc.full_disk else 10**12,
    )

    def open_microphone(device: InputDevice, on_block: OnBlock) -> LiveMicrophone:
        if pc.unplugged:
            raise MicrophoneError(f"Could not open {device.name}. Is it plugged in?")
        return _DemoMicrophone(device, on_block, pc)

    def connect(told: Told) -> LongTestLink:
        if pc.fancontrol == "missing" or (pc.taken and not pc.gives_back):
            raise FanControlError("FanControl isn't running. Start it, then try again.")
        if pc.fancontrol == "old":
            raise WrongFanControlError(
                "Your FanControl is too old for AcoustiCurve. Update it and try again."
            )
        return _DemoLink(pc, told, recorder)

    def run_sound_test(
        link: FanLink,
        microphone: LiveMicrophone,
        plan: SoundTestPlan,
        on_progress: Callable[[Progress], None],
        cancelled: threading.Event,
    ) -> SoundTestResult:
        test = SoundTest(link, microphone, plan, Thresholds(), pc.clock, pc.sleep)
        return test.run(on_progress, cancelled)

    def check_position(
        link: FanLink,
        microphone: LiveMicrophone,
        plan: SoundTestPlan,
        on_progress: Callable[[Progress], None],
        cancelled: threading.Event,
    ) -> CheckedPlace:
        test = SoundTest(link, microphone, plan, Thresholds(), pc.clock, pc.sleep)
        return test.check_place(on_progress, cancelled)

    def save(result: SoundTestResult, path: Path | None) -> Path:
        path = path or library.free(folder, "Results 28 December")
        save_profile(result.profile, result.spectra, path)
        library.add_sound(SavedResult(result, path), datetime.now())
        return path

    return Services(
        list_microphones=lambda: list(pc.microphones),
        refresh_microphones=lambda: list(pc.microphones),
        open_microphone=open_microphone,
        connect=connect,
        run_sound_test=run_sound_test,
        check_position=check_position,
        save_profile=save,
        load_latest=lambda: pc.latest,
        save_report=lambda place, result, said: save_report(
            place, folder, result, said
        ),
        cooling=cooling_services(pc.cooling, folder),
        library=library,
        recorder=recorder,
        settings_path=folder / "settings.json",
        style_of_this_pc=lambda: Style(",", ";") if pc.decimal_comma else Style(),
        look_for_update=lambda ended: pc.newer,
    )


_LOUD = [1.6, 2.4, 3.6, 5.1, 6.8, 8.2, 9.7, 11.0, 12.4, 13.6, 14.9, 16.1, 17.2, 18.4]
_LOUD += [19.5, 20.6, 21.7]
_HUMMING = [0.9, 1.2, 1.9, 2.8, 4.2, 12.6, 15.4, 13.1, 8.9, 10.2, 11.6, 12.9, 14.1]
_HUMMING += [15.3, 16.4, 17.5, 18.5]
_QUIET = [1.0, 1.4, 2.2, 3.3, 4.9, 6.6, 8.0, 9.4, 10.7, 12.0, 13.3, 14.4, 15.6, 16.7]
_QUIET += [17.7, 18.8, 19.8]
_LOUDEST = [db + 4 for db in _LOUD]
_ROOM_DB = -80.0


def _made_up(fan: _DemoFan, above_room: Sequence[float], hidden_to: float) -> FanResult:
    percents = SoundTestPlan(()).percents
    steps = [
        StepResult(
            p, fan.full_rpm * p / 100, _ROOM_DB + db, 1.0, p <= hidden_to, True, [], []
        )
        for p, db in zip(percents, above_room, strict=False)
    ]
    return FanResult(fan.fan.name, fan.fan.identifier, steps, [], [], [], [], [])


def example_result() -> SoundTestResult:
    """Made up, with a fan for every verdict."""
    cpu, rear, front, top, _, chassis = _FANS
    hums = _made_up(rear, _HUMMING, 35)
    hums.steps[6] = replace(hums.steps[6], tones=[Tone(113, -62, 16)])
    hums = replace(
        hums,
        bad=[BadRange(45, 55, 675, 825)],
        fixed=[FixedTone(1920, (12,), confirmed=False)],
    )
    pulses = _made_up(front, _QUIET, 35)
    pulses = replace(
        pulses,
        steps=[
            replace(s, pulses=[Pulse(150, 1.5, 6)]) if s.percent >= 40 else s
            for s in pulses.steps
        ],
    )
    drones = replace(
        _made_up(chassis, _LOUDEST, 20),
        unavoidable=[FixedTone(120, tuple(range(17)), confirmed=True)],
    )
    few = _made_up(top, _QUIET[:3], 30)
    fans = [_made_up(cpu, _LOUD, 25), hums, pulses, drones, few]
    now = f"{datetime.now():%Y-%m-%dT%H:%M}"
    return SoundTestResult(
        Profile(
            _WEBCAM.name,
            "webcam",
            "exclusive",
            None,
            fans,
            measured=now,
            room_db=_ROOM_DB,
            full_speed_db=-55.0,
            temperatures=_example_heat([fan.name for fan in fans]),
            pairs=_example_pairs(cpu, front, chassis),
        ),
        _heard(),
    )


def _example_pairs(*fans: _DemoFan) -> list[ListenedPair]:
    ids = [f.fan.identifier for f in fans]
    return [
        ListenedPair((ids[0], ids[1]), (80.0, 77.5), 181.0, 2.4, 14.0),
        ListenedPair((ids[0], ids[2]), (65.0, 70.0), 152.0, None, None),
    ]


def _example_heat(fans: Sequence[str]) -> HeatHistory:
    now = 0.0
    warmer_c = 6.0
    log = HeatLog([t for t, _ in _TEMPERATURES], lambda: now)

    def go_on(kind: PhaseKind, seconds: int, fan: str = "") -> None:
        nonlocal now, warmer_c
        log.phase(kind, fan)
        for second in range(seconds):
            swept = second / seconds / len(fans) if fan else 0.0
            warmer_c = _nearer(warmer_c, 0.0 if kind == "full speed" else 1 - swept, 1)
            busy_c = 3 * math.sin(now / 11) * math.sin(now / 47)
            values = {t.identifier: usual for t, usual in _TEMPERATURES}
            values = {name: c + warmer_c / 4 for name, c in values.items()}
            values[_CPU.identifier] = _TEMPERATURES[0][1] + warmer_c + busy_c
            log.add(Readings({}, {}, values))
            now += 1

    for fan in fans:
        go_on("full speed", 45)
        go_on("off", 20)
        go_on("fan", 240, fan)
    return log.history()


@cache
def _heard() -> dict[str, Spectrum]:
    """The room, and the usual fans at full speed."""
    sound = _Sound(_FANS, seed=2)
    return {
        name: compute_spectrum(
            sound.render(4 * _RATE, {f.fan.identifier: percent for f in _FANS}), _RATE
        )
        for name, percent in (("room", 0.0), ("full speed", 100.0))
    }


def usual_result() -> SoundTestResult:
    """Four fans whose sound is known at every speed."""
    result = example_result()
    cpu, rear, front, *_ = result.profile.fans
    fans = [cpu, rear, front, _made_up(_FANS[3], _QUIET, 30)]
    return replace(result, profile=replace(result.profile, fans=fans))


def _only(result: SoundTestResult, *names: str) -> SoundTestResult:
    """The others were not tested yet."""
    profile = result.profile
    return replace(
        result,
        profile=replace(
            profile,
            fans=[f for f in profile.fans if f.name in names],
            remaining=[
                FanToTest(f.fan.identifier, f.fan.name)
                for f in _FANS[:4]
                if f.fan.name not in names
            ],
        ),
    )


def _add_earlier(
    library: DemoLibrary, sound: SoundTestResult, cooling: CoolingResult, folder: Path
) -> None:
    """The tests and the curves of another case, and of these fans some weeks ago."""
    now = datetime.now()

    def add(
        sound: SoundTestResult,
        cooling: CoolingResult,
        days: int,
        name: str,
        curves: str,
    ) -> None:
        begun = now - timedelta(days=days, hours=5)
        day = day_name(begun.date())
        path = folder / f"Results {day}.json"
        heard = library.add_sound(SavedResult(sound, path), begun)
        done = begun + timedelta(hours=3)
        saved = SavedCooling(cooling, folder / f"Cooling {day}.json", done.date(), done)
        cooled = library.add_cooling(saved, done, heard, name)
        library.add_curves(
            folder / f"{curves}.json", done + timedelta(minutes=4), cooled
        )

    add(sound, replace(cooling), 50, "Window open, summer", _EARLIER_CURVES)
    old = [replace(f, name=f"Old {f.name}") for f in sound.profile.fans]
    add(
        replace(sound, profile=replace(sound.profile, fans=old)),
        replace(cooling, fans={i: f"Old {n}" for i, n in cooling.fans.items()}),
        300,
        "",
        "AcoustiCurve quiet (old)",
    )


def _record_days(place: Path) -> None:
    """Some hours of the last days, as if they had been recorded."""
    rng, now = np.random.default_rng(4), time.time()
    channels = tuple(Channel(f"/lpc/demo/0/temperature/{i}", "Power") for i in range(9))
    seconds = np.arange(1800)
    with Store(place) as store:
        for days in range(9, 0, -1):
            wanders = 40 + np.cumsum(rng.normal(size=(1800, 9)), axis=0)
            run = Run((now - days * 86400) // 3600 * 3600)
            store.save([pack(Block(run, channels, seconds * 10, wanders))])


_SLOW: dict[DemoState, float] = {
    "cooling-everyday": 0.05,
    "cooling-soon": 0.05,
    "cooling-down": 0.05,
    "cooling-running": 0.05,
    "cooling-check": 0.05,
}
"""The states in which the test goes on."""
_LIKE: Mapping[DemoState, DemoState] = {
    "assistants": "settings",
    "request": "before",
    "request-sound": "before",
    "request-cooling": "cooling",
    "request-save": "curves",
}
"""Which state comes first, before an assistant connects or asks for something."""
_REQUESTS: Mapping[DemoState, tuple[Ask, Mapping[str, object]]] = {
    "request": ("request-sound-test", {"fans": ["demo/rear"]}),
    "request-sound": ("request-sound-test", {"fans": ["demo/rear", "demo/front"]}),
    "request-cooling": (
        "request-cooling-test",
        {
            "kind": "quick",
            "fans": ["demo/cpu", "demo/rear", "demo/front"],
            "limits_c": {"CPU": 80},
        },
    ),
    "request-save": ("request-save-curves", {}),
}
_EARLIER_CURVES = "AcoustiCurve quiet (earlier)"
_ASK: tuple[DemoState, ...] = ("fans", "ordinary-fans")
"""They show the question about water cooling. All others have an answer."""


class DemoSession(Session):
    """Goes to one of the design's states by itself, and stays there."""

    def __init__(self, folder: Path, state: DemoState = "start") -> None:
        self.arrived = False
        self._pc = DemoPc()
        self._folder = folder
        self._change_pc(_LIKE.get(state, state), folder)
        services = demo_services(folder, pc=self._pc)
        # Looked up at each call, as tests/clockwork.py gives the demo a fixed day.
        super().__init__(
            services,
            self._pc.clock,
            lambda: datetime.now().date(),
            lambda: datetime.now(),
        )
        self._way = self._go_to(state)
        self._waits_for: Callable[[], bool] = lambda: True

    @property
    def demo_library(self) -> DemoLibrary:
        return self._pc.cooling.library

    @override
    def pump(self) -> None:
        super().pump()
        while not self.arrived and self._waits_for():
            waits_for = next(self._way, None)
            if waits_for is None:
                self.arrived = True
            else:
                self._waits_for = waits_for

    def _change_pc(self, state: DemoState, folder: Path) -> None:
        pc = self._pc
        result = example_result()
        latest: SoundTestResult | None = None
        match state:
            case "start-update" | "settings-update":
                pc.newer = Release("9.9.9", f"{_RELEASES}v9.9.9")
            case "no-fancontrol":
                pc.fancontrol = "missing"
            case "old-fancontrol":
                pc.fancontrol = "old"
            case "too-warm" | "fans-warm" | "before-warm":
                pc.cpu_c = 84
            case "no-cpu":
                pc.cpu_c = None
            case "ordinary-fans":
                pc.fans, pc.unused = _ORDINARY_FANS, ()
                pc.temperatures = _TEMPERATURES[:1]
            case "laptop":
                pc.fans, pc.unused = (), ()
                pc.temperatures = _TEMPERATURES[:1]
            case "before-busy":
                pc.cpu_percent = 98
            case "only-virtual":
                pc.microphones = _VIRTUAL
            case "measurement":
                pc.microphones = [_MEASURING, *_VIRTUAL]
            case "no-signal":
                pc.muted = True
            case "filtered":
                pc.filtered = True
            case "ended-microphone" | "share-ended":
                pc.deaf = True
            case "place" | "place-good" | "position-place" | "position-bad":
                pc.far_db = _FAR_DB
            case "position-usable" | "position-first" | "test-position":
                pc.far_db = _RATHER_FAR_DB
            case "position-air":
                pc.in_air = True
            case (
                "results"
                | "fan-hums"
                | "fan-pulses"
                | "fan-fine"
                | "share-several"
                | "report"
                | "report-saved"
                | "report-failed"
            ):
                latest = result
            case "share":
                latest = usual_result()
            case "share-not-clear":
                covered = [
                    _made_up(fan, [db / 2 for db in _QUIET], 75) for fan in _FANS[:4]
                ]
                latest = replace(result, profile=replace(result.profile, fans=covered))
            case "no-hum" | "share-no-hum" | "calibrated":
                fine = [
                    _made_up(fan, levels, 30)
                    for fan, levels in zip(
                        _FANS, (_LOUD, _QUIET, _LOUDEST, _QUIET), strict=False
                    )
                ]
                latest = replace(result, profile=replace(result.profile, fans=fine))
                if state == "calibrated":
                    latest = replace(
                        latest,
                        profile=replace(
                            latest.profile,
                            microphone=_MEASURING.name,
                            microphone_kind="measurement",
                            calibration="7001234.txt",
                            dba_offset_db=102.0,
                        ),
                    )
            case "unfinished" | "share-unfinished":
                latest = _only(result, "CPU cooler", "Rear exhaust")
            case "recording" | "recording-exported" | "recording-delete":
                _record_days(folder / "sensors.sqlite3")
                pc.decimal_comma = state == "recording-exported"
            case "recording-stopped":
                pc.full_disk = True
            case _:
                pass
        cooled = state.startswith(("cooling", "curves", "saved"))
        if cooled and state not in ("cooling-no-sound", "saved-none"):
            latest = usual_result()
            self._change_cooling(state, folder)
        if latest is not None:
            path = folder / "Results 28 December.json"
            save_profile(latest.profile, latest.spectra, path)
            pc.latest = SavedResult(latest, path)
            library = pc.cooling.library
            sound = library.add_sound(pc.latest, datetime.now() - timedelta(hours=3))
            if pc.cooling.latest is not None:
                measured = datetime.now() - timedelta(hours=1)
                library.add_cooling(pc.cooling.latest, measured, sound)
                if state.startswith("saved") or state == "cooling-earlier":
                    _add_earlier(library, latest, pc.cooling.latest.result, folder)

    def _change_cooling(self, state: DemoState, folder: Path) -> None:
        cooling = self._pc.cooling
        # With the limits of the overheat protection on a real PC.
        ask = state in ("cooling-maximum", "cooling-maximum-entered")
        (cpu, cpu_c), (gpu, gpu_c), *others = _TEMPERATURES
        self._pc.temperatures = (
            (replace(cpu, limit_c=90, maximum_c=95), cpu_c),
            (
                replace(
                    gpu,
                    identifier="/gpu-amd/0/temperature/0" if ask else gpu.identifier,
                    limit_c=85,
                    device="AMD Radeon RX 7800 XT"
                    if ask
                    else "NVIDIA GeForce RTX 4080",
                    entered_for="this card",
                    maximum_c=None if ask else 90,
                ),
                gpu_c,
            ),
            *others,
            (_DRIVE, 38.0),
        )
        if (hidden := _HIDDEN.get(state)) is not None:
            self._pc.temperatures = tuple(
                one
                for one in self._pc.temperatures
                if not one[0].identifier.startswith(hidden)
            )
        whole = example_cooling(
            {f.fan.identifier: f.fan.name for f in _FANS[:4]},
            {t.identifier: (t.name, usual) for t, usual in self._pc.temperatures},
            checked=state not in ("cooling-unchecked", "curves-unchecked"),
        )
        match state:
            case "cooling-battery":
                cooling.battery = True
            case "cooling-warm":
                self._pc.cpu_c = 84
            case "cooling-lost":
                self._pc.hangs, self._pc.gives_back = threading.Event(), False
            case "cooling-not-back":
                self._pc.gives_back = False
            case "cooling-check-failed":
                cooling.fails_check = True
            case "curves-saving":
                cooling.waits = threading.Event()
            case "curves-impossible":
                cooling.impossible = True
            case "cooling-gpu-off":
                self._pc.findings = [_off("card-temperature", "GPU")]
                self._pc.temperatures += ((_PLUGIN, 41.0),)
            case "cooling-gpu-load":
                cooling.gpu = GpuFound(separate=True, runs_load=False)
            case "cooling-gpu-ask":
                cooling.gpu = GpuFound(separate=None, runs_load=False)
            case "cooling-board" | "cooling-board-results":
                self._pc.temperatures += _BOARD
                sensors = {t.identifier: (t.name, c) for t, c in self._pc.temperatures}
                whole = example_cooling(dict(whole.fans), sensors)
            case "cooling-ram-off":
                self._pc.findings = [_off("memory", "Memory")]
            case "curves-gpu-unseen":
                whole = replace(whole, has_gpu=True)
            case "curves-again":
                cooling.current = "AcoustiCurve quiet (28 December).json"
            case "curves-other-fans":
                why = "FanControl no longer shows Front intake."
                cooling.fits.append((whole, Fit("test", (why,))))
            case "cooling-other-fan":
                why = (
                    "Rear exhaust runs at about 820 RPM at 42%. In the test it was "
                    "about 630 RPM."
                )
                cooling.fits.append((whole, Fit("check", (why,))))
            case "curves-same-fans" | "cooling-same-fans" | "saved-same-fans":
                cooling.unseen = "Rear exhaust"
            case "curves-said-same":
                cooling.unseen = "Rear exhaust"
                fans = [fan for fan in whole.fans.items() if fan[1] == cooling.unseen]
                cooling.library.remember_same_fans(fans, datetime.min)
            case "saved-in-use":
                cooling.current = f"{_EARLIER_CURVES}.json"
            case _:
                pass
        if state in (
            "cooling-unchecked",
            "cooling-results",
            "cooling-board-results",
            "cooling-limits",
            "cooling-other-fan",
            "cooling-earlier",
        ) or (state.startswith(("curves", "saved")) and state != "curves-none"):
            cooling.latest = SavedCooling(
                whole,
                folder / "Cooling 29 December.json",
                datetime.now().date(),
                datetime.now() - timedelta(minutes=5),
            )
        if state in ("cooling-check-failed", "cooling-same-fans"):
            unchecked = replace(whole, checks=(), checked={})
            cooling.latest = SavedCooling(unchecked, folder / "Cooling.json")

    def _show_cooling(self, state: DemoState) -> Iterator[Callable[[], bool]]:
        if self._pc.cooling.latest is not None:
            yield lambda: self._cooling.result is not None
        if state == "cooling-water":
            self.answer_water("yes")
        yield lambda: "Looking" not in self.cooling_page().next.note
        if state == "cooling-earlier":
            yield from self._show_saved(state)
            self.open_entry(self.saved_page().chosen)
            yield lambda: self.page == "cooling" and self.opened_line() is not None
            return
        if state.startswith("curves"):
            self.show("curves")
            yield lambda: self.curves_page().state != "making"
            if state in ("curves-saving", "curves-saved", "curves-in-use"):
                self.show_next()
                if state == "curves-saving":
                    return
                yield lambda: self.curves_page().state == "saved"
            if state == "curves-in-use":
                self.show_next()
                yield lambda: self.curves_page().state == "in-use"
            return
        self.show("cooling")
        if state == "cooling-full":
            self.choose_cooling_test("full")
        elif state in ("cooling-everyday", "cooling-soon"):
            self.record_everyday(True)
        elif state == "cooling-high":
            self.choose_level("high")
            self.set_limit("CPU", 88)
        elif state == "cooling-maximum-entered":
            self.enter_maximum("GPU", 90)
            yield lambda: self.cooling_page().maximums[0].entered_c is not None
        elif state == "cooling-limits":
            self.change_cooling_limits()
        elif state == "cooling-check-failed":
            # Below the highest that the page allows, so it can be changed.
            self.set_limit("GPU", 77)
        yield from self._run_cooling_to(state)

    def _run_cooling_to(self, state: DemoState) -> Iterator[Callable[[], bool]]:
        """There the simulated time stands nearly still, or something goes wrong."""
        cooling = self._pc.cooling

        def rear(now: CoolingProgress) -> bool:
            return now.fan == "demo/rear"

        def cools_down(now: CoolingProgress) -> bool:
            return now.stage == "cool-down"

        until: dict[DemoState, Callable[[CoolingProgress], bool]] = {
            "cooling-everyday": lambda now: now.stage == "everyday",
            "cooling-soon": lambda now: 0 < now.everyday_left_s <= 60,
            "cooling-down": cools_down,
            "cooling-running": rear,
            "cooling-check": lambda now: now.round == 2,
            "cooling-stopping": rear,
            "cooling-lost": rear,
            "cooling-stopped": rear,
            "cooling-hot": rear,
            "cooling-nothing": cools_down,
            "cooling-not-back": rear,
            "cooling-check-failed": lambda now: False,
        }
        if state not in until:
            return
        there = threading.Event()

        def arrived() -> None:
            self._pc.pace = _SLOW.get(state, 0.0005)
            if state == "cooling-hot":
                self._pc.cooling.heat.faster = 1.6
            there.set()

        self._pc.pace = 0
        cooling.until, cooling.then = until[state], arrived
        self.show_next()
        if state in ("cooling-hot", "cooling-check-failed"):
            yield lambda: not self.testing
            return
        yield there.is_set
        if state in _SLOW:
            yield lambda: self.cooling_page().time_left != ""
            return
        self.stop_test()
        if state == "cooling-lost":
            yield lambda: self.status().lamp == "lost"
        elif state != "cooling-stopping":
            yield lambda: not self.testing

    @override
    def close(self) -> None:
        if self._pc.hangs is not None:
            self._pc.hangs.set()
        super().close()

    def _go_to(self, state: DemoState) -> Iterator[Callable[[], bool]]:
        """Yields what to wait for before the next step."""
        if (before := _LIKE.get(state)) is not None:
            yield from self._go_to(before)
            self.choose_assistants(True)
            self.desk.arrived(1, "Claude Code")
            if state in _REQUESTS:
                what, given = _REQUESTS[state]
                self.desk.answer(Call(1, what, given, "Claude Code"))
            if state.startswith("request-"):
                self.desk.show_request()
            return
        yield (
            lambda: (
                (self.status().lamp == "lost" or self._fans.readings is not None)
                and self.microphone_page().state == "off"
            )
        )
        if self.fans_page().water == "ask" and state not in _ASK:
            self.answer_water("yes" if state == "fans-water" else "no")
            if state != "fans-air":
                # Somebody left these two out.
                self.tick("demo/pump", False)
                self.tick("demo/chassis", False)
        match state:
            case "microphone" | "filtered" | "measurement" | "no-signal" | "unplugged":
                yield from self._listen()
                if state == "unplugged":
                    self._pc.unplugged = True
                    yield lambda: self.microphone_page().can_retry
            case "microphone-off" | "only-virtual":
                self.show("microphone")
            case "microphone-unsure":
                self.choose_device(self._pc.microphones.index(_UNSURE))
                yield from self._listen()
            case "virtual":
                self.choose_device(len(_REAL))
                self.show("microphone")
            case "fans" | "fans-air" | "fans-water" | "fans-warm" | "ordinary-fans":
                self.show("fans")
            case "fans-none":
                for fan in self._pc.fans:
                    self.tick(fan.fan.identifier, False)
                self.show("fans")
            case "live":
                yield from self._listen()
                self.show("live")
                yield self._names_settled()
            case "live-off":
                self.show("live")
            case _ if state.startswith("recording"):
                yield from self._record(state)
            case _ if state.startswith("saved"):
                yield from self._show_saved(state)
            case "settings":
                self.show("settings")
            case "start-update" | "settings-update":
                self.allow_updates(True)
                self.check_for_update()
                yield lambda: self.update_panel().found != ""
                if state == "settings-update":
                    self.show("settings")
            case "report":
                self.open_report()
            case "report-logs":
                self.show("settings")
                self.open_report()
            case "report-saved" | "report-failed":
                self.open_report()
                downloads = self._folder / "Downloads"
                if state == "report-saved":
                    downloads.mkdir()
                self.save_report(downloads / self.report_panel().name)
                yield lambda: self.report_panel().state != "saving"
            case "fan-hums":
                self.show_fan(1)
            case "fan-pulses":
                self.show_fan(2)
            case "fan-fine":
                self.show_fan(0)
            case "same-place" | "same-place-running":
                yield from self._check_position("position-good")
                self.show("test")
                yield lambda: self.test_page().next.enabled
                self.show_next()
                if state == "same-place-running":
                    self.answer_same_place(True)
                    yield from self._hear("Background", "Being recorded")
            case "checked":
                yield from self._listen()
                self._pc.pace, self._pc.slow_room = 0, True
                self.start_test()
                yield lambda: getattr(self.check_now(), "done", False)
                self._pc.pace = 3  # it is over with the first speed that is heard
            case "test-position":
                yield from self._listen()
                self.start_test()
                yield from self._positions("Closer")
            case "before" | "before-warm" | "before-busy":
                yield from self._listen()
                self.show("test")
            case _ if state.startswith("position"):
                yield from self._check_position(state)
            case (
                "room"
                | "place"
                | "place-good"
                | "running"
                | "stopping"
                | "stopped"
                | "stopped-early"
                | "ended"
                | "ended-microphone"
                | "not-back"
            ):
                yield from self._listen()
                yield from self._run_to(state)
            case _ if state.startswith(("cooling", "curves")):
                yield from self._show_cooling(state)
            case "share-ended":
                yield from self._listen()
                yield from self._run_to("ended-microphone")
                self.open_share()
            case (
                "share"
                | "share-several"
                | "share-no-hum"
                | "share-not-clear"
                | "share-unfinished"
            ):
                self.open_share()
            case _:
                pass

    def _check_position(self, state: DemoState) -> Iterator[Callable[[], bool]]:
        yield from self._listen()
        self.show("microphone")
        self.check_position()

        def check() -> PositionCheck:
            now = self.microphone_page().check
            assert now is not None
            return now

        if state in ("position-first", "position-air", "position-ready"):
            says = {"position-air": "Air is", "position-ready": "good spot"}
            yield from self._positions(says.get(state, "Closer"))
            return
        if state == "position-moved":
            yield lambda: check().title == "Recording the fans"
            self._pc.far_db = _RATHER_FAR_DB
            yield lambda: check().text.startswith("The sound changed")
            yield from self._positions("Closer")
            return
        if state == "position-full-speed":
            yield lambda: check().title == "Recording the fans"
            yield from self._hear("Fans", "tone")
            return
        if state == "position-cooling":
            yield lambda: check().title == "Cooling your PC"
            yield from self._hear("Fans", "tone")
            return
        if state == "position-running":
            yield from self._hear("Fans", "tone")
            self._pc.pace, self._pc.slow_room = 0.05, True
            yield from self._says("Airflow", "No sign")
            return
        if state in ("position-place", "position-bad"):
            yield lambda: check().place is not None
            if state == "position-place":
                self._pc.pace = 1
                yield lambda: "closer" in getattr(check().place, "advice", "")
                return
            self.stop_test()
        yield lambda: not self.testing

    def _positions(self, advice: str) -> Iterator[Callable[[], bool]]:
        """Until the page says this while people position the microphone."""

        def position() -> PlaceNow | None:
            now = self.check_now()
            return None if now is None else now.position

        yield lambda: getattr(position(), "starts", "") != ""
        self._pc.pace = 1
        settled = self._names_settled()
        # A good place does not wait for the names.
        yield (
            lambda: (
                (settled() or self._pc.in_air or getattr(position(), "good", False))
                and advice in getattr(position(), "advice", "")
            )
        )

    def _hear(self, name: str, text: str) -> Iterator[Callable[[], bool]]:
        """Until the check says this, at the pace of a real one from now on."""
        self._pc.pace = 1
        yield from self._says(name, text)

    def _names_settled(self) -> Callable[[], bool]:
        """Whether the names in the live spectrum are of what is heard now: the fans
        have kept their speeds for a while, and each name has a peak."""
        before: Mapping[str, float] = {}
        since = self._pc.clock()

        def settled() -> bool:
            nonlocal before, since
            frame, percents = self._microphones._live, self._pc.percents()
            if percents != before or (self.testing and self._pc.pace < 1):
                before, since = percents, self._pc.clock()
            if frame is None or self._pc.clock() - since < _SETTLED_S:
                return False
            named = (one.looks for one in frame.heard if one.place is not None)
            return all(
                looks[-1][1]
                and sum(there for _, there in looks) >= _STILL_THERE * len(looks)
                for looks in named
            )

        return settled

    def _says(self, name: str, text: str) -> Iterator[Callable[[], bool]]:
        settled = self._names_settled()

        def says() -> bool:
            now = self.check_now()
            if not settled() or now is None:
                return False
            chart = self.check_chart()
            drawn = chart is not None and len(chart.peaks.across) > 0
            return drawn == now.has_full and any(
                line.name == name and text in line.text for line in now.lines
            )

        yield says

    def _show_saved(self, state: DemoState) -> Iterator[Callable[[], bool]]:
        if state != "saved-none":
            yield lambda: self._cooling.result is not None
        self.show("saved")
        yield lambda: not self.saved_page().looking and self.saved_page().config != ""
        if state == "saved-none":
            return
        if state != "saved-same-fans":
            yield lambda: all(
                row.marks for row in self.saved_page().rows if row.kind != "Sound test"
            )
        rows = self.saved_page().rows
        kind = "Cooling test" if state in ("saved", "cooling-earlier") else "Curves"
        earlier = [row for row in rows if row.kind == kind]
        self.choose_entry(earlier[-1 if state == "saved-other-fans" else 0].key)
        if state in ("saved", "cooling-earlier"):
            self.choose_entry(earlier[1].key)
        elif state == "saved-use":
            self.ask_to_use(True)
        elif state == "saved-same-fans":
            yield (
                lambda: getattr(self.saved_page().choice, "same_fans", None) is not None
            )

    def _record(self, state: DemoState) -> Iterator[Callable[[], bool]]:
        self.show("recording")
        if state == "recording-off":
            return
        self.record_sensors(True)
        mark = "problem" if state == "recording-stopped" else "good"
        yield lambda: getattr(self.recording_page().message, "mark", "") == mark
        if state == "recording-stopped":
            return
        yield lambda: self.recording_page().has_data
        if state == "recording-exported":
            self.choose_period("averages")
            self.export_sensors(self._folder / self.recording_page().file_name)
            yield lambda: self.recording_page().news is not None
        elif state == "recording-delete":
            self.ask_to_delete(True)

    def _listen(self) -> Iterator[Callable[[], bool]]:
        self.show("microphone")
        self.start_microphone()
        if self._pc.muted:
            yield lambda: self._microphones.why_not_ready() is not None
            yield lambda: self.microphone_page().message.mark == "problem"
        else:
            tapped = ("good", "problem")
            yield lambda: self.microphone_page().message.mark in tapped

    def _run_to(self, state: DemoState) -> Iterator[Callable[[], bool]]:
        self._pc.pace = 1 if state == "stopped-early" else 0
        self.start_test()
        if state == "stopped-early":
            self.stop_test()
            yield lambda: not self.testing
            return
        if state == "room":
            yield lambda: self.test_page().title == "Selected fans stopped"
            self._pc.pace = 1
            return
        if state == "ended":
            yield lambda: self.test_page().title == "Measuring Rear exhaust at 50%"
            self._pc.cpu_c = 84
            yield lambda: not self.testing
            self._pc.cpu_c = 45
            return
        if state == "ended-microphone":
            yield lambda: self.test_page().place is not None
            yield lambda: not self.testing
            return
        if state in ("place", "place-good"):
            yield lambda: self.test_page().place is not None
            self._pc.pace = 1
            if state == "place-good":
                self._pc.far_db = 0

            def arrived() -> bool:
                now = self.test_page().place
                if now is None or state == "place-good":
                    return now is not None and now.good
                return "closer" in now.advice

            yield arrived
            return
        yield lambda: self.test_page().title == "Measuring Rear exhaust at 50%"
        self._pc.pace = 1
        if state == "not-back":
            self._pc.gives_back = False
            self.ask_to_close()
            yield lambda: not self.testing
            return
        if state == "running":
            # The title comes before the first reading at this speed.
            yield lambda: self.test_page().fans[1].message.text.endswith(" 750 RPM")
            return
        self.stop_test()
        if state == "stopped":
            yield lambda: not self.testing


def main(argv: Sequence[str] | None = None) -> int:
    from .window import show_pages

    states: tuple[DemoState, ...] = get_args(DemoState.__value__)
    given = sys.argv[1:] if argv is None else argv
    state = next((s for s in states if [s] == list(given)), None)
    if given and state is None:
        print(f"The states are: {', '.join(states)}", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        return show_pages(DemoSession(folder, state or "start"), folder)


if __name__ == "__main__":
    sys.exit(main())
