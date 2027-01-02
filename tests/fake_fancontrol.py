"""A stand-in for a running FanControl: it loads configs and follows their curves.

What it has loaded is kept in a file, so a second process sees the same FanControl.
"""

import json
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

from acousticurve.fancontrol.model import FanControlError, NoAnswerError
from acousticurve.fancontrol.rpc import Sensor

CPU = "/amdcpu/0/temperature/2"
GPU = "/gpu-nvidia/0/temperature/0"
DIMM = "/memory/dimm/1/temperature/0"
EXHAUST = "/lpc/chip/0/control/0"
FRONT = "/lpc/chip/0/control/1"
PUMP = "/lpc/chip/0/control/2"
EMPTY = "/lpc/chip/0/control/3"


def graph(name: str, source: str, *points: str) -> dict[str, object]:
    return {
        "Name": name,
        "IsHidden": False,
        "CommandMode": 0,
        "SelectedTempSource": {"Identifier": source},
        "Points": list(points),
        "MaximumTemperature": 100,
        "MinimumTemperature": 20,
        "MaximumCommand": 100,
        "HysteresisConfig": {"ResponseTimeUp": 2},
    }


def control(identifier: str, name: str, **changes: object) -> dict[str, object]:
    return {
        "NickName": name,
        "Identifier": identifier,
        "IsHidden": False,
        "Enable": True,
        "SelectedFanCurve": {"Name": "Quiet"},
        "SelectedOffset": 5,
        "PairedFanSensor": {
            "Identifier": identifier.replace("control", "fan"),
            "Mode": 1,
        },
        "SelectedStart": 16,
        "SelectedStop": 7,
        "MinimumPercent": 20,
        "MaximumPercent": 90,
        "SelectedCommandStepUp": 8,
        "SelectedCommandStepDown": 3,
        "ManualControlValue": 50,
        "ManualControl": False,
        "ForceApply": False,
        "Calibration": [[1, 0, False], [50, 700, True], [100, 1400, False]],
        **changes,
    }


def user_config() -> dict[str, object]:
    """Curves on the processor through a Time sensor, on the memory, and on nothing."""
    return {
        "__VERSION__": "289",
        "MainWindow": {"Fahrenheit": False, "Accent": "grün"},
        "FanControl": {
            "FanCurves": [
                graph("Quiet", "Time/Slow CPU", "50,30", "90,100"),
                graph("Memory", DIMM, "50,30", "60,100"),
                graph("Old card", "/gpu-old/0/temperature/0", "50,30", "60,100"),
                {"Name": "Flat", "IsHidden": False, "CommandMode": 0},
            ],
            "Controls": [
                control(EXHAUST, "Exhaust"),
                control(
                    FRONT,
                    "Front",
                    SelectedFanCurve={"Name": "Memory"},
                    PairedFanSensor={"Mode": 0, "Identifier": None},
                ),
                control(PUMP, "Cooler", SelectedFanCurve=None, ManualControl=True),
                control(EMPTY, "Nothing here", IsHidden=True, Enable=False),
            ],
            "FanSensors": [],
            "CustomSensors": [
                {
                    "SelectedTempSource": {"Identifier": CPU},
                    "NickName": "Slow CPU",
                    "Identifier": "Time/Slow CPU",
                    "IsHidden": False,
                    "SelectedTime": 20,
                }
            ],
            "TemperatureSensors": [
                {"Identifier": DIMM, "IsHidden": False, "NickName": "Left memory"}
            ],
        },
    }


def sensors() -> list[Sensor]:
    chip = "Some Board"
    return [
        Sensor(CPU, "Temperature", "Core (Tctl/Tdie)", "Some CPU", 45.0),
        Sensor(GPU, "Temperature", "GPU Core", "Some Card", 40.0),
        Sensor(DIMM, "Temperature", "DIMM #1", "Some Memory", 42.0),
        Sensor("Time/Slow CPU", "Temperature", "Slow CPU", "Time", 45.0),
        Sensor("/lpc/chip/0/fan/0", "Rpm", "Fan #1", chip, 700.0),
        Sensor("/lpc/chip/0/fan/1", "Rpm", "Fan #2", chip, 0.0),
        Sensor("/lpc/chip/0/fan/2", "Rpm", "Fan #3 / Pump", chip, 2000.0),
        Sensor("/lpc/chip/0/fan/3", "Rpm", "Fan #4", chip, 0.0),
        Sensor(EXHAUST, "Control", "Fan #1", chip, 30.0),
        Sensor(FRONT, "Control", "Fan #2", chip, 30.0),
        Sensor(PUMP, "Control", "Fan #3 / Pump", chip, 50.0),
        Sensor(EMPTY, "Control", "Fan #4", chip, None),
    ]


