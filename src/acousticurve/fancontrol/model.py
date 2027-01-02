"""What the rest of the app may ask of FanControl.

Tests and the demo use a stand-in with the same methods, and a change in FanControl's
own connection stays behind this interface.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from threading import Event
from typing import Literal, Protocol


class FanControlError(Exception):
    """FanControl is not there, or did not do as asked. The text is for the user."""


class NoAnswerError(FanControlError):
    """FanControl did not answer in time. The next question may well get an answer."""


class TooWarmError(FanControlError):
    """A part of the PC is too warm for its fans to be slowed."""

    def __init__(self, text: str, temperature: Temperature, celsius: float) -> None:
        super().__init__(text)
        self.temperature = temperature
        self.celsius = celsius


@dataclass(frozen=True)
class StoppedFan:
    """One that turned before the test, and nothing tells if it should turn now."""

    name: str
    percent: float | None
    """What FanControl sets; None when it does not control this fan."""


class FansStandStillError(FanControlError):
    """The user's settings are back, but a fan that turned before the test does not, or
    may be resting."""

    def __init__(self, names: Sequence[str], unsure: Sequence[StoppedFan] = ()) -> None:
        self.names = tuple(names)
        """Those that FanControl asks to spin."""
        texts: list[str] = []
        if names:
            does, it, its = (
                ("does", "it", "its curve")
                if len(names) == 1
                else ("do", "them", "their curves")
            )
            which = _listed([_cut(name) for name in names])
            texts.append(
                f"{which} {does} not spin, although FanControl is telling "
                f"{it} to. Briefly set {it} to 100% in FanControl, then back to {its}."
            )
        for fan in unsure:
            why = (
                "FanControl does not control it, so the motherboard or the GPU decides "
                "when it runs. Check it again when the PC is warm."
            )
            if fan.percent is not None:
                why = (
                    f"FanControl sets it to {fan.percent:.0f}%, which may be too slow "
                    "for this fan. Calibrate it in FanControl to find its lowest speed."
                )
            texts.append(f"{_cut(fan.name)} is not spinning. {why}")
        super().__init__(" ".join(texts))


def _listed(names: Sequence[str]) -> str:
    *first, last = names
    return f"{', '.join(first)} and {last}" if first else last


_LONGEST = 80
_MOST_FANS = 3
_TURNS = re.compile("[\u202a-\u202e\u2066-\u2069]")
"""These change the direction in which the rest of a text is written."""


class OwnConfigError(FanControlError):
    """Nobody can tell for sure which config is the user's, or it is gone."""

    def __init__(self, fans: Sequence[str], config: Path) -> None:
        shown = [_cut(fan) for fan in fans[:_MOST_FANS]]
        if len(fans) > _MOST_FANS:
            shown.append(f"{len(fans) - _MOST_FANS} more")
        which = _listed(shown) if shown else "your fans"
        super().__init__(
            f"A test was interrupted, so {which} may be too slow or too loud. Load "
            "your own config in FanControl, and this message goes away. It may be "
            f"{_quoted(config.name)} in {_quoted(str(config.parent))}. Only load that "
            "one if you know it."
        )


def _quoted(words: str) -> str:
    """Without quotation marks of its own."""
    return f'"{_cut(words.replace('"', "'"))}"'


def _cut(words: str) -> str:
    """Without its middle if it is long. It can come from a file that somebody else
    wrote, so it stays on one line and does not change the text after it."""
    words = " ".join(_TURNS.sub("", words).split())
    if len(words) <= _LONGEST:
        return words
    half = (_LONGEST - 3) // 2
    return f"{words[:half]}...{words[-half:]}"


class WrongFanControlError(FanControlError):
    """FanControl has to be installed or updated first."""


class NewerFanControlError(FanControlError):
    """AcoustiCurve has to be updated first."""


@dataclass(frozen=True)
class Fan:
    """One fan header; it may drive several fans."""

    identifier: str
    name: str
    has_speed_signal: bool
    maybe_pump: bool
    """By name. Not tested or stopped unless people select it, or say that there is no
    water cooling: many boards have such headers, and a normal fan can hang there."""
    stands_still_below: float = 0.0
    """Percent, from FanControl's calibration; 0 where there is none."""
    for_cpu_cooler: bool = False
    """By name. A water cooler's pump may hang on such a header, and nothing tells."""
    follows: tuple[str, ...] = ()
    """The fans, by identifier, that its curve makes it run along with."""
    turns_from: float | None = None
    """The percent from which it has to turn. None where nothing tells."""


@dataclass(frozen=True)
class PossiblePump:
    """Anything that is named after a pump."""

    identifier: str
    """Of the fan, or of a speed that FanControl only shows."""
    name: str
    rpm: float | None
    """By the sensor that people paired, or else the one with the fan's own number."""


@dataclass(frozen=True)
class NotPump:
    """What people have said is no pump, although its name speaks of one."""

    identifier: str
    name: str
    turned: bool
    """It has shown an RPM. Another thing may hang on a header that never did, once it
    shows one."""


