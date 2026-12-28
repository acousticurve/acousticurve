"""The window without hardware: simulated fans, one of which hums.

Run it with: python -m acousticurve.ui.demo
"""

import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..analysis import FanResult, Recording, Step, analyse_fan, record
from ..audio.devices import InputDevice
from ..dsp.arrays import Floats
from ..dsp.spectrum import Spectrum
from ..fancontrol.model import (
    Fan,
    FanLink,
    Readings,
    Temperature,
    UnusedHeader,
)
from ..measure.model import (
    Progress,
    SoundTestError,
    SoundTestPlan,
    SoundTestResult,
    Stage,
)
from ..profile.store import Profile, save_profile
from .services import LiveMicrophone, OnBlock, Services

_RATE = 48000
_BLOCK_S = 0.1
_NOISE_S = 11
_BLADES = 9


@dataclass(frozen=True)
class _DemoFan:
    fan: Fan
    full_rpm: int
    everyday_percent: float
    second_fan: float | None = None
    """How much faster a second fan on this header turns."""
    hums_at: tuple[float, float] | None = None


_FANS = (
    _DemoFan(
        Fan("demo/intake", "Front intake", True, False), 1400, 30, second_fan=1.012
    ),
    _DemoFan(Fan("demo/cpu", "CPU cooler", True, False), 1800, 40),
    _DemoFan(Fan("demo/exhaust", "Exhaust", True, False), 1500, 50, hums_at=(45, 55)),
    _DemoFan(Fan("demo/pump", "AIO pump", True, True), 2800, 100),
)
_TEMPERATURES = (
    (Temperature("demo/cpu-temp", "CPU", 85), 46.0),
    (Temperature("demo/gpu-temp", "Graphics card", 80), 41.0),
)


class _Pc:
    """The simulated PC: what FanControl sets and the microphone hears."""

    def __init__(self) -> None:
        self.taken: dict[str, float] = {}

    def percents(self) -> dict[str, float]:
        everyday = {f.fan.identifier: f.everyday_percent for f in _FANS}
        return everyday | self.taken


class _DemoLink:
    def __init__(self, pc: _Pc) -> None:
        self._pc = pc

    def fans(self) -> list[Fan]:
        return [f.fan for f in _FANS]

    def unused_headers(self) -> list[UnusedHeader]:
        return [UnusedHeader("demo/unused", "System Fan #3")]

    def temperatures(self) -> list[Temperature]:
        return [t for t, _ in _TEMPERATURES]

    def uses_fahrenheit(self) -> bool:
        return False

    def read(self) -> Readings:
        percents = self._pc.percents()
        drift = float(np.sin(time.monotonic() / 5))
        return Readings(
            {
                f.fan.identifier: f.full_rpm * percents[f.fan.identifier] / 100
                for f in _FANS
            },
            percents,
            {t.identifier: usual + drift for t, usual in _TEMPERATURES},
        )

    def begin(self, fans: Sequence[str], percent: float) -> None:
        self._pc.taken = dict.fromkeys(fans, percent)

    def set_percent(self, fan: str, percent: float) -> None:
        self._pc.taken = self._pc.taken | {fan: percent}

    def end(self) -> None:
        self._pc.taken = {}