class FakeStartup:
    """Stands in for what the app keeps in the registry."""

    def __init__(self) -> None:
        self.command: str | None = None
        self.configs: dict[str, str] = {}
        self.fails = False

    def add(self, command: str) -> None:
        self._check()
        self.command = command

    def remove(self) -> None:
        self._check()
        self.command = None

    def keep_config(self, test: str, config: str) -> None:
        self._check()
        self.configs[test] = config

    def kept_config(self, test: str) -> str | None:
        return self.configs.get(test)

    def drop_config(self, test: str) -> None:
        self._check()
        self.configs.pop(test, None)

    def _check(self) -> None:
        if self.fails:
            raise PermissionError(13, "Access is denied")


class Clock:
    """Time that passes only while something sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.on_sleep: Callable[[], None] = lambda: None

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.on_sleep()


class FakeFanControl:
    def __init__(self, folder: Path, shown: Sequence[Sensor] | None = None) -> None:
        self._updates = 0
        self.sensor_calls = 0
        self.frozen = False
        """It answers, but reads no sensor and moves no fan."""
        self.config = folder / "mine.json"
        self._log = folder / "loads.txt"
        self._sensors = {s.identifier: s for s in shown or sensors()}
        self.answers = True
        self.refuses: list[bool] = []
        """What the next loads do; when it runs out they succeed."""
        self.gets: Callable[[str, float], float | None] = lambda fan, percent: percent
        """What a fan shows and runs at when a curve asks for a percent."""
        self.on_look: Callable[[Mapping[str, float | None]], None] = lambda now: None
        """Gets what each fan on a curve is asked for, before any value is shown."""
        self.held = 0
        """For so many loads, another program has the file open in which FanControl
        notes the config that it starts with. It goes without the note, says nothing,
        and does not catch up when the same config is loaded again."""
        self._noted = folder / "noted.txt"
        self.unreadable = 0
        """So many looks at that file fail."""
        self.on_load: Callable[[Path], None] = lambda path: None
        """After each load that worked."""
        self.load_is_lost = False
        """It says yes, but goes on with the config it had."""
        self.drops_on_load = False
        """It loads the config, and then stops answering."""

    @classmethod
    def with_config(
        cls,
        folder: Path,
        config: Mapping[str, object] | None = None,
        shown: Sequence[Sensor] | None = None,
    ) -> FakeFanControl:
        folder.mkdir(parents=True, exist_ok=True)
        text = json.dumps(config or user_config(), ensure_ascii=False)
        fake = cls(folder, shown)
        fake.config.write_text(text, encoding="utf-8-sig")
        return fake

    @property
    def loads(self) -> list[Path]:
        try:
            return [Path(p) for p in _read(self._log).splitlines()]
        except FileNotFoundError:
            return []

    def set_value(self, identifier: str, value: float | None) -> None:
        old = self._sensors[identifier]
        self._sensors[identifier] = Sensor(
            identifier, old.kind, old.name, old.origin, value
        )

    def known(self, identifier: str) -> float | None:
        """Without a look at the curves."""
        return self._sensors[identifier].value

    def add(self, sensor: Sensor) -> None:
        self._sensors[sensor.identifier] = sensor

    def remove(self, identifier: str) -> None:
        del self._sensors[identifier]

    def _check(self) -> None:
        if not self.answers:
            raise NoAnswerError("FanControl is not answering.")

    def sensors(self) -> list[Sensor]:
        self._check()
        self.sensor_calls += 1
        self._updates += not self.frozen
        clock = Sensor("/amdcpu/0/clock/1", "Frequency", "Core", "", self._updates)
        shown = self.values(self._sensors)
        now = [
            Sensor(i, s.kind, s.name, s.origin, shown[i])
            for i, s in self._sensors.items()
        ]
        return [*now, clock]

    def values(self, identifiers: Iterable[str]) -> dict[str, float | None]:
        self._check()
        follows = {i: self.gets(i, p) for i, p in self._commands().items()}
        self.on_look(follows)
        known = {i: s.value for i, s in self._sensors.items()}
        return {i: follows.get(i, known.get(i)) for i in identifiers}

    def current_config(self) -> Path:
        self._check()
        loads = self.loads
        return loads[-1] if loads else self.config

    def remembered_config(self) -> Path | None:
        if self.unreadable:
            self.unreadable -= 1
            raise FanControlError("The file cannot be read now.")
        if self._noted.exists():
            return Path(self._noted.read_text(encoding="utf-8"))
        return self.config

    def config_folder(self) -> Path:
        return self.config.parent

    def start_with(self, path: Path) -> None:
        """After a restart of the PC. Without a file there, it controls no fan."""
        with self._log.open("a", encoding="utf-8") as file:
            file.write(f"{path}\n")

    def load_config(self, path: Path) -> None:
        self._check()
        before = self.current_config()
        if self.refuses and self.refuses.pop(0):
            raise FanControlError("FanControl did not accept the config.")
        json.loads(path.read_text(encoding="utf-8-sig"))
        if self.load_is_lost:
            return
        with self._log.open("a", encoding="utf-8") as file:
            file.write(f"{path}\n")
        if path != before:
            if self.held:
                self.held -= 1
            else:
                self._noted.write_text(str(path), encoding="utf-8")
        self.on_load(path)
        if self.drops_on_load:
            self.answers = False
            raise FanControlError("FanControl is not answering.")

    def _commands(self) -> dict[str, float]:
        """What each control on a curve gets from the loaded config."""
        config = _parsed(_read(self.current_config()))["FanControl"]
        curves = {c["Name"]: c for c in config["FanCurves"]}
        files = {
            c["Identifier"]: Path(c["FileFullName"])
            for c in config["CustomSensors"]
            if "FileFullName" in c
        }

        customs = {c["Identifier"]: c for c in config["CustomSensors"]}
        controls = {c["Identifier"]: c for c in config["Controls"]}

        def temperature(identifier: str) -> float | None:
            if identifier in files:
                try:
                    return float(_read(files[identifier]))
                except FileNotFoundError:
                    return None
            if identifier in controls:
                return command(identifier)
            known = self._sensors.get(identifier)
            if known is not None:
                return known.value
            made = customs.get(identifier, {})
            parts = made.get("SelectedSensors") or [made.get("SelectedTempSource")]
            values = [temperature(p["Identifier"]) for p in parts if p]
            return max((v for v in values if v is not None), default=None)

        @lru_cache(None)  # many fans share the curves of the overheat protection
        def follow(name: str) -> float | None:
            """None without a value: a mix goes on with its other curves."""
            curve = curves.get(name, {})
            if "SelectedControl" in curve:
                followed = command(curve["SelectedControl"]["Identifier"])
                offset = curve.get("SelectedOffset", 0)
                if followed is None:
                    return None
                if curve.get("Proportional"):
                    return min(followed * (1 + offset / 100), 100.0)
                return min(max(followed + offset, 0.0), 100.0)
            if "SelectedFanCurves" in curve:
                parts = [follow(c["Name"]) for c in curve["SelectedFanCurves"]]
                known = [p for p in parts if p is not None]
                mixed = _MIXES[curve.get("SelectedMixFunction", 0)]
                return mixed(known) if known else None
            if "Percent" in curve:
                return float(curve["Percent"])
            source = curve.get("SelectedTempSource") or {}
            celsius = temperature(source.get("Identifier", ""))
            if celsius is None:
                return None
            return _between(_points(*curve["Points"]), celsius)

        def command(identifier: str) -> float | None:
            control = controls.get(identifier)
            if control is None:
                return None
            if control["ManualControl"]:
                asked = control["ManualControlValue"]
            elif control["Enable"] and (control["SelectedFanCurve"] or {}):
                asked = follow(control["SelectedFanCurve"]["Name"])
            else:
                asked = None
            if asked is None:
                return None
            asked += control["SelectedOffset"]
            return min(max(asked, control["MinimumPercent"]), control["MaximumPercent"])

        asked = {
            c["Identifier"]: command(c["Identifier"])
            for c in config["Controls"]
            if c["Enable"]
            and not c["ManualControl"]
            and (c["SelectedFanCurve"] or {}).get("Name") in curves
        }
        return {fan: percent for fan, percent in asked.items() if percent is not None}


_parsed = lru_cache(maxsize=32)(json.loads)
"""The same text gives the same config. Nobody here changes what it returns."""


def _read(path: Path) -> str:
    """Every time, as FanControl does: tests and a second process write these files."""
    with path.open("rb", buffering=0) as file:
        return file.read().decode("utf-8-sig")


@lru_cache(maxsize=512)
def _points(*texts: str) -> list[tuple[float, ...]]:
    return [tuple(float(n) for n in text.split(",")) for text in texts]


_MIXES: tuple[Callable[[Sequence[float]], float], ...] = (
    max,
    lambda parts: min(math.fsum(parts), 100.0),
    lambda parts: math.fsum(parts) / len(parts),
    min,
    lambda parts: max(parts[0] - math.fsum(parts[1:]), 0.0),
)
"""As FanControl numbers them: maximum, sum, average, minimum, subtract."""


def _between(points: list[tuple[float, ...]], x: float) -> float:
    if x <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in pairwise(points):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]
