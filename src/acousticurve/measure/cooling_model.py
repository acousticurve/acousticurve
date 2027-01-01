"""The cooling test's settings, its results, and what it needs.

Percent, degrees Celsius and seconds throughout. Fans and temperatures go by their
FanControl identifiers.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol, Self

from ..dsp.arrays import Floats
from ..fancontrol.model import Temperature

MATTERS_C = 1.0
"""Smaller differences are within what a room does by itself."""

type Load = Literal["cpu", "gpu", "ram"]
type HeatSource = Literal["cpu", "gpu"]
"""What reports its power. Memory and voltage regulators usually do not."""
_SHARED = (80.0, 60.0)
"""Which speeds and rules did best on simulated PCs is in the design, 9.15."""
_LOAD_NAMES: Mapping[Load, str] = {"cpu": "CPU", "gpu": "GPU", "ram": "RAM"}

ENDED_EARLY = "The test did not finish."
"""How a note on that begins."""
ENDED_EARLY_0_0_1 = "The test ended early."
"""As in the results that version 0.0.1 saved."""
ALL_AT_FULL = "Under the load of this test, all fans have to run at 100%"
"""How the note begins that says which part is the reason."""
LESS_LOAD = ", so the test used "
"""In the note on a load that was too much, after the reason."""


def load_name(loads: Sequence[Load]) -> str:
    """Such as "CPU, GPU and RAM load"."""
    *others, last = (_LOAD_NAMES[load] for load in loads)
    return f"{', '.join(others)} and {last} load" if others else f"{last} load"


type Shares = Mapping[Load, float]
"""How much of each full load runs. None of a load is 0."""


def full_load(loads: Iterable[Load]) -> Shares:
    return dict.fromkeys(loads, 1.0)


def less_load(shares: Shares) -> str:
    """Such as "35% of the GPU load and no RAM load". Empty if all are full loads."""
    parts = [
        f"{share:.0%} of the {_LOAD_NAMES[load]} load"
        if share
        else f"no {_LOAD_NAMES[load]} load"
        for load, share in shares.items()
        if share < 1
    ]
    return joined(parts)


def joined(parts: Sequence[str]) -> str:
    """As in a sentence. Empty without any."""
    *others, last = parts or [""]
    return f"{', '.join(others)} and {last}" if others else last


class SpeedCheck(Protocol):
    """Says at which speeds to run all fans together, until those are confirmed.

    curves.check.CurveCheck is one. Speeds only rise from round to round.
    """

    @property
    def speeds(self) -> Mapping[str, float]:
        """Of every fan of the test, for the next round or as the result."""
        ...

    @property
    def over(self) -> bool: ...

    @property
    def confirmed(self) -> bool: ...

    @property
    def too_warm(self) -> Sequence[str]:
        """The sensors that ruled out the last speeds that were not enough: those of a
        round or, before the first one, any slower than full speed for all."""
        ...

    def measured(
        self,
        temperatures: Mapping[str, float],
        percents: Mapping[str, float],
        held: float = 0.0,
    ) -> None:
        """percents: what the fans really ran at. FanControl's overheat protection can
        make them faster than asked, and then only those speeds can be confirmed.

        held: the least that it runs every fan at once these temperatures are reached,
        which can be after the round. Speeds are only confirmed from there on, but if
        they were not enough, it says nothing about slower ones."""
        ...

    def too_hot(self, sensor: str) -> None:
        """This got above its limit, and the round was ended for that."""
        ...

    @property
    def tries_few_cores(self) -> bool:
        """Whether the confirmed speeds have to be tried with the CPU load on a few
        cores as well."""
        ...

    def on_few_cores(self, temperatures: Mapping[str, float] | None) -> bool:
        """What came of that; None if something got above its limit. Whether it
        is over. Else there are faster speeds, to be tried only like this."""
        ...


class LoadRunner(Protocol):
    """Keeps parts of the PC busy, at low priority so that Windows stays usable."""

    def available(self) -> list[Load]: ...

    def few_cores(self) -> Sequence[int]:
        """On how many cores the CPU load can run beside running on all of them. Empty
        if this CPU has too few for a difference."""
        ...

    def start(self, shares: Shares, seconds: float, cores: int = 0) -> None:
        """They end by themselves after this time, even if the app is gone.

        cores: the CPU load keeps only so many of them busy, but those all the time.
        0: all of them."""
        ...

    def running(self) -> bool:
        """All that were started still run."""
        ...

    def stop(self) -> None:
        """Safe to call twice. Raises OSError if a load does not end."""
        ...


class ProcessorMeter(Protocol):
    """What Windows says of the processor, for when FanControl does not know it."""

    def start(self) -> None: ...

    def watts(self) -> float | None:
        """At once; None while there is no recent value."""
        ...

    def stop(self) -> None:
        """Safe to call twice."""
        ...


class PowerMeter(Protocol):
    """What the graphics card says itself, for when FanControl does not know it."""

    def start(self) -> None: ...

    def watts(self) -> float | None:
        """At once; None while there is no recent value."""
        ...

    def temperature_c(self) -> float | None:
        """The same."""
        ...

    def stop(self) -> None:
        """Safe to call twice."""
        ...


@dataclass(frozen=True)
class CoolingTestPlan:
    fans: tuple[str, ...]
    loads: tuple[tuple[Load, ...], ...] = (("cpu",), ("gpu",), ("cpu", "gpu", "ram"))
    """Run one after another; each is a set of loads at the same time."""
    percents: tuple[float, ...] = (25.0, 50.0)
    """Of one fan while the others are at 100%. All at 100% is measured anyway. With the
    others slower, cooling_together.own_speed says how fast it runs."""
    everyday_s: float = 1800.0
    """Temperatures of normal use, recorded with the fans on the user's own curves."""
    longest_step_s: float = 600.0
    shared: tuple[float, ...] = ()
    """Percent of all fans together. The others stay at the slowest of these that leaves
    enough room below the limits, or at 100%. Empty in plans from before this."""

    @property
    def slows_together(self) -> bool:
        """A single fan has no others that could make up for it."""
        return bool(self.shared) and len(self.fans) > 1

    @classmethod
    def quick(cls, fans: Sequence[str], everyday_s: float = 0.0) -> Self:
        """About an hour for four fans. As good as the full test once its curves have
        been checked: design, 9.12."""
        everything: tuple[Load, ...] = ("cpu", "gpu", "ram")
        return cls(tuple(fans), (everything,), (40.0,), everyday_s, shared=_SHARED)

    @classmethod
    def full(cls, fans: Sequence[str], everyday_s: float = 0.0) -> Self:
        return cls(tuple(fans), everyday_s=everyday_s, shared=_SHARED)


