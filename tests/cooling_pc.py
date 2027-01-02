"""A PC with fans, loads and temperatures, and a clock that only moves in sleep."""

import math
import random
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from acousticurve.fancontrol.guards import LONG_TEST_BAND_C, with_limits
from acousticurve.fancontrol.model import (
    Fan,
    FanControlError,
    Finding,
    NoAnswerError,
    PossiblePump,
    Readings,
    Temperature,
    TooWarmError,
    UnusedHeader,
)
from acousticurve.measure.cooling_model import HeatSource, Load, Shares, full_load
from acousticurve.measure.loads import few_of

FULL = 100.0
_WARMER_PER_WATT = 0.15
_RPM_PER_PERCENT = 15.0
_ANSWER_S = 3.0
_AWAKE_S = 5.0
FANS = {"front": "Front intakes", "rear": "Exhaust", "floor": "Floor intake"}


@dataclass(frozen=True)
class Cores:
    """Of a processor. Each draws more the fewer of them work."""

    count: int = 8
    all_w: float = 100.0
    """What they draw together when all of them work, the most that they can."""
    alone_w: float = 20.0
    """The most that one of them can draw."""

    def each_w(self, busy: int) -> float:
        return min(self.alone_w, self.all_w / busy)

    def much(self, busy: int) -> float:
        """Of a full load, and so of its heat."""
        return busy * self.each_w(busy) / self.all_w

    def heats(self, shares: Shares, busy: int) -> Shares:
        """How much of the heat of each full load there is. busy: how many work, or 0
        for all of them."""
        much = self.much(busy) if busy else 1.0
        return {k: v * (much if k == "cpu" else 1) for k, v in shares.items()}

    def more_w(self, shares: Shares, busy: int) -> float:
        """How much more a busy one draws than when all of them work."""
        if not busy or not shares.get("cpu"):
            return 0.0
        return self.each_w(busy) - self.each_w(self.count)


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
    spot_c: float = 0.0
    """Degrees for each watt more that the busiest core draws. No fan reaches that."""

    def aims(self, shares: Shares, percent: Mapping[str, float]) -> list[float]:
        slower = sum(
            [share * (1 - percent[fan] / FULL) for fan, share in self.fans.items()]
        )
        return [
            sum([self.chip.get(load, 0) * much for load, much in shares.items()]),
            sum([self.cooler.get(load, 0) * much for load, much in shares.items()])
            * (1 + slower),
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
    names: Mapping[str, str] = field(default_factory=lambda: FANS)
    """Of the fans."""
    now: float = 1000.0
    room: float = 22.0
    curve_percent: float = 40.0
    """Of every fan while the user's own config is in charge."""
    guard_percent: float = 0.0
    """Something holds every fan at this or higher, whatever the temperatures are."""
    guard_band_c: float | None = LONG_TEST_BAND_C
    """So far below the limits the test config's protection starts to speed the fans up.
    None: there is no protection."""
    chip_s: float = 3.0
    cooler_s: float = 60.0
    can: list[Load] = field(default_factory=lambda: ["cpu", "gpu", "ram"])
    has_gpu: bool | None = True
    """Whether Windows shows a separate one. None: nobody knows."""
    active: tuple[Load, ...] = ()
    missing: set[str] = field(default_factory=set)
    """Temperatures that show nothing."""
    stuck: dict[str, float] = field(default_factory=dict)
    """Temperatures that show this, whatever happens."""
    events: list[str] = field(default_factory=list)
    can_cover_restart: bool = True
    restart_covered: bool = False
    maximums: dict[str, float] = field(default_factory=dict)
    """How hot a part may get by its manufacturer, where that is known."""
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
    runs: Shares = field(default_factory=dict)
    """How much of each load, while they run."""
    stops_below: dict[str, float] = field(default_factory=dict)
    """Percent at which a fan stops turning."""
    starts_at: dict[str, float] = field(default_factory=dict)
    """Percent that a fan needs once it has stopped."""
    no_rpm: set[str] = field(default_factory=set)
    slew: float = math.inf
    """Percent a second, for a board that changes only so fast what a fan gets."""
    silent: bool = False
    """FanControl does not answer, which takes 3 seconds to find out."""
    card_sleeps: bool = False
    """The graphics card shows nothing soon after its load has ended."""
    guarded_at_begin: list[set[str]] = field(default_factory=list)
    """What FanControl could guard, each time the fans were taken over."""
    air_cooled: bool = False
    begin_asks: Callable[[], None] = lambda: None
    """What happens while the fans are being taken over."""
    end_fails: list[FanControlError | None] = field(default_factory=list)
    """What giving the fans back raises, one for each time."""
    jumps_c: float = 0.0
    """How much the reading of a processor under load jumps about, as one sigma."""
    shares: list[float] = field(default_factory=list)
    """The least of each load that was started."""
    started: list[Shares] = field(default_factory=list)
    cores: Cores = field(default_factory=lambda: Cores(count=1))
    """One core alone cannot be more or less busy than all of them."""
    busy: int = 0
    """How many cores the load of the processor runs on, if not on all."""
    tried_cores: list[int] = field(default_factory=list)
    """The same, each time that it was so."""

    def __post_init__(self) -> None:
        self.percent = dict.fromkeys(self.names, self.curve_percent)
        self._gets = dict(self.percent)
        self._random = random.Random(5)
        self._turns = dict.fromkeys(self.names, True)
        self._card_at = -math.inf
        """When the graphics card last had something to do."""
        self.heat = {part: [0.0, 0.0] for part in self.parts}
        self._aims: list[tuple[list[float], list[float]]] = []
        """The heat of each part, and where it is going."""
        self._aims_for: object = None
        """What these depend on."""
        self._shown: dict[str, tuple[float, float]] = {}
        """When each temperature was last read, and what it was."""
        self._guards: dict[str, float] = {}
        """The limits in the test's config, while that is loaded."""

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        if self.at:
            for due in [due for due in self.at if due <= self.now]:
                self.at.pop(due)()
        wanted = self._wanted()
        if wanted != self._gets or self.stops_below or self.starts_at:
            for fan, percent in wanted.items():
                most = self.slew * seconds
                self._gets[fan] += max(-most, min(most, percent - self._gets[fan]))
                needs = self.stops_below if self._turns[fan] else self.starts_at
                self._turns[fan] = self._gets[fan] >= needs.get(fan, 0)
        if "gpu" in self.active:
            self._card_at = self.now
        actual = wanted if self.slew == math.inf else self._gets
        blows = {f: p if self._turns[f] else 0 for f, p in actual.items()}
        # A test of hours sleeps a hundred thousand times, and little changes.
        now = blows, self.runs, self.busy, self.extra_w, self.parts
        if now != self._aims_for:
            self._aims = self._find_aims(blows)
            self._aims_for = (
                blows,
                dict(self.runs),
                self.busy,
                dict(self.extra_w),
                dict(self.parts),
            )
        chip = min(seconds / self.chip_s, 1.0)
        cooler = min(seconds / self.cooler_s, 1.0)
        for heat, aims in self._aims:
            heat[0] += (aims[0] - heat[0]) * chip
            heat[1] += (aims[1] - heat[1]) * cooler

    def _find_aims(
        self, blows: Mapping[str, float]
    ) -> list[tuple[list[float], list[float]]]:
        found: list[tuple[list[float], list[float]]] = []
        for key, part in self.parts.items():
            aims = part.aims(self.cores.heats(self.runs, self.busy), blows)
            aims[0] += part.spot_c * self.cores.more_w(self.runs, self.busy)
            aims[1] += _WARMER_PER_WATT * sum(
                watts for source, watts in self.extra_w.items() if source == key
            )
            found.append((self.heat[key], aims))
        return found

    def actual(self) -> dict[str, float]:
        """What FanControl shows. On most boards that is at once what was asked."""
        return self._wanted() if self.slew == math.inf else dict(self._gets)

    def _wanted(self) -> dict[str, float]:
        least = max(self.guard_percent, self._protection())
        return {fan: max(p, least) for fan, p in self.percent.items()}

    def _protection(self) -> float:
        """What the hottest part asks for, by the temperatures that FanControl shows."""
        band = self.guard_band_c
        if band is None:
            return 0.0
        asked = [
            FULL * (1 - (limit - self._shown[key][1]) / band)
            for key, limit in self._guards.items()
            if key in self._shown and not self._is_missing(key)
        ]
        return min(max([0.0, *asked]), FULL)

    def rpm(self, fan: str) -> float | None:
        return self._rpm(fan, self.actual())

    def _rpm(self, fan: str, actual: Mapping[str, float]) -> float | None:
        if fan in self.no_rpm:
            return None
        return _RPM_PER_PERCENT * actual[fan] if self._turns[fan] else 0.0

    def steady(
        self, loads: Sequence[Load], percent: Mapping[str, float]
    ) -> dict[str, float]:
        """Where the temperatures end up."""
        return {
            key: self.room + part.always + sum(part.aims(full_load(loads), percent))
            for key, part in self.parts.items()
        }

    # FanLink

    def fans(self) -> list[Fan]:
        return [Fan(key, name, True, False) for key, name in self.names.items()]

    def unused_headers(self) -> list[UnusedHeader]:
        return []

    def possible_pumps(self) -> list[PossiblePump]:
        return []

    def temperatures(self) -> list[Temperature]:
        return [
            Temperature(
                key,
                part.name,
                90,
                part.guarded,
                part.read_every_s,
                maximum_c=self.maximums.get(key),
            )
            for key, part in self.parts.items()
        ]

    def findings(self) -> list[Finding]:
        return []

    def uses_fahrenheit(self) -> bool:
        return False

    def read(self) -> Readings:
        if self.silent:
            self.sleep(_ANSWER_S)
            raise NoAnswerError("FanControl is not responding.")
        self.on_read()
        temperatures = {
            key: None if self._is_missing(key) else self._temperature(key)
            for key in self.parts
        }
        shown = self.power or self.steady_power
        power = {source: shown(source) for source in ("cpu", "gpu")}
        actual = self.actual()
        rpm = {fan: self._rpm(fan, actual) for fan in self.names}
        return Readings(rpm, actual, temperatures, power)

    def _is_missing(self, key: str) -> bool:
        asleep = self.card_sleeps and self.now - self._card_at > _AWAKE_S
        return key in self.missing or (key == "gpu" and asleep)

    def read_last(self, key: str) -> float:
        """What a sensor showed the last time."""
        return self._shown[key][1]

    def _temperature(self, key: str) -> float:
        if key in self.stuck:
            return self.stuck[key]
        part = self.parts[key]
        read_at, _ = self._shown.get(key, (-math.inf, 0))
        if self.now - read_at >= part.read_every_s:
            degrees = self.room + part.always + sum(self.heat[key])
            if self.jumps_c and self.active and key == "cpu":
                degrees += self._random.gauss(0, self.jumps_c)
            self._shown[key] = self.now, degrees
        return self._shown[key][1]

    def steady_power(self, source: HeatSource) -> float:
        extra = self.extra_w.get(source, 0)
        if source == "gpu":
            return extra + 15.0 + 285.0 * self.runs.get("gpu", 0)
        return (
            extra + 40.0 + 100.0 * self.cores.heats(self.runs, self.busy).get("cpu", 0)
        )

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
        self.air_cooled = air_cooled
        self.guard_limits = dict(limits or {})
        for temperature in self.temperatures():
            key, own = temperature.identifier, temperature.limit_c
            limit = min(own, self.guard_limits.get(key, own))
            if not temperature.guarded or self._is_missing(key):
                continue
            if self._temperature(key) >= limit - 10:
                self.events.append("refused")
                text = f"{temperature.name} is too hot to slow the fans down."
                warm = replace(temperature, limit_c=limit)
                raise TooWarmError(text, warm, self._temperature(key))
        self.begin_asks()
        if cancelled is not None and cancelled.is_set():
            raise FanControlError("The test was stopped before it started.")
        self.events.append(f"begin {percent:.0f}")
        self.guarded_at_begin.append({k for k in self.parts if not self._is_missing(k)})
        self._guards = {
            t.identifier: t.limit_c
            for t in with_limits(self.temperatures(), self.guard_limits)
            if t.identifier in self.guarded_at_begin[-1]
        }
        self.restart_covered = self.can_cover_restart
        for fan in fans:
            self.percent[fan] = percent

    def set_percent(self, fan: str, percent: float) -> None:
        self.events.append(f"{fan} {percent:.0f}")
        self.percent[fan] = percent

    def end(self, on_trouble: Callable[[], None] | None = None) -> None:
        self.events.append("end")
        failure = self.end_fails.pop(0) if self.end_fails else None
        if failure is not None and on_trouble is not None:
            on_trouble()
        self.percent = dict.fromkeys(self.names, self.curve_percent)
        self._guards = {}
        if failure is not None:
            raise failure

    # LoadRunner

    def available(self) -> list[Load]:
        return self.can

    def few_cores(self) -> list[int]:
        return few_of(self.cores.count, 2 * self.cores.count - 2)

    def start(self, shares: Shares, seconds: float, cores: int = 0) -> None:
        self.busy = cores
        if cores:
            self.tried_cores.append(cores)
        self.started.append(shares)
        self.shares.append(min(shares.values()))
        self.runs = {load: share for load, share in shares.items() if share}
        self.active = tuple(self.runs)
        few = f" on {cores} cores" if cores else ""
        self.events.append("start " + "+".join(self.active) + few)
        self.ends_at = self.now + seconds

    def running(self) -> bool:
        return bool(self.active) and self.now < self.ends_at

    def stop(self) -> None:
        self.events.append("stop")
        self.active = ()
        self.runs = {}
        self.busy = 0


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

    def temperature_c(self) -> float | None:
        return None

    def stop(self) -> None:
        self.stopped += 1
