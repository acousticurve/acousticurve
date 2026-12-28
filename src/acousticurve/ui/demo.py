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
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Literal, get_args, override

import numpy as np

from ..analysis import FanResult, StepResult
from ..audio.capture import MicrophoneError
from ..audio.devices import InputDevice
from ..dsp.arrays import Floats
from ..dsp.badspeeds import BadRange, FixedTone
from ..dsp.pulsing import Pulse
from ..dsp.spectrum import Spectrum, compute_spectrum
from ..dsp.thresholds import Thresholds
from ..dsp.tones import Tone
from ..fancontrol.model import (
    Fan,
    FanControlError,
    FanLink,
    Finding,
    Readings,
    Temperature,
    UnusedHeader,
    WrongFanControlError,
)
from ..fancontrol.warmth import too_warm
from ..measure.heat_history import HeatHistory, HeatLog, PhaseKind
from ..measure.model import Progress, SoundTestPlan, SoundTestResult
from ..measure.soundtest import SoundTest
from ..profile.store import FanToTest, Profile, save_profile
from ..report import save_report
from .services import LiveMicrophone, OnBlock, SavedResult, Services
from .session import Session

type DemoState = Literal[
    "start",
    "no-fancontrol",
    "old-fancontrol",
    "too-warm",
    "no-cpu",
    "microphone",
    "microphone-off",
    "microphone-unsure",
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
    "settings",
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
]

_RATE = 48000
_BLOCK_S = 0.1
_NOISE_S = 11
_BLADES = 9
_WARMS_C = 22.0
"""So much warmer does the CPU get in the end while all fans stand still."""
_WARMS_S = 45.0
_GUARD_PERCENT = 60.0
_TAP_AFTER_BLOCKS = 40
_FAR_DB = 31.0
"""The fans then stand out from the room by a few dB."""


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
    _DemoFan(Fan("demo/pump", "AIO pump", True, True), 2800, 100),
    _DemoFan(Fan("demo/chassis", "Chassis Fan 4", False, True), 1200, 60),
)
_ORDINARY_FANS = (
    _DemoFan(Fan("demo/1", "Fan #1", True, False), 1800, 38),
    _DemoFan(Fan("demo/2", "Fan #2", True, False), 1500, 42, hums_at=(45, 55)),
    _DemoFan(Fan("demo/3", "Fan #3", False, False), 1400, 35),
)
"""As FanControl names them itself, one of them without a speed signal."""
_CPU = Temperature("demo/cpu-temp", "CPU package", 85)
_TEMPERATURES = (
    (_CPU, 45.0),
    (Temperature("demo/gpu-temp", "GPU core", 80), 40.0),
    (Temperature("demo/memory/1", "Memory module 1", 70), 42.0),
    (Temperature("demo/memory/2", "Memory module 2", 70), 41.0),
)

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
    unplugged: bool = False
    gives_back: bool = True
    """Whether FanControl switches back at the end of a test."""
    latest: SavedResult | None = None
    taken: dict[str, float] = field(default_factory=dict)
    _skipped_s: float = 0.0
    _warmer_c: float = 0.0
    _warmed_at: float | None = None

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


def _nearer(warmer_c: float, slow: float, seconds: float) -> float:
    """slow: 0 with the fans at full speed, 1 with all of them off."""
    goal = _WARMS_C * slow
    return goal + (warmer_c - goal) * math.exp(-seconds / _WARMS_S)


