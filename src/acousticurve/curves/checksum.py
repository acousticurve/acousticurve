"""Tells whether a config still asks for the same speeds as before."""

import hashlib
import json
from collections.abc import Collection, Mapping

from .basis import skipped_speeds
from .config import identifier, objects, section_of, text
from .speeds import FULL

_NO_EFFECT = frozenset(
    ("Name", "NickName", "Identifier", "IsHidden", "PairedFanSensor", "Calibration")
)
"""What people see, and what does not change how fast a fan runs."""


def checksum(config: Mapping[str, object]) -> str:
    """The same for two configs if all fans run alike with them.

    FanControl writes a config anew whenever something in it changes: in another order,
    with more keys or fewer. Names do not count, nor does what no fan uses.
    """
    content = _Content(section_of(config)).of_fans()
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


class _Content:
    """Each fan with its own settings, and with its curve and its temperatures in place
    of their names."""

    def __init__(self, section: Mapping[str, object]) -> None:
        self._controls = objects(section, "Controls")
        self._curves = {text(c, "Name"): c for c in objects(section, "FanCurves")}
        self._sensors = {identifier(s): s for s in objects(section, "CustomSensors")}

    def of_fans(self) -> dict[str, object]:
        """Only those that FanControl controls."""
        fans: dict[str, object] = {}
        for control in self._controls:
            by_hand = control.get("ManualControl") is True
            unused = "SelectedFanCurve" if by_hand else "ManualControlValue"
            used = {key: value for key, value in control.items() if key != unused}
            if control.get("Enable") is not True or not (
                by_hand or used.get("SelectedFanCurve")
            ):
                continue
            # Some versions do not have this one.
            if used.get("MaximumPercent") == FULL:
                del used["MaximumPercent"]
            used["skips"] = [[*speeds] for speeds in skipped_speeds(control)]
            fans[identifier(control)] = self._entry(used, ())
        return fans

    def _entry(
        self, entry: Mapping[str, object], seen: Collection[str]
    ) -> dict[str, object]:
        """Without what is empty, zero or off: another version may leave it out."""
        found = {
            key: _points(value) if key == "Points" else self._value(value, seen)
            for key, value in entry.items()
            if key not in _NO_EFFECT
        }
        return {key: value for key, value in found.items() if value}

    def _value(self, value: object, seen: Collection[str]) -> object:
        if isinstance(value, dict):
            return self._object({str(key): item for key, item in value.items()}, seen)
        if isinstance(value, list):
            items = [self._value(item, seen) for item in value]
            if any(isinstance(item, dict) for item in value):
                # Which curve or sensor comes first does not matter.
                items.sort(key=lambda item: json.dumps(item, sort_keys=True))
            return items
        return _plain(value)

    def _object(self, value: Mapping[str, object], seen: Collection[str]) -> object:
        """Often the name of a curve or a sensor."""
        for name, entries in (
            (text(value, "Name"), self._curves),
            (text(value, "Identifier"), self._sensors),
        ):
            if name in entries and name not in seen:
                return self._entry(entries[name], (*seen, name))
            if name:
                return name
        return self._entry(value, seen)


def _points(value: object) -> object:
    """FanControl writes each as a text, such as "40,25"."""
    if not isinstance(value, list):
        return _plain(value)
    points: list[object] = []
    for point in value:
        try:
            points.append([_plain(float(part)) for part in str(point).split(",")])
        except ValueError:
            points.append(str(point))
    return points


def _plain(value: object) -> object:
    """20 and 20.0 are the same, and so are 55.2551 and 55.25511."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return round(float(value), 3)
    return value
