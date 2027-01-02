"""A simulated PC: fans with inertia, and a microphone that hears them."""

import math
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
from synth import RATE, fan_audio, room_rumble

from acousticurve.dsp.arrays import Floats
from acousticurve.fancontrol.model import (
    Fan,
    FanControlError,
    Finding,
    PossiblePump,
    Readings,
    Temperature,
    UnusedHeader,
)
from acousticurve.measure.soundtest import CheckedPlace

_COMMAND_DELAY_S = 1.5
_INERTIA_S = 1.2
_TICK_S = 0.05
_SLOWEST_RPM = 60


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        assert seconds > 0
        self.now += seconds


@dataclass
class SimulatedFan:
    fan: Fan
    blades: int = 9
    full_rpm: float = 1500
    hums_at: tuple[float, float] | None = None
    """From this percent to that, the blade tone is 15 dB louder."""
    rattles: Mapping[float, float] = field(default_factory=dict)
    """A fixed tone in Hz at some percents."""
    never_stops: bool = False
    stuck_rpm: float | None = None
    """It runs at this speed whatever it is asked for, while FanControl shows what it
    asked."""
    starts_at: float = 35
    stops_below: float = 12
    """Percent. One that turns goes on at speeds at which it would not start."""
    percent: float = 40
    rpm: float = 600
    inertia_s: float = _INERTIA_S
    starts_after_s: float = 0
    """Of a speed at which it starts. Real ones show 0 rpm for some seconds."""
    waited_s: float = 0
    slew: float | None = None
    """Percent a second, if the board changes only so fast what the fan really gets."""
    duty: float = 40
    held_at: float | None = None
    """It shows and gets this percent, whatever it is asked for below it."""

    @property
    def speed_percent(self) -> float:
        return self.rpm / self.full_rpm * 100


@dataclass(frozen=True)
class Heat:
    """A processor that warms its cooler, which all the fans together cool."""

    watts: float = 55
    joules_per_c: float = 900
    room_c: float = 25
    still_w_per_c: float = 0.3
    """Without any fan."""
    fans_w_per_c: float = 2.5
    """More with all of them at full speed."""


