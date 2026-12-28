"""What the rest of the app may ask of FanControl.

Tests and the demo use a stand-in with the same methods, and a change in FanControl's
own connection stays behind this interface.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol


class FanControlError(Exception):
    """FanControl is not there, or did not do as asked. The text is for the user."""


class WrongFanControlError(FanControlError):
    """FanControl has to be installed or updated first."""


@dataclass(frozen=True)
class Fan:
    """One fan header; it may drive several fans."""

    identifier: str
    name: str
    has_speed_signal: bool
    maybe_pump: bool
    """A pump header by name. Not tested or stopped unless the user calls it a fan."""


@dataclass(frozen=True)
class UnusedHeader:
    """A header that seems to have no fan: only the user can be sure."""

    identifier: str
    name: str
    """The hardware's own name, such as "System Fan #2", as it helps to find it."""


@dataclass(frozen=True)
class Temperature:
    identifier: str
    name: str
    limit_c: float
    """The guard has the fans at full speed here, and starts 10 degrees below."""
    guarded: bool = True
    """If not, it is only there to be measured, and the limit is a sensible default."""


@dataclass(frozen=True)
class Readings:
    """Latest values by identifier; None where FanControl has none."""

    rpm: Mapping[str, float | None]
    """By the identifier of the fan, not of its speed sensor."""
    percent: Mapping[str, float | None]
    temperatures: Mapping[str, float | None]
    power_w: Mapping[str, float | None] = field(default_factory=dict)
    """"cpu" and "gpu", where FanControl knows them."""
    usage: Mapping[str, float | None] = field(default_factory=dict)
    """Percent of all the "cpu" and "gpu" can do, where FanControl knows it."""
    other_rpm: Mapping[str, float | None] = field(default_factory=dict)
    """By name: the fans it shows but does not set, such as the graphics card's."""


class FanLink(Protocol):
    def fans(self) -> list[Fan]:
        """The headers FanControl can set and that are in use."""
        ...

    def unused_headers(self) -> list[UnusedHeader]:
        """Headers at 0 rpm that no curve drives, also those hidden in FanControl.

        0 rpm alone is not enough: some fans send no speed signal.
        """
        ...

    def temperatures(self) -> list[Temperature]:
        """All real ones; the guard watches those that say so."""
        ...

    def uses_fahrenheit(self) -> bool:
        """The unit the user chose in FanControl. Values here are always Celsius."""
        ...

    @property
    def restart_covered(self) -> bool:
        """After begin: whether the fans also come back if the PC restarts."""
        ...

    def read(self) -> Readings: ...

    def begin(self, fans: Sequence[str], percent: float) -> None:
        """Take over these fans at this speed. All others stay on the user's curves."""
        ...

    def set_percent(self, fan: str, percent: float) -> None:
        """Takes effect within about 1.5 s. The guard may hold the fan higher."""
        ...

    def end(self) -> None:
        """Give every fan back to the user's own config. Safe to call twice."""
        ...


class LongTestLink(FanLink, Protocol):
    """What a test needs that runs for hours without anybody there."""

    def begin(
        self,
        fans: Sequence[str],
        percent: float,
        limits: Mapping[str, float] | None = None,
    ) -> None:
        """limits: the user's own, by temperature. They can only make the guard
        stricter."""
        ...
