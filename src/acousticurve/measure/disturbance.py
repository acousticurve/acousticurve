"""Whether something else in the PC changed its sound while a recording was made."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from statistics import median

from ..fancontrol.model import Readings

# A fan that nobody sets moved: by more than both of these.
_MOVED = 0.05
_MOVED_RPM = 30.0
# The processor or graphics card has more to do than at the background.
_BUSIER_PERCENT = 25.0
_MORE_POWER = 0.25
_MORE_POWER_W = 30.0
_BUSY_PERCENT = 50.0
"""Worth telling before a test."""
_ENOUGH_TO_TRIM = 4

_NAMES = {"cpu": "CPU", "gpu": "GPU"}


@dataclass(frozen=True)
class Spread:
    low: float
    typical: float
    high: float


@dataclass(frozen=True)
class Surroundings:
    """What the rest of the PC did during one recording."""

    fans: Mapping[str, Spread] = field(default_factory=dict)
    """The rpm by name of every fan but those that the test was moving."""
    usage: Mapping[str, Spread] = field(default_factory=dict)
    """Percent of "cpu" and "gpu", where it is known."""
    power_w: Mapping[str, Spread] = field(default_factory=dict)


def summarise(seen: Sequence[Readings], names: Mapping[str, str]) -> Surroundings:
    """names: of the fans in FanControl to look at, by identifier."""
    return Surroundings(
        spreads([{n: r.rpm.get(i) for i, n in names.items()} for r in seen])
        | spreads([r.other_rpm for r in seen]),
        spreads([r.usage for r in seen]),
        spreads([r.power_w for r in seen]),
    )


def disturbance(now: Surroundings, before: Surroundings | None) -> str | None:
    """What spoiled a recording, such as "CPU load went up"; None if nothing did.

    before: at the background that it is compared with.
    """
    earlier = before or Surroundings()
    for name, rpm in now.fans.items():
        old = earlier.fans.get(name, rpm)
        if _moved(rpm.low, rpm.high) or _moved(old.typical, rpm.typical):
            return f"{name} changed speed"
    for source, percent in now.usage.items():
        old = earlier.usage.get(source, percent)
        if percent.typical - old.typical > _BUSIER_PERCENT:
            return f"{_NAMES[source]} load went up"
    for source, watts in now.power_w.items():
        old = earlier.power_w.get(source, watts)
        if watts.typical - old.typical > max(_MORE_POWER_W, _MORE_POWER * old.typical):
            return f"{_NAMES[source]} power draw went up"
    return None


def same_level(one: Surroundings, other: Surroundings) -> bool:
    """Both steady, and with the same going on."""
    return disturbance(one, other) is None and disturbance(other, one) is None


def faster_fans(now: Surroundings, before: Surroundings) -> set[str]:
    return {
        name
        for name, rpm in now.fans.items()
        if (old := before.fans.get(name)) is not None
        and rpm.typical > old.typical
        and _moved(old.typical, rpm.typical)
    }


def other_fans_changed(now: Surroundings, before: Surroundings) -> bool:
    """Alone they can make the fans' sound another one."""
    return any(
        _moved(rpm.low, rpm.high)
        or _moved(before.fans.get(name, rpm).typical, rpm.typical)
        for name, rpm in now.fans.items()
    )


def busy_with(usage: Mapping[str, float | None]) -> str:
    """Such as "CPU at 98%"; empty when the PC has little to do."""
    return ", ".join(
        f"{name} at {percent:.0f}%"
        for source, name in _NAMES.items()
        if (percent := usage.get(source)) is not None and percent >= _BUSY_PERCENT
    )


def _moved(one: float, other: float) -> bool:
    return abs(one - other) > max(_MOVED_RPM, _MOVED * max(one, other))


def spreads(seen: Sequence[Mapping[str, float | None]]) -> dict[str, Spread]:
    values: dict[str, list[float]] = {}
    for one in seen:
        for name, value in one.items():
            if value is not None:
                values.setdefault(name, []).append(value)
    return {name: _spread(sorted(found)) for name, found in values.items()}


def _spread(values: list[float]) -> Spread:
    """Without the lowest and highest: a sensor sends an odd value now and then."""
    kept = values[1:-1] if len(values) >= _ENOUGH_TO_TRIM else values
    return Spread(kept[0], median(kept), kept[-1])
