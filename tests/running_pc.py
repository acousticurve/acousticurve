"""A typical PC that runs: loads heat it, and faster fans cool it."""

from collections.abc import Sequence
from pathlib import Path

from fake_fancontrol import FakeFanControl, FakeStartup
from typical_pcs import TypicalPC

from acousticurve.fancontrol.link import FanControlLink
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.measure.cooling_model import Load

_WATTS: dict[Load, float] = {"cpu": 110.0, "gpu": 180.0, "ram": 5.0}
_CHIP_C: dict[Load, float] = {"cpu": 18.0, "gpu": 10.0, "ram": 2.0}
"""The chip is this much warmer than its cooler, after a few seconds."""
_COOLER_C: dict[Load, float] = {"cpu": 12.0, "gpu": 14.0, "ram": 6.0}
"""The cooler with every fan at full speed, after some minutes."""
_CHIP_S, _COOLER_S = 3.0, 40.0
_FIXED = ("Limit", "Warning", "Critical", "Distance")


class _Watchdog:
    def stop(self) -> None:
        pass


class RunningPC:
    """The clock, which only moves in sleep, and the loads."""

    def __init__(self, pc: TypicalPC, folder: Path) -> None:
        self.pc = pc
        self.fake = FakeFanControl.with_config(folder / "theirs", pc.config, pc.sensors)
        self.link = FanControlLink(
            self.fake, folder / "work", FakeStartup(), lambda state_file: _Watchdog()
        )
        self.now = 0.0
        self._seen = 0.0
        self._loads: tuple[Load, ...] = ()
        self._chip = dict.fromkeys(pc.heats, 0.0)
        self._cooler = dict.fromkeys(pc.heats, 0.0)

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        if self.now - self._seen >= 1:
            self._seen = self.now
            self._warm()

    # LoadRunner

    def available(self) -> list[Load]:
        return [*self.pc.heats]

    def start(self, loads: Sequence[Load], seconds: float) -> None:
        self._loads = tuple(loads)

    def running(self) -> bool:
        return bool(self._loads)

    def stop(self) -> None:
        self._loads = ()

    def _warm(self) -> None:
        percents = self.fake.values(self.pc.fans).values()
        known = [percent for percent in percents if percent is not None]
        slow = 1 - sum(known) / len(known) / 100 if known else 0
        for load in self.pc.heats:
            busy = load in self._loads
            chip = _CHIP_C[load] if busy else 0
            cooler = _COOLER_C[load] * (1 + slow) if busy else 0
            self._chip[load] += (chip - self._chip[load]) / _CHIP_S
            self._cooler[load] += (cooler - self._cooler[load]) / _COOLER_S
        for sensor in self.pc.sensors:
            self._show(sensor)

    def _show(self, sensor: Sensor) -> None:
        load = next(
            (
                load
                for load, device in self.pc.heats.items()
                if sensor.identifier.startswith(device)
            ),
            None,
        )
        fixed = any(word in sensor.name for word in _FIXED)
        if load is None or sensor.value is None or fixed:
            return
        if sensor.kind == "Temperature" and sensor.value < 200:
            warmer = self._chip[load] + self._cooler[load]
            self.fake.set_value(sensor.identifier, sensor.value + warmer)
        elif sensor.kind == "Power":
            more = _WATTS[load] if load in self._loads else 0
            self.fake.set_value(sensor.identifier, sensor.value + more)
