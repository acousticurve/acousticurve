"""A PC with fans, loads and temperatures, and a clock that only moves in sleep."""

import math
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from acousticurve.fancontrol.model import (
    Fan,
    Finding,
    Readings,
    Temperature,
    UnusedHeader,
)
from acousticurve.measure.cooling_model import HeatSource, Load

FULL = 100.0
_WARMER_PER_WATT = 0.15
FANS = {"front": "Front intakes", "rear": "Exhaust", "floor": "Floor intake"}


@dataclass(frozen=True)
class Part:
    """Something hot: a chip that warms in seconds, on a cooler that takes minutes."""

    name: str
    chip: Mapping[Load, float]
    """Degrees the chip is above its cooler."""
    cooler: Mapping[Load, float]
    """Degrees the cooler is above the room with every fan at full speed."""
    fans: Mapping[str, float]
    """Part of the cooler's rise that is added when this fan stops."""
    always: float = 0.0
    """Degrees above the room, whatever the PC does."""
    guarded: bool = True
    read_every_s: float = 1.0

    def aims(self, loads: Sequence[Load], percent: Mapping[str, float]) -> list[float]:
        slower = sum(
            share * (1 - percent[fan] / FULL) for fan, share in self.fans.items()
        )
        return [
            sum(self.chip.get(load, 0) for load in loads),
            sum(self.cooler.get(load, 0) for load in loads) * (1 + slower),
        ]


PARTS = {
    "cpu": Part("CPU", {"cpu": 20}, {"cpu": 25, "gpu": 4}, {"front": 0.2, "rear": 0.4}),
    "gpu": Part("Graphics card", {"gpu": 12}, {"gpu": 30}, {"front": 0.6}),
    "ram": Part("Memory", {"ram": 3}, {"cpu": 5, "ram": 9}, {"front": 0.3, "rear": 1}),
}
"""The floor intake changes nothing."""


@dataclass
class SimulatedPC:
    """FanControl and the loads in one, as each changes what the other shows."""

    parts: Mapping[str, Part] = field(default_factory=lambda: PARTS)
    now: float = 1000.0
    room: float = 22.0
    curve_percent: float = 40.0
    """Of every fan while the user's own config is in charge."""
    guard_percent: float = 0.0
    """The guard holds every fan at this or higher."""
    chip_s: float = 3.0
    cooler_s: float = 60.0
    can: list[Load] = field(default_factory=lambda: ["cpu", "gpu", "ram"])
    active: tuple[Load, ...] = ()
    missing: set[str] = field(default_factory=set)
    """Temperatures that show nothing."""
    stuck: dict[str, float] = field(default_factory=dict)
    """Temperatures that show this, whatever happens."""
    events: list[str] = field(default_factory=list)
    can_cover_restart: bool = True
    restart_covered: bool = False
    guard_limits: dict[str, float] = field(default_factory=dict)
    """What the test asked FanControl to guard."""
    at: dict[float, Callable[[], None]] = field(default_factory=dict)
    """What happens when the clock passes a time."""
    on_read: Callable[[], None] = lambda: None
    power: Callable[[HeatSource], float | None] | None = None
    """What FanControl shows; without it, what the loads ask for."""
    ends_at: float = 0.0
    extra_w: dict[HeatSource, float] = field(default_factory=dict)
    """What another program adds to the power, and so to the heat."""

    def __post_init__(self) -> None:
        self.percent = dict.fromkeys(FANS, self.curve_percent)
        self.heat = {part: [0.0, 0.0] for part in self.parts}
        self._shown: dict[str, tuple[float, float]] = {}
        """When each temperature was last read, and what it was."""

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        for due in [due for due in self.at if due <= self.now]:
            self.at.pop(due)()
        for key, part in self.parts.items():
            aims = part.aims(self.active, self.actual())
            aims[1] += _WARMER_PER_WATT * sum(
                watts for source, watts in self.extra_w.items() if source == key
            )
            for i, slowness in enumerate((self.chip_s, self.cooler_s)):
                share = min(seconds / slowness, 1.0)
                self.heat[key][i] += (aims[i] - self.heat[key][i]) * share

    def actual(self) -> dict[str, float]:
        return {fan: max(p, self.guard_percent) for fan, p in self.percent.items()}

    def steady(
        self, loads: Sequence[Load], percent: Mapping[str, float]
    ) -> dict[str, float]:
        """Where the temperatures end up."""
        return {
            key: self.room + part.always + sum(part.aims(loads, percent))
            for key, part in self.parts.items()
        }

    # FanLink

    def fans(self) -> list[Fan]:
        return [Fan(key, name, True, False) for key, name in FANS.items()]

    def unused_headers(self) -> list[UnusedHeader]:
        return []

    def temperatures(self) -> list[Temperature]:
        return [
            Temperature(key, part.name, 90, part.guarded, part.read_every_s)
            for key, part in self.parts.items()
        ]

    def findings(self) -> list[Finding]:
        return []

    def uses_fahrenheit(self) -> bool:
        return False

    def read(self) -> Readings:
        self.on_read()
        temperatures = {
            key: None if key in self.missing else self._temperature(key)
            for key in self.parts
        }
        shown = self.power or self.steady_power
        power = {source: shown(source) for source in ("cpu", "gpu")}
        return Readings(dict.fromkeys(FANS, 900.0), self.actual(), temperatures, power)

    def _temperature(self, key: str) -> float:
        if key in self.stuck:
            return self.stuck[key]
        part = self.parts[key]
        read_at, _ = self._shown.get(key, (-math.inf, 0))
        if self.now - read_at >= part.read_every_s:
            degrees = self.room + part.always + sum(self.heat[key])
            self._shown[key] = self.now, degrees
        return self._shown[key][1]

    def steady_power(self, source: HeatSource) -> float:
        extra = self.extra_w.get(source, 0)
        if source == "gpu":
            return extra + (300.0 if "gpu" in self.active else 15.0)
        return extra + (140.0 if "cpu" in self.active else 40.0)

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
        assert not hold_others, "their speed belongs to what is measured"
        self.events.append(f"begin {percent:.0f}")
        self.guard_limits = dict(limits or {})
        self.restart_covered = self.can_cover_restart
        for fan in fans:
            self.percent[fan] = percent

    def set_percent(self, fan: str, percent: float) -> None:
        self.events.append(f"{fan} {percent:.0f}")
        self.percent[fan] = percent

    def end(self, on_trouble: Callable[[], None] | None = None) -> None:
        self.events.append("end")
        self.percent = dict.fromkeys(FANS, self.curve_percent)

    # LoadRunner

    def available(self) -> list[Load]:
        return self.can

    def start(self, loads: Sequence[Load], seconds: float) -> None:
        self.events.append("start " + "+".join(loads))
        self.active = tuple(loads)
        self.ends_at = self.now + seconds

    def running(self) -> bool:
        return bool(self.active) and self.now < self.ends_at

    def stop(self) -> None:
        self.events.append("stop")
        self.active = ()


@dataclass
class FakeMeter:
    """Stands in for nvidia-smi."""

    value: float | None = 200.0
    started: int = 0
    stopped: int = 0

    def start(self) -> None:
        self.started += 1

    def watts(self) -> float | None:
        return self.value

    def stop(self) -> None:
        self.stopped += 1
