"""Fans and pumps that follow a fan which gets a new curve, and have none themselves.

They would slow down with it, and nobody measured what they cool. So each keeps the
speeds that it had with the user's own curves, or runs at 100% where nobody can tell.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass

from ..fancontrol.following import Followed
from ..fancontrol.rpc import Sensor
from .config import as_object, identifier, number, objects, text
from .speeds import FULL

_HIGHEST = 0
_PROBE = "AcoustiCurve"
"""A fan that is not there, to ask what follows from a curve."""


@dataclass(frozen=True)
class Kept:
    """How a follower runs without the fan that it followed."""

    fan: str
    follows: tuple[str, ...]
    """The fans with new curves that it followed, by identifier."""
    curves: tuple[str, ...]
    """The user's own curves that those had. It runs at the highest of them."""
    least: float
    """Percent. It never runs slower than this."""


def keep_speeds(section: Mapping[str, object], planned: Collection[str]) -> list[Kept]:
    """section: with the user's own curves on every fan. planned: get new ones."""
    before = _Before(section)
    kept: list[Kept] = []
    for fan in before.controls:
        if fan in planned:
            continue
        following = before.followed.of(fan, planned)
        leaders = tuple(leader for leader in following.fans if leader in planned)
        if leaders or following.unclear:
            curves, least = before.speeds(fan) or ((), FULL)
            kept.append(Kept(fan, leaders, curves, least))
    return kept


type _Speeds = tuple[tuple[str, ...], float]
"""The highest of these curves, and at least this percent."""


class _Before:
    """What fans got from the user's own curves, without the fans in between."""

    def __init__(self, section: Mapping[str, object]) -> None:
        self.controls = {identifier(c): c for c in objects(section, "Controls")}
        self._section = section
        self._curves = {text(c, "Name"): c for c in objects(section, "FanCurves")}
        self._sensors = [Sensor(fan, "Control", "", "", None) for fan in self.controls]
        self._sensors += [
            Sensor(identifier(s), "Rpm", "", "", None)
            for s in objects(section, "FanSensors")
        ]
        self.followed = Followed({"FanControl": section}, self._sensors)

    def _follows_no_fan(self, curve: str) -> bool:
        probe = {
            "Identifier": _PROBE,
            "Enable": True,
            "SelectedFanCurve": {"Name": curve},
        }
        section = {**self._section, "Controls": [*self.controls.values(), probe]}
        following = Followed({"FanControl": section}, self._sensors).of(_PROBE)
        return not following.fans and not following.unclear

    def speeds(self, fan: str, seen: Collection[str] = ()) -> _Speeds | None:
        """None where they cannot be told, or not as curves."""
        control = self.controls.get(fan, {})
        if fan in seen or control.get("Enable") is not True:
            return None
        if control.get("ManualControl") is True:
            return (), number(control, "ManualControlValue", FULL)
        curve = text(as_object(control.get("SelectedFanCurve")), "Name")
        return self._of_curve(curve, {*seen, fan})

    def _of_curve(self, name: str, seen: Collection[str]) -> _Speeds | None:
        curve = self._curves.get(name)
        # One that contains itself has no speed.
        if curve is None or name in seen or curve.get("CommandMode") not in (None, 0):
            return None
        if self._follows_no_fan(name):
            return (name,), 0.0
        if leader := identifier(curve.get("SelectedControl")):
            return self._of_leader(leader, curve, seen)
        if curve.get("SelectedMixFunction") != _HIGHEST:
            return None
        seen = {*seen, name}
        curves, least = dict[str, None](), 0.0
        for part in objects(curve, "SelectedFanCurves"):
            found = self._of_curve(text(part, "Name"), seen)
            if found is None:
                return None
            curves |= dict.fromkeys(found[0])
            least = max(least, found[1])
        return tuple(curves), least

    def _of_leader(
        self, leader: str, sync: Mapping[str, object], seen: Collection[str]
    ) -> _Speeds | None:
        """With an offset below zero the follower was slower than this, never faster."""
        control = self.controls.get(leader, {})
        found = self.speeds(leader, seen)
        if (
            found is None
            or number(sync, "SelectedOffset") > 0
            or number(control, "SelectedOffset") > 0
        ):
            return None
        curves, least = found
        return curves, max(least, number(control, "MinimumPercent"))
