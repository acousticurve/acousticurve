"""How hot the parts of the PC may get in the cooling test, and with the new curves."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import replace
from types import MappingProxyType
from typing import NamedTuple

from ..fancontrol import guards
from ..fancontrol.board import FIRST_LIMIT_C
from ..fancontrol.model import Readings, Temperature
from ..fancontrol.options import device_of
from ..fancontrol.warmth import Part, by_part, part_of, separate_gpus
from ..limits import FULL_SPEED_C
from ..units import format_temperature
from .cooling_results import difference_text
from .pages import Level, LimitRow, Option
from .state import listed

_BELOW_MAXIMUM_C: Mapping[Level, int] = {"low": 15, "medium": 10, "high": 5}
_LEVELS: tuple[tuple[Level, str, str, str], ...] = (
    ("low", "Low limits", "", "Cooler parts, faster fans."),
    ("medium", "Medium limits", "Recommended", "Moderate temperatures and fan speeds."),
    ("high", "High limits", "", "Warmer parts allow slower, quieter fans."),
)
"""Key, name, tag, and what each trades."""
LEVELS: tuple[Level, ...] = tuple(level for level, *_ in _LEVELS)
_SAME = "The same as medium until a maximum is known."
_USUAL_C: Mapping[str, int] = {
    "CPU": 85,
    "GPU": 85,
    "RAM": 65,
    "SSD": 70,
    "Drive": 50,
}
"""Where nobody knows the maximum. Or the highest that the part allows, which is lower
for most GPUs."""
_LOWEST_C = 40
_FIRST_C, _ABOVE_NOW_C = 80, 15
"""Where a limit begins that people set for a sensor without one."""
_NO_LIMIT = 0
"""Only a sensor of the board can have none."""
_NOTHING: Mapping[str, int] = MappingProxyType({})


class PartLimits:
    """One for each part. Parts of a part, such as a GPU's hot spot, may be hotter by as
    much as the overheat protection lets them."""

    def __init__(
        self, level: Level | None = None, chosen: Mapping[str, int] = _NOTHING
    ) -> None:
        """What people chose before, with the limits of single parts that they changed.
        None if they have not yet."""
        self.level: Level = level or "medium"
        self.is_chosen = level is not None
        self._chosen: dict[str, int] = dict(chosen)
        self._earlier: Mapping[str, float] = {}
        self._at_most: Mapping[str, float] = {}
        self._changed = set[str]()
        """The parts for which _at_most does not count any more."""

    @property
    def kept(self) -> Mapping[str, int]:
        """The limits that differ from those of the level, by part. After settle()."""
        return dict(self._chosen)

    def choose(self, part: str, degrees: int) -> None:
        """0 for no limit, where that is possible."""
        self._chosen[part] = degrees
        self._changed.add(part)

    def choose_level(self, level: Level, temperatures: Sequence[Temperature]) -> None:
        """For the CPU and GPU. The other parts keep their own limits."""
        self.settle(temperatures)
        self.level = level
        for part, _ in _parts(temperatures):
            if part.source is not None:
                self._chosen.pop(part.name, None)

    def remember(self, limits: Mapping[str, float]) -> None:
        """Those of an earlier test, by temperature."""
        self._earlier = limits

    def settle(self, temperatures: Sequence[Temperature]) -> None:
        """From now on this counts, and no longer the limits of an earlier test."""
        for part, sensors in _parts(temperatures):
            wanted = self._wanted(part, sensors)
            if wanted == self._usual(self.level, part, sensors):
                self._chosen.pop(part.name, None)
            else:
                self._chosen[part.name] = wanted
        self._earlier = {}
        self.is_chosen = True

    def options(
        self, temperatures: Sequence[Temperature], *, fahrenheit: bool
    ) -> tuple[Option, ...]:
        """The levels with what they mean for this PC. None without a CPU or GPU."""
        parts = [(p, found) for p, found in _parts(temperatures) if p.source]
        if not parts:
            return ()

        def shown(limits: Mapping[str, int]) -> str:
            return ", ".join(
                f"{part} {format_temperature(limit, fahrenheit=fahrenheit)}"
                for part, limit in limits.items()
            )

        options: list[Option] = []
        for level, name, tag, trade in _LEVELS:
            usual = {p.name: self._usual(level, p, found) for p, found in parts}
            facts = [shown(usual)]
            chosen = level == self.level
            now = {p.name: self._limit(p, found) for p, found in parts}
            changed = {p: limit for p, limit in now.items() if limit != usual[p]}
            if chosen and changed:
                facts.append(f"Changed: {shown(changed)}")
            leads = {p.name: _lead(found).maximum_c for p, found in parts}
            unknown = [p for p, maximum in leads.items() if maximum is None]
            below = _BELOW_MAXIMUM_C[level]
            # Not where that would be lower than any limit can be.
            exact = [
                p
                for p, maximum in leads.items()
                if maximum is not None and usual[p] == math.floor(maximum - below)
            ]
            text = trade
            if len(unknown) == len(parts):
                text = _SAME if level == "high" else trade
            elif exact:
                shown_below = difference_text(below, fahrenheit=fahrenheit)
                text = f"{shown_below} below the maximum"
                if len(exact) < len(parts):
                    text += f" of the {listed(exact)}"
                if unknown:
                    text += f". That of the {listed(unknown)} is not known"
                text += f". {trade}"
            options.append(Option(level, name, text, tuple(facts), chosen, tag))
        return tuple(options)

    def rows(
        self,
        temperatures: Sequence[Temperature],
        now: Readings | None,
        *,
        fahrenheit: bool,
    ) -> tuple[LimitRow, ...]:
        rows: list[LimitRow] = []
        for part, sensors in _parts(temperatures):
            lead = _lead(sensors)
            limit, highest = self._limit(part, sensors), _highest(sensors)
            known: list[float] = []
            if now is not None:
                values = (now.temperatures.get(t.identifier) for t in sensors)
                known = [value for value in values if value is not None]
            reading = format_temperature(
                max(known, default=None), fahrenheit=fahrenheit
            )
            help_text = f"Now {reading}" if known else "No reading now"
            maximum = lead.maximum_c
            if part.board is not None:
                maximum = None
            if maximum is not None:
                shown = format_temperature(maximum, fahrenheit=fahrenheit)
                if part.source is None:
                    # It may be an SSD, which can have a higher one.
                    help_text += f", hard disks allow up to {shown}"
                    maximum = None
                else:
                    help_text += f", maximum {shown}"
            rows.append(
                LimitRow(
                    part.name,
                    limit,
                    min(_LOWEST_C, highest),
                    highest,
                    format_temperature(limit, fahrenheit=fahrenheit)
                    if limit
                    else "No limit",
                    help_text,
                    maximum,
                    on_board=part.board is not None,
                    can_be_removed=_can_have_none(part, lead),
                    first=0 if limit else _first(max(known, default=0.0), highest),
                )
            )
        return tuple(rows)

    def by_sensor(self, temperatures: Sequence[Temperature]) -> dict[str, float]:
        """Not for those of an unknown part, which the user's own curves follow: people
        could not change that limit here, so the overheat protection's own counts."""
        limits: dict[str, float] = {}
        for part, sensors in _parts(temperatures):
            if not (own := self._limit(part, sensors)):
                continue
            # Negative for a limit that only a known maximum allows.
            lower = _below_protection(_lead(sensors)) - own
            for one in sensors:
                limit = _below_protection(one) - lower
                limits[one.identifier] = min(
                    float(limit), guards.highest_limit(one), self._most(part, one)
                )
        return limits

    def lowered(
        self, limits_c: Mapping[str, int], temperatures: Sequence[Temperature]
    ) -> PartLimits:
        """A copy with lower limits for some parts. A higher one than now has no effect:
        only people at the window may raise a limit."""
        copy = self._copy()
        for part, sensors in _parts(temperatures):
            if (wanted := limits_c.get(part.name)) is not None:
                now = self._limit(part, sensors)
                copy._chosen[part.name] = min(wanted, now) if now else wanted
        return copy

    def no_higher_than(self, limits: Mapping[str, float]) -> PartLimits:
        """A copy with the limits of an earlier test, by temperature, where those are
        lower. They count until choose() changes the part."""
        copy = self._copy()
        copy._at_most = limits
        return copy

    def _copy(self) -> PartLimits:
        copy = PartLimits(self.level, self._chosen)
        copy.is_chosen, copy._earlier = self.is_chosen, self._earlier
        return copy

    def _limit(self, part: Part, sensors: Sequence[Temperature]) -> int:
        highest = _highest(sensors)
        wanted = self._wanted(part, sensors) or math.inf
        wanted = min(wanted, self._most(part, _lead(sensors)))
        if wanted == math.inf:
            return _NO_LIMIT
        return max(math.floor(min(wanted, highest)), min(_LOWEST_C, highest))

    def _most(self, part: Part, one: Temperature) -> float:
        if part.name in self._changed:
            return math.inf
        return self._at_most.get(one.identifier, math.inf)

    def _wanted(self, part: Part, sensors: Sequence[Temperature]) -> int:
        chosen = self._chosen.get(part.name)
        if chosen or (chosen is not None and _can_have_none(part, _lead(sensors))):
            return chosen
        if chosen is not None and part.board is None:
            return _LOWEST_C
        earlier = self._earlier.get(_lead(sensors).identifier)
        # Hard disks had the usual limit of an SSD at first, which nobody chose.
        if earlier is not None and (part.source or earlier <= _highest(sensors)):
            return round(earlier)
        return self._usual(self.level, part, sensors)

    def _usual(self, level: Level, part: Part, sensors: Sequence[Temperature]) -> int:
        lead = _lead(sensors)
        if part.board is not None:
            if lead.maximum_c is not None:
                return round(FIRST_LIMIT_C)
            # The user's own curves follow this one, so the test protects it anyway.
            return round(lead.limit_c - FULL_SPEED_C) if lead.guarded else _NO_LIMIT
        usual = min(_USUAL_C[part.name], _below_protection(lead))
        if part.source is None:
            return usual
        below = _BELOW_MAXIMUM_C[level]
        if lead.maximum_c is not None:
            limit = math.floor(lead.maximum_c - below)
            return max(limit, min(_LOWEST_C, _highest(sensors)))
        return usual - max(0, below - _BELOW_MAXIMUM_C["medium"])