class _Sound:
    """The PC's sound, continuing from block to block."""

    def __init__(self, seed: int) -> None:
        rng = np.random.default_rng(seed)
        size = _NOISE_S * _RATE
        falling = np.sqrt(1 + np.fft.rfftfreq(size, 1 / _RATE) / 300)

        def noise() -> Floats:
            return np.fft.irfft(np.fft.rfft(rng.normal(size=size)) / falling, size)

        self._room = noise()
        self._air = {f.fan.identifier: noise() for f in _FANS}
        self._at = 0
        self._phases: dict[tuple[str, float, int], float] = {}

    def render(self, count: int, percents: Mapping[str, float]) -> Floats:
        where = (self._at + np.arange(count)) % len(self._room)
        self._at += count
        samples: Floats = 1e-3 * self._room[where]
        for fan in _FANS:
            percent = percents[fan.fan.identifier]
            if percent == 0 or fan.fan.maybe_pump:
                continue
            strength = (fan.full_rpm * percent / 100 / 1500) ** 2.5
            samples += 2e-2 * strength * self._air[fan.fan.identifier][where]
            for ratio in (1.0, fan.second_fan):
                if ratio is not None:
                    samples += self._blades(count, fan, percent, ratio, strength)
        return samples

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
    mode = "exclusive"
    rate = _RATE
    error: str | None = None

    def __init__(
        self, device: InputDevice, on_block: OnBlock, pc: _Pc, pace: float
    ) -> None:
        self.name = device.name
        self._on_block = on_block
        self._pc = pc
        self._pace = pace
        self._recorded = _Sound(seed=2)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._play, daemon=True)
        self._thread.start()

    def record(self, seconds: float) -> tuple[Floats, int]:
        time.sleep(seconds * self._pace)
        count = int(seconds * _RATE)
        return self._recorded.render(count, self._pc.percents()), _RATE

    def stop(self) -> None:
        self._stop.set()
        self._thread.join()

    def _play(self) -> None:
        sound = _Sound(seed=1)
        count = int(_BLOCK_S * _RATE)
        while not self._stop.wait(_BLOCK_S):
            self._on_block(sound.render(count, self._pc.percents()), False)


def demo_services(folder: Path, pace: float = 0.05) -> Services:
    """folder: for settings and results. pace: 1 records as slowly as a real test."""
    pc = _Pc()
    devices = [
        InputDevice(1, "Microphone (HD Webcam)", 1, _RATE),
        InputDevice(2, "Headset Microphone (USB)", 1, _RATE),
    ]

    def open_microphone(device: InputDevice, on_block: OnBlock) -> LiveMicrophone:
        return _DemoMicrophone(device, on_block, pc, pace)

    def save(result: SoundTestResult) -> Path:
        path = folder / "demo-result.json"
        save_profile(result.profile, result.spectra, path)
        return path

    return Services(
        list_microphones=lambda: devices,
        refresh_microphones=lambda: devices,
        open_microphone=open_microphone,
        connect=lambda: _DemoLink(pc),
        run_sound_test=_run_sound_test,
        save_profile=save,
        settings_path=folder / "settings.json",
    )


def _run_sound_test(
    link: FanLink,
    microphone: LiveMicrophone,
    plan: SoundTestPlan,
    on_progress: Callable[[Progress], None],
    cancelled: threading.Event,
) -> SoundTestResult:
    """A short stand-in for the real test: the same order, without its checks."""
    names = {f.identifier: f.name for f in link.fans()}
    total = 1 + len(plan.fans) * (1 + len(plan.percents))
    done = 0
    spectra: dict[str, Spectrum] = {}

    def listen(stage: Stage, message: str, key: str, seconds: float) -> Recording:
        nonlocal done
        if cancelled.is_set():
            raise SoundTestError("Test stopped. Your fans are back to normal.")
        on_progress(Progress(stage, message, done, total))
        recording = record(*microphone.record(seconds))
        spectra[key] = recording.spectrum
        done += 1
        return recording

    try:
        link.begin(plan.fans, 0)
        room = listen("room", "Listening to the room", "room", plan.room_s)
        results: list[FanResult] = []
        for fan in plan.fans:
            name = names[fan]
            for other in plan.fans:
                link.set_percent(other, 0 if other == fan else plan.hold_percent)
            others = listen(
                "background",
                f"Listening without {name}",
                f"{name}/reference",
                plan.record_s,
            )
            steps: list[Step] = []
            for percent in plan.percents:
                link.set_percent(fan, percent)
                heard = listen(
                    "step",
                    f"{name} at {percent:g} %",
                    f"{name}/{percent:g}",
                    plan.record_s,
                )
                steps.append(Step(percent, link.read().rpm[fan], heard))
            results.append(analyse_fan(name, fan, steps, room, others))
    finally:
        link.end()
    kind = plan.microphone_kind
    return SoundTestResult(
        Profile(microphone.name, kind, microphone.mode, None, results), spectra
    )


def main() -> int:
    from .window import run_window

    with tempfile.TemporaryDirectory() as folder:
        return run_window(demo_services(Path(folder)))


if __name__ == "__main__":
    sys.exit(main())