class FakeLink:
    """FanControl, with a clock that only moves when the test does."""

    def __init__(self, clock: Clock, fans: Sequence[SimulatedFan]) -> None:
        self.simulated = {f.fan.identifier: f for f in fans}
        self.guard: Callable[[str, float], float] = lambda fan, percent: percent
        """What a fan really gets when it is asked for a percent."""
        self.commands: list[tuple[float, str, float]] = []
        self.begun: tuple[tuple[str, ...], float] | None = None
        self.holds_others = False
        self.ended = 0
        self.ended_at = 0.0
        """By the real clock."""
        self.fails_at: int | None = None
        """The command that finds FanControl gone."""
        self.frozen = False
        """FanControl's own loop hangs: it answers, but nothing moves any more."""
        self.never_ends = False
        """FanControl does not switch back at the end."""
        self.ends_late = False
        """Not at the first attempt."""
        self.guarded = True
        self.card: SimulatedFan | None = None
        """A graphics card's fan, which FanControl shows but cannot set."""
        self.usage: dict[str, float | None] = {}
        self.power_w: dict[str, float | None] = {}
        self.cpu_c = 45.0
        """The guard starts at 80."""
        self.heat: Heat | None = None
        """Without it, the processor stays as warm as it is."""
        self.load_w: Callable[[float], float] = lambda now: 0.0
        """What a program makes the processor take on top, at this time."""
        self.warmest_c = 0.0
        self._asked: dict[str, float] = {}
        self.read_at: list[float] = []
        self._clock = clock
        self._time = clock.now
        # The test reads while the microphone records on another thread.
        self._lock = threading.Lock()
        self._pending: list[tuple[float, str, float]] = []

    def fans(self) -> list[Fan]:
        return [f.fan for f in self.simulated.values()]

    def temperatures(self) -> list[Temperature]:
        return [
            Temperature("/amdcpu/0/temperature/0", "Some CPU Package", 90, self.guarded)
        ]

    def unused_headers(self) -> list[UnusedHeader]:
        return []

    def possible_pumps(self) -> list[PossiblePump]:
        return []

    def findings(self) -> list[Finding]:
        return []

    def uses_fahrenheit(self) -> bool:
        return False

    def read(self) -> Readings:
        if self.frozen:
            raise FanControlError("FanControl has stopped responding.")
        self.read_at.append(self._clock.now)
        self.catch_up()
        fans = self.simulated.items()
        return Readings(
            {i: f.rpm if f.fan.has_speed_signal else None for i, f in fans},
            {i: f.percent for i, f in fans},
            {"/amdcpu/0/temperature/0": self.cpu_c},
            dict(self.power_w),
            dict(self.usage),
            {} if self.card is None else {self.card.fan.name: self.card.rpm},
        )

    @property
    def restart_covered(self) -> bool:
        return True

    def begin(
        self,
        fans: Sequence[str],
        percent: float,
        *,
        hold_others: bool = False,
        air_cooled: bool = False,
        cancelled: threading.Event | None = None,
    ) -> None:
        self.begun = (tuple(fans), percent)
        self.holds_others = hold_others
        for fan in fans:
            self.set_percent(fan, percent)

    def set_percent(self, fan: str, percent: float) -> None:
        assert self.begun is not None and fan in self.begun[0]
        if len(self.commands) == self.fails_at:
            raise FanControlError("FanControl was closed.")
        self.commands.append((self._clock.now, fan, percent))
        due = self._clock.now + _COMMAND_DELAY_S
        self._pending.append((due, fan, self.guard(fan, percent)))

    def end(self, on_trouble: Callable[[], None] | None = None) -> None:
        self.ended += 1
        self.ended_at = time.monotonic()
        if (self.never_ends or self.ends_late) and on_trouble is not None:
            on_trouble()
        if self.never_ends:
            raise FanControlError("Your fans are still on the test settings.")

    def turning(self) -> list[SimulatedFan]:
        """Every fan in the PC."""
        fans = list(self.simulated.values())
        if self.card is not None and not any(f is self.card for f in fans):
            fans.append(self.card)
        return fans

    def catch_up(self) -> None:
        """Move every fan on to the present."""
        with self._lock:
            while self._time < self._clock.now:
                self._time += _TICK_S
                while self._pending and self._pending[0][0] <= self._time:
                    _, fan, percent = self._pending.pop(0)
                    self._asked[fan] = percent
                    held = self.simulated[fan].held_at or 0
                    self.simulated[fan].percent = max(percent, held)
                if self.heat is not None:
                    self._warm(self.heat)
                for f in self.turning():
                    percent = max(f.percent, 15) if f.never_stops else f.percent
                    if f.slew is not None:
                        most = f.slew * _TICK_S
                        f.duty += max(-most, min(most, percent - f.duty))
                        percent = f.duty
                    needed = f.stops_below if f.rpm else f.starts_at
                    target = percent / 100 * f.full_rpm if percent >= needed else 0
                    f.waited_s = f.waited_s + _TICK_S if target and not f.rpm else 0
                    if 0 < f.waited_s < f.starts_after_s:
                        target = 0
                    if f.stuck_rpm is not None:
                        target = f.rpm = f.stuck_rpm
                    f.rpm += (target - f.rpm) * (1 - math.exp(-_TICK_S / f.inertia_s))
                    if target == 0 and f.rpm < _SLOWEST_RPM:
                        f.rpm = 0

    def _warm(self, heat: Heat) -> None:
        turning = [f.speed_percent / 100 for f in self.turning()]
        cooling = heat.still_w_per_c
        cooling += heat.fans_w_per_c * sum(turning) / len(turning)
        lost_w = cooling * (self.cpu_c - heat.room_c)
        taken_w = heat.watts + self.load_w(self._time)
        self.cpu_c += (taken_w - lost_w) / heat.joules_per_c * _TICK_S
        self.warmest_c = max(self.warmest_c, self.cpu_c)
        guard = min(max((self.cpu_c - 80) * 10, 0), 100)
        for fan, asked in self._asked.items():
            self.simulated[fan].percent = max(asked, guard)


