"""A typical PC that runs: loads heat it, faster fans cool it, and it can be heard."""

import math
from collections.abc import Mapping
from functools import cache
from pathlib import Path
from typing import Literal

from fake_fancontrol import FakeFanControl, FakeStartup
from synth import RATE, fan_audio, room_rumble
from typical_pcs import TypicalPC

from acousticurve.dsp.arrays import Floats
from acousticurve.fancontrol.link import FanControlLink
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.measure.cooling_model import Load, Shares
from acousticurve.measure.loads import few_of

_WATTS: dict[Load, float] = {"cpu": 110.0, "gpu": 180.0, "ram": 5.0}
_CHIP_C: dict[Load, float] = {"cpu": 18.0, "gpu": 10.0, "ram": 2.0}
"""The chip is this much warmer than its cooler, after a few seconds."""
_COOLER_C: dict[Load, float] = {"cpu": 12.0, "gpu": 14.0, "ram": 6.0}
"""The cooler with every fan at full speed, after some minutes."""
_CHIP_S, _COOLER_S = 3.0, 40.0
_CARD_SLOWEST, _CARD_OWN = 30.0, 38.0
_CARD_TURNS_S, _CARD_RESTS_S = 45.0, 30.0
STARTS_AT, STOPS_BELOW = 35.0, 12.0
"""Percent. As a real fan does, one that turns goes on at speeds at which it would not
start."""
_AWAKE_S = 60.0
"""A card that sleeps while it is idle shows its values for so long after its load."""
_HOT_CORE_C = 6.0
"""Hotter with a few busy cores than with all of them, whatever the fans do."""
_FIXED = ("Limit", "Warning", "Critical", "Distance")


type CardFans = Literal["obeys", "held", "stops", "restless"]
"""What a graphics card does with its fans at 0%. It holds them at 30%; or it has them
back and they stop; or it has them back, and starts and stops them by itself. One that
obeys shows what FanControl asks for, at any percent."""


class _Watchdog:
    def stop(self) -> None:
        pass


