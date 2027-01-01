"""Which speed sensor belongs to a fan.

People pair the two in FanControl. It also pairs some by itself, and then its config
names no sensor, and its connection does not tell which one it took. Its author says
that the fans on a mainboard never have such a default. For those of a graphics card,
it is the sensor with the same number: so were all pairs in the configs that people
published. Other devices may have a default too, but nobody knows which ones.
"""

import re
from collections.abc import Mapping

from .config import section, text
from .options import is_graphics
from .rpc import Sensor

_BY_ITSELF, _REMOVED = 0, 2
"""FanControl's modes. 1 is paired by people. Before version 289 there were none."""
_CONTROL = re.compile(r"/control(?=/|$)")


def speed_sensor_of(
    identifier: str, entry: Mapping[str, object], sensors: Mapping[str, Sensor]
) -> str | None:
    """entry: what the config says of this fan. It may name a sensor that is gone."""
    pair = section(entry, "PairedFanSensor")
    mode = pair.get("Mode")
    if mode == _REMOVED:
        return None
    named = text(pair, "Identifier")
    if named is None and mode == _BY_ITSELF and is_graphics(identifier):
        return _default_of_card(identifier, sensors)
    return named


def _default_of_card(identifier: str, sensors: Mapping[str, Sensor]) -> str | None:
    """None if it shows that it does not work: 0 while the fan gets some speed. At 0%
    the card may just let it rest."""
    speed = sensors.get(_CONTROL.sub("/fan", identifier))
    if speed is None or speed.kind != "Rpm" or speed.value is None:
        return None
    fan = sensors.get(identifier)
    if speed.value == 0 and fan is not None and fan.value:
        return None
    return speed.identifier
