"""The suggested curves, before they become a FanControl config.

Percent, degrees Celsius and seconds. New sensors and curves go by their names, which
the export may change when the user's config already has one with the same name.
"""

from collections.abc import Container, Mapping
from dataclasses import dataclass

from .averaging import Averaging
from .effects import Effect
from .speeds import Range

type Point = tuple[float, float]
"""Degrees and percent."""


class CurveError(Exception):
    """No curves can be made or saved. The text is for the user."""


@dataclass(frozen=True)
class AveragedSensor:
    name: str
    source: str
    seconds: int

    @property
    def identifier(self) -> str:
        return f"Time/{self.name}"


@dataclass(frozen=True)
class HottestSensor:
    """The highest of several like parts, such as sticks of memory."""

    name: str
    sources: tuple[str, ...]

    @property
    def identifier(self) -> str:
        return f"Mix/{self.name}"


@dataclass(frozen=True)
class GraphCurve:
    name: str
    sensor: str
    """An identifier: of FanControl's own sensor, or of one of the new ones."""
    points: tuple[Point, ...]
    response_up_s: float
    response_down_s: float
    slower_after_c: float
    """A fan only slows down once it is so much cooler, FanControl's hysteresis."""
    late: bool = False
    """It only speeds the fan up if the part stays too hot with the help of others."""
    part: str = ""
    """What its sensor measures, such as "CPU"."""
    measures: tuple[str, ...] = ()
    """FanControl's own sensors behind it, which a new or an earlier average hides."""


@dataclass(frozen=True)
class HighestCurve:
    """Never an average or a sum: those could land in a humming range that every one
    of the curves avoids."""

    name: str
    curves: tuple[str, ...]


type Sensor = AveragedSensor | HottestSensor
type Curve = GraphCurve | HighestCurve


@dataclass(frozen=True)
class FanPlan:
    identifier: str
    name: str
    quiet_percent: float
    needed_percent: float
    """Under the heaviest load."""
    curve: str
    effects: tuple[Effect, ...]
    """On every measured temperature with a limit, also where it is next to nothing."""
    why: str
    """For the user: what it follows and which speeds it skips."""
    over: tuple[str, ...]
    """The sensors, as in TemperaturePlan, of the part that this fan cools most."""
    points: tuple[Point, ...]
    """Of its curve for that part. Its other parts can only make the fan faster."""
    skips: tuple[Range, ...]
    """Speeds that all its curves jump over, as it hums there or the user skips them."""


@dataclass(frozen=True)
class TemperaturePlan:
    """One temperature with a limit, or several like ones together."""

    name: str
    sensors: tuple[str, ...]
    limit_c: float
    predicted_c: float | None
    """Under the heaviest load, with every fan at the speed it needs. None if the test
    did not measure it."""
    estimate: bool
    """These speeds were not tested together, so the effect of each fan was added."""
    settled: bool
    averaging: Averaging
    heated: bool
    """False: no load of the test heated it, so another program can get it hotter."""


@dataclass(frozen=True)
class Saving:
    """What it does to run one fan quietly while the others are at full speed."""

    fan: str
    percent: float
    saves_db: float
    costs_c: float
    sensor: str
    """The one that warms most."""
    settled: bool


@dataclass(frozen=True)
class CurvePlan:
    fans: tuple[FanPlan, ...]
    temperatures: tuple[TemperaturePlan, ...]
    sensors: tuple[Sensor, ...]
    """New ones, each after those it needs."""
    curves: tuple[Curve, ...]
    savings: tuple[Saving, ...]
    """The most decibels for a degree first."""
    names: Mapping[str, str]
    """Of FanControl's own sensors that the curves rest on, when they were measured."""
    checked: bool
    """The speeds were tried together, no fan is planned slower than it ran then, and no
    other fan is known to run slower now."""
    change_db: float
    """How much louder all these fans together are at the speeds they need than at full
    speed, from the loudness of each. Below zero is quieter."""
    notes: tuple[str, ...]
    """For the user."""


def unique_name(wanted: str, taken: Container[str]) -> str:
    """With a number behind it if needed. The taken names are in lower case."""
    name, number = wanted, 2
    while name.lower() in taken:
        name, number = f"{wanted} {number}", number + 1
    return name