def without_water(fans: Sequence[Fan]) -> list[Fan]:
    """As they are in a PC without any water cooling, where no name speaks of a pump."""
    return [replace(f, maybe_pump=False, for_cpu_cooler=False) for f in fans]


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
    read_every_s: float = 1.0
    """FanControl reads drives less often than the rest."""
    device: str = field(default="", compare=False)
    """What FanControl calls the hardware that it is in, whatever people call it."""
    shows_gpu: bool = False
    """People said that it shows their separate GPU, as nothing in FanControl does."""
    maximum_c: float | None = None
    """How hot this part of a CPU or GPU may get by its manufacturer. None if nobody
    knows. For a drive that may be a hard disk: how hot those may get."""
    entered_c: float | None = None
    """What people entered as the maximum, if that counts. maximum_c can be lower."""
    entered_for: str = ""
    """What such a maximum is kept for, in Told.maximums."""
    own_name: str = field(default="", compare=False)
    """Of a sensor of the motherboard: what FanControl calls it, without the board."""


@dataclass(frozen=True)
class Told:
    """What people said of their hardware, because nothing on the PC does."""

    gpu_sensor: str = ""
    """The temperature that shows their separate GPU, by identifier."""
    maximums: Mapping[str, float] = field(default_factory=dict)
    """How hot a CPU or GPU may get, by Temperature.entered_for."""


@dataclass(frozen=True)
class Finding:
    """Something that FanControl's settings keep a test from finding."""

    about: Literal[
        "card-fans",
        "card-temperature",
        "card-stop",
        "board-fans",
        "processor",
        "memory",
        "drives",
        "speed-sensor",
    ]
    cannot: Literal["test", "protect", "judge"]
    """Test some fan or all, keep a temperature under its limit, or judge as well as
    usual."""
    text: str
    """For the user."""
    settings: tuple[str, ...]
    """As FanControl's config calls them."""
    fans: tuple[str, ...] = ()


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
    standing: tuple[str, ...] = ()
    """Names of fans that are not in the test but stand still since it began. Run all
    tested ones at full speed until this is empty: the test ends if one of these turns
    with them, or if this takes more than a minute."""
    stopped_by_themselves: tuple[str, ...] = ()
    """Those that did not turn then. Nobody watches them any more."""
    went_along: tuple[str, ...] = ()
    """Those that got slower and faster with a tested fan, but may just show its speed.
    Nobody watches them any more either."""
    pump_rpm: Mapping[str, float | None] = field(default_factory=dict)
    """Of every PossiblePump, by its identifier."""


class FanLink(Protocol):
    def fans(self) -> list[Fan]:
        """The headers FanControl can set and that are in use."""
        ...

    def unused_headers(self) -> list[UnusedHeader]:
        """Headers at 0 rpm that no curve drives, also those hidden in FanControl.

        0 rpm alone is not enough: some fans send no speed signal.
        """
        ...

    def possible_pumps(self) -> list[PossiblePump]:
        """By name: of the fans, and of the speeds that FanControl only shows."""
        ...

    def temperatures(self) -> list[Temperature]:
        """All real ones; the guard watches those that say so."""
        ...

    def findings(self) -> list[Finding]:
        """What the user's settings in FanControl keep a test from finding."""
        ...

    def uses_fahrenheit(self) -> bool:
        """The unit the user chose in FanControl. Values here are always Celsius."""
        ...

    @property
    def restart_covered(self) -> bool:
        """After begin: whether the fans also come back if the PC restarts."""
        ...

    def read(self) -> Readings: ...

    def begin(
        self,
        fans: Sequence[str],
        percent: float,
        *,
        hold_others: bool = False,
        air_cooled: bool = False,
        cancelled: Event | None = None,
    ) -> None:
        """Take over these fans at this speed. All others stay on the user's curves.

        One that follows a taken fan, also a pump, never runs slower than it did before.
        If that is not certain, no fan is taken and FanControlError is raised.

        hold_others: once a curve has sped one of the others up, it stays that fast.
        Never slower than its curve, and nothing changes for one that could be a pump,
        has no curve or is set by hand.

        air_cooled: that there is no water cooling in the whole PC. Else an unticked fan
        with a name such as "Pump" or "CPU Fan" ends the test when it stands still, as
        it could be a pump.

        cancelled: starting takes seconds. If this is set meanwhile, no fan is taken and
        FanControlError is raised.
        """
        ...

    def set_percent(self, fan: str, percent: float) -> None:
        """Takes effect within about 1.5 s. The guard may hold the fan higher."""
        ...

    def end(self, on_trouble: Callable[[], None] | None = None) -> None:
        """Give every fan back to the user's own config. Safe to call twice.

        Tested fans first run at full speed for up to 3 s, as many do not start slowly.
        Then this looks for 10 s if they turn, and raises FansStandStillError if one
        that turned before still does not after a second try.

        on_trouble: called once if FanControl does not take them back at once. This goes
        on trying for two minutes before it raises FanControlError.
        """
        ...


class LongTestLink(FanLink, Protocol):
    """What a test needs that runs for hours without anybody there."""

    def begin(
        self,
        fans: Sequence[str],
        percent: float,
        limits: Mapping[str, float] | None = None,
        *,
        hold_others: bool = False,
        air_cooled: bool = False,
        cancelled: Event | None = None,
    ) -> None:
        """limits: the user's own, by temperature. They can only make the guard
        stricter. With them, also with none in them, this is a long test under load: the
        guard starts closer to the limits, and a processor may stay at one temperature
        near its limit."""
        ...