def highest_limit(temperature: Temperature) -> float | None:
    """What the page allows for this one. None for a part without a row there."""
    part = part_of(temperature)
    if not part.known and part.board is None:
        return None
    return guards.highest_limit(temperature)


class TooHigh(NamedTuple):
    """Parts of the PC whose limit in a saved test gives no curves any more."""

    maximum_is_lower: tuple[str, ...]
    """There is no room between the limit and the maximum that is known now."""
    maximum_is_unknown: tuple[str, ...]
    """Only a known maximum allows such a limit."""


def too_high(
    limits: Mapping[str, float],
    temperatures: Sequence[Temperature],
    known_then: Mapping[str, float] | None = None,
) -> TooHigh:
    """known_then: the maximums at the time of the test, or None if it did not save
    them. Older versions had higher limits only for NVIDIA cards, up to 85 °C for one
    with 95 °C. So these still count, although the driver may not tell now.

    Some sensors in a CPU, such as that of its cache, never have a maximum. One of these
    hides nothing as long as that of the CPU is known."""
    lower: list[str] = []
    unknown: list[str] = []
    known = {device_of(t.identifier) for t in temperatures if t.maximum_c is not None}
    for one in temperatures:
        part, limit = part_of(one), limits.get(one.identifier)
        if limit is None or (not part.known and part.board is None):
            continue
        if one.maximum_c is not None or part.source is None:
            # For RAM, SSDs and the board, nobody has to know a maximum. But the page
            # allows no higher limit, so the file is from somewhere else, or damaged.
            if limit > guards.highest_limit(one):
                lower.append(part.name)
        elif part.source is not None:
            never_had_one = known_then is not None and one.identifier not in known_then
            if never_had_one and device_of(one.identifier) in known:
                continue
            highest = guards.highest_limit(one)
            if known_then is None:
                highest = max(highest, _USUAL_C[part.name])
            if limit > highest:
                unknown.append(part.name)
    return TooHigh(tuple(dict.fromkeys(lower)), tuple(dict.fromkeys(unknown)))


