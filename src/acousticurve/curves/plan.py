"""The suggested curves, before they become a FanControl config.

Percent, degrees Celsius and seconds. New sensors and curves go by their names, which
the export may change when the user's config already has one with the same name.
"""

from collections.abc import Container, Mapping
from dataclasses import dataclass

from .averaging import Averaging
from .effects import Effect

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


@dataclass(frozen=True)
class FlatCurve:
    name: str
    percent: float


@dataclass(frozen=True)
class HighestCurve:
    """Never an average or a sum: those could land in a humming range that every one
    of the curves avoids."""

    name: str
    curves: tuple[str, ...]


type Sensor = AveragedSensor | HottestSensor
type Curve = GraphCurve | FlatCurve | HighestCurve


@dataclass(frozen=True)
class FanPlan:
    identifier: str
    name: str
    quiet_percent: float
    needed_percent: float
    """Under the heaviest load."""
    curve: str
    effects: tuple[Effect, ...]
    """On every temperature with a limit, also where it is next to nothing."""


@dataclass(frozen=True)
class TemperaturePlan:
    """One temperature that drives curves, or several like ones together."""

    name: str
    sensors: tuple[str, ...]
    limit_c: float
    predicted_c: float
    """Under the heaviest load, with every fan at the speed it needs."""
    estimate: bool
    """These speeds were not tested together, so the effect of each fan was added."""
    settled: bool
    averaging: Averaging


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
    notes: tuple[str, ...]
    """For the user."""


def unique_name(wanted: str, taken: Container[str]) -> str:
    """With a number behind it if needed. The taken names are in lower case."""
    name, number = wanted, 2
    while name.lower() in taken:
        name, number = f"{wanted} {number}", number + 1
    return name