class RunningPC:
    """The clock, which only moves in sleep and while recording, and the loads. It is
    also the microphone."""

    name = "Desk Mic"
    mode = "exclusive"
    rate = RATE
    error: str | None = None

    def __init__(
        self,
        pc: TypicalPC,
        folder: Path,
        *,
        card: CardFans = "obeys",
        hums: Mapping[str, float] | None = None,
    ) -> None:
        """hums: the fans that hum, each at one percent."""
        self.pc = pc
        self._card = card
        self._hums = hums or {}
        self._takes = 0
        self.fake = FakeFanControl.with_config(folder / "theirs", pc.config, pc.sensors)
        self.link = FanControlLink(
            self.fake, folder / "work", FakeStartup(), lambda state_file: _Watchdog()
        )
        self.fake.gets = self._gets
        self._turning = dict.fromkeys(pc.fans, True)
        self.blocked: set[str] = set()
        """These do not start, whatever they are asked for."""
        self.board_stops: set[str] = set()
        """Not on a curve in FanControl, and the board stops them by itself."""
        self.along: dict[str, str] = {}
        """Gets what that other fan gets, as on one connector, whatever is shown."""
        self.sensors_along: dict[str, tuple[str, float]] = {}
        """Speeds that nothing in FanControl is said to drive: this much of a fan's."""
        self.fake.on_look = self._turn
        self.now = 0.0
        self._seen = 0.0
        self._loads: Shares = {}
        self._busy = 0
        """Cores under the CPU load, if not all of them."""
        self._card_at = -math.inf
        """When the card last had something to do."""
        self._chip = dict.fromkeys(pc.heats, 0.0)
        self._cooler = dict.fromkeys(pc.heats, 0.0)

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        if self.now - self._seen >= 1:
            self._seen = self.now
            self._warm()

    # LiveMicrophone

    def record(self, seconds: float) -> tuple[Floats, int]:
        whole = max(int(seconds), 1)
        sound = fan_sound(0, 9, self._takes % 4, whole, hums=False).copy()
        sound += room_rumble(self._takes % 5, len(sound))
        for number, fan in enumerate(self.pc.fans):
            percent = self._runs_at(fan)
            if percent:
                sound += fan_sound(
                    round(_full_rpm(number) * percent / 100),
                    (9, 7, 11)[number % 3],
                    10 * number + self._takes % 4,
                    whole,
                    hums=self._hums.get(fan) == percent,
                )
        self._takes += 1
        self.sleep(seconds)
        return sound[: round(seconds * RATE)], RATE

    # The fans

    def _gets(self, fan: str, percent: float) -> float | None:
        if "/gpu-" not in fan or self._card == "obeys":
            return percent
        if self._asleep(fan):
            return None
        if percent > 0 or self._card == "held":
            return max(percent, _CARD_SLOWEST)
        starts = self.now % (_CARD_TURNS_S + _CARD_RESTS_S) >= _CARD_RESTS_S
        return _CARD_OWN if self._card == "restless" and starts else 0.0

    def _asleep(self, fan: str) -> bool:
        return any(s.identifier == fan and s.value is None for s in self.pc.sensors)

    def turns(self, fan: str) -> bool:
        self.fake.values([])
        return self._turning[fan]

    def _runs_at(self, fan: str) -> float:
        percent = self.fake.values([fan])[fan] or 0.0
        return percent if self._turning[fan] else 0.0

    def _turn(self, percents: Mapping[str, float | None]) -> None:
        """Whenever somebody looks. A board without a speed signal goes on showing what
        it shows."""
        speeds = {s.identifier: s.value for s in self.pc.sensors if s.kind == "Rpm"}
        for number, fan in enumerate(self.pc.fans):
            needed = STOPS_BELOW if self._turning[fan] else STARTS_AT
            if "/gpu-" in fan:
                needed = 0.1
            if fan not in percents:
                continue
            self._turning[fan] = (percents[fan] or 0.0) >= needed and (
                self._turning[fan] or fan not in self.blocked
            )
        for fan in self.pc.fans:
            if fan in self.along:
                self._turning[fan] = self._turning[self.along[fan]]
            if fan in self.board_stops:
                self._turning[fan] = False
        for number, fan in enumerate(self.pc.fans):
            sensor = fan.replace("/control/", "/fan/")
            known = speeds.get(sensor)
            if fan not in percents and fan not in self.board_stops:
                continue
            if known or (known is not None and "/gpu-" in fan):
                asked = percents.get(self.along.get(fan, fan)) or 0.0
                percent = asked if self._turning[fan] else 0.0
                rpm = _full_rpm(number) * percent / 100
                self.fake.set_value(sensor, float(round(rpm)))
        for sensor, (fan, share) in self.sensors_along.items():
            rpm = self.fake.known(fan.replace("/control/", "/fan/")) or 0.0
            self.fake.set_value(sensor, float(round(rpm * share)))

    # LoadRunner

    def available(self) -> list[Load]:
        return [*self.pc.heats]

    def few_cores(self) -> list[int]:
        return few_of(8, 14)

    def start(self, shares: Shares, seconds: float, cores: int = 0) -> None:
        self._loads = shares
        self._busy = cores

    def running(self) -> bool:
        return bool(self._loads)

    def stop(self) -> None:
        self._loads = {}

    def _warm(self) -> None:
        if self._loads.get("gpu"):
            self._card_at = self.now
        percents = self.fake.values(self.pc.fans).values()
        known = [percent for percent in percents if percent is not None]
        slow = 1 - sum(known) / len(known) / 100 if known else 0
        for load in self.pc.heats:
            share = self._loads.get(load, 0)
            chip = _CHIP_C[load] * share
            cooler = _COOLER_C[load] * (1 + slow) * share
            if load == "cpu" and self._busy:
                chip, cooler = chip + _HOT_CORE_C, cooler * 0.8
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
        idle = sensor.value
        if sensor.identifier in self.pc.awake:
            if self.now - self._card_at > _AWAKE_S:
                self.fake.set_value(sensor.identifier, None)
                return
            idle = self.pc.awake[sensor.identifier]
        if load is None or idle is None or fixed:
            return
        if sensor.kind == "Temperature" and idle < 200:
            warmer = self._chip[load] + self._cooler[load]
            self.fake.set_value(sensor.identifier, idle + warmer)
        elif sensor.kind == "Power":
            more = _WATTS[load] * self._loads.get(load, 0)
            self.fake.set_value(sensor.identifier, idle + more)


def _full_rpm(number: int) -> float:
    return 1300 + 110 * number


@cache
def fan_sound(rpm: int, blades: int, seed: int, seconds: int, *, hums: bool) -> Floats:
    """Kept, as most fans hold their speed for most of a test."""
    return fan_audio(
        rpm,
        seed=seed,
        blades=blades,
        seconds=seconds,
        bumps={1: 15.0} if hums else {},
    )