@dataclass(frozen=True, eq=False)
class TemperatureLog:
    """Readings at a fixed interval, by sensor."""

    interval_s: float
    values: Mapping[str, Floats]
    power_w: Mapping[HeatSource, Floats] = field(default_factory=dict)
    """Of the processor and graphics card, where they report it. NaN is a gap."""


@dataclass(frozen=True)
class CoolingStep:
    loads: tuple[Load, ...]
    percents: Mapping[str, float]
    """Of every tested fan, during this step."""
    temperatures: Mapping[str, float]
    """Averages over the end of the step."""
    settled: bool
    """False: still changing when the time was up."""
    power_w: Mapping[HeatSource, float] = field(default_factory=dict)
    """Averages like the temperatures; says how much heat they answer to."""
    steady: bool = True
    """False: the heat kept changing, in a second try as well."""
    fan: str | None = None
    """The one that was to run slower than the others; None when all were to run
    alike."""
    asked: float = 100.0
    """Its speed in the plan, or that of all fans. The guard may have held it higher."""
    power_change: PowerChange = "none"
    part: int = 0
    """Goes up each time a stopped test goes on. The room may be warmer then, so a step
    is only compared with the 100% steps of its own part."""


type PowerChange = Literal["none", "own", "disturbed"]
"""Whether the power was the same as in the 100% step that a step is compared with. If
not, either the fan did it, as a warm processor lowers its power. Or something else did,
and then the step tells nothing about the fan."""

type WhyLeftOut = Literal["too-warm", "no-change"]
"""A temperature got above its limit, so the speed is too slow. Or a slower speed
changed nothing, so a faster one would not either."""


