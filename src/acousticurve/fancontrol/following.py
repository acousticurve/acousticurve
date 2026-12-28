"""Which fans run as another fan does.

In FanControl a fan can follow another one: with a Sync curve, a mix with such a curve
in it, or a curve on the speed of a fan or on a custom sensor made from it. What a test
does to a fan it then does to its followers too, although nobody ticked them.
"""

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .config import objects, section, text
from .rpc import Sensor

type _Node = tuple[Literal["curve", "sensor", "control"], str]

_OF_CURVE = {"Name", "SelectedTempSource", "SelectedFanCurves", "SelectedControl"}
_OF_SENSOR = {
    "Name",
    "NickName",
    "Identifier",
    "FileFullName",
    "SelectedTempSource",
    "SelectedSensors",
}
_OF_CONTROL = {
    "Name",
    "NickName",
    "Identifier",
    "PairedFanSensor",
    "MatchingFanSensor",
    "SelectedFanCurve",
}
"""The fields that name something, as far as this app knows them."""


@dataclass(frozen=True)
class Following:
    fans: tuple[str, ...] = ()
    """The controls it follows, directly or through others."""
    unclear: str = ""
    """What may name another fan in a way this app does not know. Empty if nothing."""


class Followed:
    """Everything in a config that can make one fan follow another."""

    def __init__(self, config: Mapping[str, object], sensors: Sequence[Sensor]) -> None:
        inner = section(config, "FanControl")
        self._controls = _by(inner, "Controls", "Identifier")
        self._curves = _by(inner, "FanCurves", "Name")
        self._custom = _by(inner, "CustomSensors", "Identifier")
        self._kinds = {s.identifier: s.kind for s in sensors}
        self._turned_by: defaultdict[str, set[str]] = defaultdict(set)
        for fan, entries in self._controls.items():
            self._turned_by[fan.replace("/control/", "/fan/")].add(fan)
            for pair in ("PairedFanSensor", "MatchingFanSensor"):
                for entry in entries:
                    if (speed := text(section(entry, pair), "Identifier")) is not None:
                        self._turned_by[speed].add(fan)

    def of(self, fan: str, taken: Collection[str] = ()) -> Following:
        """taken: fans that a test sets, so that their own curves do not matter."""
        found: dict[str, None] = {}
        unclear = ""
        waiting: list[_Node] = [("control", fan)]
        seen = set(waiting)
        while waiting:
            kind, name = waiting.pop(0)
            if kind == "control" and name != fan:
                found[name] = None
                if name in taken:
                    continue
            following = self._behind(kind, name)
            if following is None:
                unclear = unclear or name
                continue
            waiting += [node for node in following if node not in seen]
            seen.update(following)
        return Following(tuple(found), unclear)

    def _behind(self, kind: str, name: str) -> list[_Node] | None:
        """What this one gets its value from. None if that is not certain."""
        match kind:
            case "control":
                return self._behind_control(name)
            case "curve":
                return self._behind_curve(name)
            case _:
                return self._behind_sensor(name)

    def _behind_control(self, name: str) -> list[_Node] | None:
        entries = self._controls.get(name)
        if entries is None:
            return None
        found: list[_Node] = []
        for entry in entries:
            if entry.get("Enable") is not True or entry.get("ManualControl") is True:
                continue
            if self._names_more(entry, _OF_CONTROL):
                return None
            curve = section(entry, "SelectedFanCurve")
            if curve:
                found.append(("curve", text(curve, "Name") or ""))
        return found

    def _behind_curve(self, name: str) -> list[_Node] | None:
        found: list[_Node] = []
        for entry in self._curves.get(name, [{}]):
            known = _OF_CURVE & entry.keys() - {"Name"}
            if not (known or "Percent" in entry) or self._names_more(entry, _OF_CURVE):
                return None
            for part in objects(entry.get("SelectedFanCurves")):
                found.append(("curve", text(part, "Name") or ""))
            source = text(section(entry, "SelectedTempSource"), "Identifier")
            if source is not None:
                found.append(("sensor", source))
            control = text(section(entry, "SelectedControl"), "Identifier")
            if control is not None:
                found.append(("control", control))
        return found

    def _behind_sensor(self, name: str) -> list[_Node] | None:
        if name in self._custom:
            return self._behind_custom(name)
        if name in self._controls or self._kinds.get(name) == "Control":
            return [("control", name)]
        if fans := self._turned_by.get(name):
            return [("control", fan) for fan in sorted(fans)]
        return None if self._kinds.get(name) == "Rpm" else []

    def _behind_custom(self, name: str) -> list[_Node] | None:
        found: list[_Node] = []
        for entry in self._custom[name]:
            known = {"SelectedTempSource", "SelectedSensors", "FileFullName"}
            if not known & entry.keys() or self._names_more(entry, _OF_SENSOR):
                return None
            sources = [
                section(entry, "SelectedTempSource"),
                *objects(entry.get("SelectedSensors")),
            ]
            for source in sources:
                if (identifier := text(source, "Identifier")) is not None:
                    found.append(("sensor", identifier))
        return found

    def _names_more(self, entry: Mapping[str, object], known: Collection[str]) -> bool:
        """Whether a field that this app does not know names a fan, curve or sensor."""
        return any(self._names(v) for key, v in entry.items() if key not in known)

    def _names(self, value: object) -> bool:
        if isinstance(value, str):
            return any(
                value in names
                for names in (self._controls, self._curves, self._custom, self._kinds)
            )
        if isinstance(value, dict):
            return any(self._names(part) for part in value.values())
        return isinstance(value, list) and any(self._names(part) for part in value)


def _by(
    inner: Mapping[str, object], key: str, field: str
) -> dict[str, list[dict[str, object]]]:
    """A list, as nothing keeps two curves from having one name."""
    found: dict[str, list[dict[str, object]]] = {}
    for entry in objects(inner.get(key)):
        if (name := text(entry, field)) is not None:
            found.setdefault(name, []).append(entry)
    return found