class FakeMicrophone:
    name = "Desk Mic"
    mode = "exclusive"

    def __init__(self, link: FakeLink, clock: Clock) -> None:
        self.takes = 0
        self.looks = 0
        """Short pieces, for which nobody waits in silence: they are no takes."""
        self.sound: Callable[[Floats, bool], Floats] = lambda samples, _look: samples
        """What else happens to the sound of a take or a look."""
        self.spoiled: set[int] = set()
        """Takes, counted from 0, in which somebody talks."""
        self.repeats = True
        """Long takes do not get noises of their own: that took most of the time of a
        simulated test. No two that follow each other are alike."""
        self.volume = 1.0
        self.near = 1.0
        """How loud the fans are in its place."""
        self.room = 1.0
        """How loud everything else is, and the microphone's own hiss with it."""
        self.air_con = False
        """It is loud at low pitches, and hardly at high ones."""
        self._later: list[tuple[int, Callable[[], None]]] = []
        self._looked: list[tuple[int, Callable[[], None]]] = []
        self.heard: list[dict[str, float]] = []
        """The speed of each fan in rpm, for each take."""
        self.meanwhile: Callable[[], object] = lambda: None
        """Called twice a second while it records. A real PC is read then."""
        self._link = link
        self._clock = clock

    def after(self, takes: int, act: Callable[[], None]) -> None:
        self._later.append((self.takes + takes, act))

    def after_looks(self, looks: int, act: Callable[[], None]) -> None:
        self._looked.append((self.looks + looks, act))

    def record(self, seconds: float) -> tuple[Floats, int]:
        is_look = seconds <= 1
        number = self.looks if is_look else self.takes
        for due, act in self._looked if is_look else self._later:
            if due == number:
                act()
        self._link.catch_up()
        fans = self._link.simulated
        if not is_look:
            self.heard.append({i: f.rpm for i, f in fans.items()})
        whole = max(int(seconds), 1)
        again = self.repeats and whole > 1
        own, rumbles, turning = (4, 5, 3) if again else (1000, 1000, 100)
        sound = fan_audio(2, seed=1000 + number % own, seconds=whole)
        sound += room_rumble(2000 + number % rumbles, len(sound))
        sound *= self.room
        if self.air_con:
            sound += _air_con(3000 + number % own, len(sound))
        for nth, f in enumerate(self._link.turning()):
            if f.rpm > 0:
                sound += self.near * _sound(f, 100 * nth + number % turning, whole)
        sound = sound[: round(seconds * RATE)]
        sound = self.sound(sound, is_look)
        if is_look:
            self.looks += 1
        else:
            if self.takes in self.spoiled:
                sound[: len(sound) // 3] *= 30
            self.takes += 1
        ends = self._clock.now + seconds
        while self._clock.now < ends:
            self._clock.now = min(self._clock.now + 0.5, ends)
            self._link.catch_up()
            self.meanwhile()
        return sound * self.volume, RATE


@lru_cache(maxsize=8)
def _air_con(seed: int, n: int) -> Floats:
    noise = np.fft.rfft(np.random.default_rng(seed).normal(size=n))
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    return np.fft.irfft(noise / (1 + (freqs / 600) ** 2), n) * 2e-2


def _sound(f: SimulatedFan, seed: int, seconds: int) -> Floats:
    low, high = f.hums_at or (math.inf, math.inf)
    hums = low - 1 <= f.speed_percent <= high + 1
    sound = fan_audio(
        f.rpm,
        seed=seed,
        blades=f.blades,
        seconds=seconds,
        bumps={1: 15.0} if hums else {},
    )
    time = np.arange(len(sound)) / RATE
    for percent, freq in f.rattles.items():
        if abs(f.speed_percent - percent) < 1:
            sound += 3e-3 * np.sin(2 * np.pi * freq * time)
    return sound


def nobody_checks(*given: object) -> CheckedPlace:
    """For a PC on which the position is only checked by the test itself."""
    raise AssertionError("nobody asked for a check of the position")


def simulated_fan(
    name: str, *, identifier: str | None = None, has_speed_signal: bool = True
) -> SimulatedFan:
    return SimulatedFan(
        Fan(identifier or f"/{name.lower()}", name, has_speed_signal, maybe_pump=False)
    )