@dataclass(frozen=True)
class LeftOutStep:
    """A speed that was planned and needs no measuring any more."""

    loads: tuple[Load, ...]
    fan: str
    percent: float
    why: WhyLeftOut
    sensor: str | None = None
    """The one that got above its limit."""
    percents: Mapping[str, float] = field(default_factory=dict, compare=False)
    """Of every tested fan when that happened. Empty in results from before this, whose
    other fans were at 100%."""
    reached_c: float = field(default=0.0, compare=False)
    """What the sensor showed then. It was still getting warmer."""
    part: int = field(default=0, compare=False)


@dataclass(frozen=True)
class FewCores:
    """What the CPU load did on only a few cores, as many games keep them busy.

    A core that works while others rest draws more power than one of many. Where it gets
    hot is a small spot, and no fan reaches that.
    """

    loads: tuple[Load, ...]
    """The set of loads of the test in which the CPU load was on a few cores."""
    cores: int = 0
    """On which the CPU got hottest. 0: on none of those tried was it clearly hotter
    than on all."""
    sensors: tuple[str, ...] = ()
    """The temperatures of the CPU that have a limit."""
    steps: tuple[CoolingStep, ...] = ()
    """With all fans at 100%, and then at the slower speed that they share. None if that
    got too hot."""
    too_hot: str = ""
    """The temperature that got above its limit even with all fans at 100%."""
    reached_c: float = 0.0
    """What it showed then. It could have got warmer still."""
    check: CoolingStep | None = None
    """At the new speeds."""


@dataclass(frozen=True)
class CoolingResult:
    plan: CoolingTestPlan
    """With the loads that this PC can run. A stopped test has not all its steps."""
    fans: Mapping[str, str]
    """The names of the tested ones, when measured."""
    names: Mapping[str, str]
    """Of each sensor when measured. FanControl can renumber sensors in an update, so an
    identifier is only good while its name is still the same."""
    limits: Mapping[str, float]
    """What temperatures should not pass. Those without one were only measured."""
    steps: Sequence[CoolingStep]
    everyday: TemperatureLog
    load_rises: Sequence[TemperatureLog]
    """From just before a load starts until the temperatures have settled."""
    left_out: Sequence[LeftOutStep] = ()
    notes: Sequence[str] = ()
    """For the user: what was left out or is less certain."""
    checks: Sequence[CoolingStep] = ()
    """The rounds in which the calculated speeds were tried together. Not for the
    model: with them, it would find ever slower speeds."""
    checked: Mapping[str, float] = field(default_factory=dict)
    """The speed of each fan that the last round confirmed; empty without that."""
    load_shares: Shares = field(default_factory=dict)
    """Less than 1 where that got too hot even with all fans at 100%."""
    has_gpu: bool | None = None
    """A separate one, whose heat the curves have to know. None: not known, as in
    results from before this was asked."""
    gpu_sensor: str = ""
    """The one that people said shows it. Empty where FanControl's own names tell."""
    maximums: Mapping[str, float] | None = None
    """How hot parts may get by what was known then, by temperature. None in results
    from before this was saved."""
    few_cores: FewCores | None = None
    """None if that was not tried, as in results from before this."""
    up_to_limits: bool = False
    """The checked speeds let parts get as warm as their limits. False in results from
    before that, whose speeds kept every part some degrees cooler."""
    own_names: Mapping[str, str] = field(default_factory=dict)
    """Of the motherboard's sensors: what FanControl calls them without the board, also
    where people gave them another name. Empty in results from before this."""
    sound_file: str = ""
    """The name of the sound test's file whose speeds the latest part used. Empty if
    nobody knows, as in results from before this."""
    measured: str = ""
    """When it was saved last, as in 2026-12-28T14:32:05. Empty in results from before
    this. A file's own time is lost when people copy their folder."""

    def temperature(self, sensor: str, limit_c: float = 0.0) -> Temperature:
        """As FanControl's side describes one, to know which part it shows."""
        return Temperature(
            sensor,
            self.names.get(sensor, sensor),
            limit_c,
            shows_gpu=bool(sensor) and sensor == self.gpu_sensor,
            own_name=self.own_names.get(sensor, ""),
        )