def lead_of(temperatures: Sequence[Temperature], part: str) -> Temperature | None:
    """The sensor whose limit the row of this part shows."""
    found = next((s for p, s in _parts(temperatures) if p.name == part), None)
    return None if found is None else _lead(found)


def _parts(
    temperatures: Sequence[Temperature],
) -> list[tuple[Part, list[Temperature]]]:
    return [
        (part, found)
        for part, found in by_part(temperatures)
        if part.known or (part.board is not None and not part.is_hidden)
    ]


def _can_have_none(part: Part, lead: Temperature) -> bool:
    return part.board is not None and not lead.guarded


def _first(now_c: float, highest: int) -> int:
    return min(max(_FIRST_C, math.ceil(now_c) + _ABOVE_NOW_C), highest)


def _lead(sensors: Sequence[Temperature]) -> Temperature:
    """The one that may get least hot. Not the GPU in a CPU, if there is a separate
    one."""

    def place(one: Temperature) -> tuple[float, float]:
        return one.limit_c, math.inf if one.maximum_c is None else one.maximum_c

    return min(separate_gpus(sensors) or sensors, key=place)


def _highest(sensors: Sequence[Temperature]) -> int:
    return round(guards.highest_limit(_lead(sensors)))


def _below_protection(temperature: Temperature) -> int:
    """The highest limit where nobody knows the maximum."""
    return round(guards.highest_limit(replace(temperature, maximum_c=None)))