class _DemoLink:
    restart_covered = True

    def __init__(self, pc: DemoPc) -> None:
        self._pc = pc

    def fans(self) -> list[Fan]:
        return [f.fan for f in self._pc.fans]

    def unused_headers(self) -> list[UnusedHeader]:
        return [
            UnusedHeader(f"demo/unused/{i}", f"System Fan #{i}")
            for i in self._pc.unused
        ]

    def temperatures(self) -> list[Temperature]:
        return [t for t, _ in self._pc.temperatures]

    def findings(self) -> list[Finding]:
        return []

    def uses_fahrenheit(self) -> bool:
        return False

    def read(self) -> Readings:
        percents = self._pc.percents()
        usual = {t.identifier: value for t, value in self._pc.temperatures}
        cpu_c = self._pc.cpu_c
        if cpu_c is not None and self._pc.taken:
            cpu_c += self._pc.warmer_c()
        return Readings(
            {
                f.fan.identifier: f.full_rpm * percents[f.fan.identifier] / 100
                if f.fan.has_speed_signal
                else None
                for f in self._pc.fans
            },
            percents,
            usual | {_CPU.identifier: cpu_c},
            {"cpu": 38.0, "gpu": 21.0},
            {"cpu": self._pc.cpu_percent, "gpu": 2.0},
            {"Graphics card fan": 0.0},
        )

    def begin(
        self,
        fans: Sequence[str],
        percent: float,
        *,
        hold_others: bool = False,
        air_cooled: bool = False,
        cancelled: threading.Event | None = None,
    ) -> None:
        self._pc.taken = dict.fromkeys(fans, percent)

    def set_percent(self, fan: str, percent: float) -> None:
        self._pc.taken = self._pc.taken | {fan: percent}

    def end(self, on_trouble: Callable[[], None] | None = None) -> None:
        if not self._pc.gives_back:
            raise FanControlError(
                "Your fans are still on the test settings and may be standing still. "
                "Start FanControl now, or choose your config Quiet.json there."
            )
        self._pc.taken = {}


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
        self._air = {f.fan.identifier: noise() for f in fans}
        self._at = 0
        self._phases: dict[tuple[str, float, int], float] = {}

    def render(
        self, count: int, percents: Mapping[str, float], far_db: float = 0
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
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._play, daemon=True)
        self._thread.start()

    @property
    def error(self) -> str | None:
        return f"{self.name} stopped. Was it unplugged?" if self._pc.unplugged else None

    def record(self, seconds: float) -> tuple[Floats, int]:
        self._pc.sleep(seconds)
        count = int(seconds * _RATE)
        percents = self._pc.percents()
        if self._pc.deaf:
            percents = dict.fromkeys(percents, 0.0)
        return self._recorded.render(count, percents, self._pc.far_db), _RATE

    def stop(self) -> None:
        self._stop.set()
        self._thread.join()

    def _play(self) -> None:
        """Somebody taps the desk after a few seconds."""
        sound = _Sound(self._pc.fans, seed=1)
        count = int(_BLOCK_S * _RATE)
        played = 0
        while not self._stop.wait(_BLOCK_S):
            samples = sound.render(count, self._pc.percents())
            played += 1
            if played == _TAP_AFTER_BLOCKS:
                samples[: count // 4] *= 40
            self._on_block(samples * (not self._pc.muted), False)


def demo_services(
    folder: Path, pace: float = 0.05, pc: DemoPc | None = None
) -> Services:
    """folder: for settings and results. pace: 1 records as slowly as a real test."""
    pc = pc or DemoPc(pace=pace)

    def open_microphone(device: InputDevice, on_block: OnBlock) -> LiveMicrophone:
        if pc.unplugged:
            raise MicrophoneError(f"Could not open {device.name}. Is it plugged in?")
        return _DemoMicrophone(device, on_block, pc)

    def connect() -> FanLink:
        if pc.fancontrol == "missing" or (pc.taken and not pc.gives_back):
            raise FanControlError("FanControl isn't running. Start it, then try again.")
        if pc.fancontrol == "old":
            raise WrongFanControlError(
                "Your FanControl is too old for AcoustiCurve. Update it and try again."
            )
        return _DemoLink(pc)

    def run_sound_test(
        link: FanLink,
        microphone: LiveMicrophone,
        plan: SoundTestPlan,
        on_progress: Callable[[Progress], None],
        cancelled: threading.Event,
    ) -> SoundTestResult:
        test = SoundTest(link, microphone, plan, Thresholds(), pc.clock, pc.sleep)
        return test.run(on_progress, cancelled)

    def save(result: SoundTestResult, path: Path | None) -> Path:
        path = path or folder / "Results 28 December.json"
        save_profile(result.profile, result.spectra, path)
        return path

    return Services(
        list_microphones=lambda: list(pc.microphones),
        refresh_microphones=lambda: list(pc.microphones),
        open_microphone=open_microphone,
        connect=connect,
        run_sound_test=run_sound_test,
        save_profile=save,
        load_latest=lambda: pc.latest,
        save_report=lambda place, result, said: save_report(
            place, folder, result, said
        ),
        settings_path=folder / "settings.json",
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
        ),
        _heard(),
    )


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


_ASK: tuple[DemoState, ...] = ("fans", "ordinary-fans")
"""They show the question about the CPU's cooler. All others have an answer."""


class DemoSession(Session):
    """Goes to one of the design's states by itself, and stays there."""

    def __init__(self, folder: Path, state: DemoState = "start") -> None:
        self.arrived = False
        self._pc = DemoPc()
        self._folder = folder
        self._change_pc(state, folder)
        super().__init__(demo_services(folder, pc=self._pc), self._pc.clock)
        self._way = self._go_to(state)
        self._waits_for: Callable[[], bool] = lambda: True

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
            case "place" | "place-good":
                pc.far_db = _FAR_DB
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
                cpu, rear, front, *_ = result.profile.fans
                usual = [cpu, rear, front, _made_up(_FANS[3], _QUIET, 30)]
                latest = replace(result, profile=replace(result.profile, fans=usual))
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
            case _:
                pass
        if latest is not None:
            path = folder / "Results 28 December.json"
            save_profile(latest.profile, latest.spectra, path)
            pc.latest = SavedResult(latest, path)

    def _go_to(self, state: DemoState) -> Iterator[Callable[[], bool]]:
        """Yields what to wait for before the next step."""
        yield (
            lambda: (
                (self.status().lamp == "lost" or self._fans.readings is not None)
                and self.microphone_page().state == "off"
            )
        )
        if self.fans_page().water == "ask" and state not in _ASK:
            self.answer_water("yes" if state == "fans-water" else "no")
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
            case "live-off":
                self.show("live")
            case "settings":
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
            case "before" | "before-warm" | "before-busy":
                yield from self._listen()
                self.show("test")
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
            yield lambda: self.test_page().title == "The tested fans are off"
            self._pc.pace = 1
            return
        if state == "ended":
            yield lambda: self.test_page().title == "Listening to Rear exhaust at 50 %"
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
        yield lambda: self.test_page().title == "Listening to Rear exhaust at 50 %"
        self._pc.pace = 1
        if state == "not-back":
            self._pc.gives_back = False
            self.ask_to_close()
            yield lambda: not self.testing
            return
        if state != "running":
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
