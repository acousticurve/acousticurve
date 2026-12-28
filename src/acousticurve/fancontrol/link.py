"""Test the user's fans through a running FanControl."""

import json
import re
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import chain
from pathlib import Path
from threading import RLock
from typing import Protocol

from . import restart, watchdog
from .config import objects, read_config, section, text
from .dotnet import connect_rpc
from .guards import list_temperatures, with_limits
from .model import Fan, FanControlError, Readings, Temperature, UnusedHeader
from .restore import (
    Session,
    beat,
    forget,
    give_back,
    load_session,
    save_session,
    state_path,
    switched_to,
    when_free,
)
from .rpc import Rpc, Sensor
from .stall import StallWatch
from .startup import RunKey, Startup
from .testconfig import make_test_config
from .warmth import NO_TEMPERATURE, too_warm

_WHOLE_DEVICE = re.compile(r"(CPU |GPU )?Package")
_WHOLE_USAGE = {"CPU Total": "cpu", "GPU Core": "gpu"}


class _Watchdog(Protocol):
    def stop(self) -> None: ...


@dataclass(frozen=True)
class _Setup:
    """What the user's config and FanControl's sensors say together."""

    config: dict[str, object]
    fans: list[Fan]
    unused: list[UnusedHeader]
    temperatures: list[Temperature]
    speed_sensors: dict[str, str]
    """Of the fans that have one."""
    power_sensors: dict[str, str]
    """Of the processor and graphics card, where FanControl has one."""
    usage_sensors: dict[str, list[str]]
    """The same; a PC can have two graphics cards."""
    other_speeds: dict[str, str]
    """By name, the sensors of fans that are not among the fans above."""
    fahrenheit: bool


@dataclass(frozen=True)
class _Running:
    session: Session
    files: dict[str, Path]
    watchdog: _Watchdog
    stall: StallWatch | None = None
    """Only once the test config is loaded."""


def connect(work_folder: Path) -> FanControlLink:
    """work_folder is the app's own, for what a test needs while it runs."""
    return FanControlLink(connect_rpc(), work_folder, RunKey())


def recover(work_folder: Path) -> bool:
    """Give the fans back if the last test could not. True if there was one."""
    state_file = state_path(work_folder.absolute())
    session = load_session(state_file)
    if session is None:
        return False
    give_back(connect_rpc(), state_file, session, RunKey())
    return True


class FanControlLink:
    """During a test, read() or set_percent() must be called at least once a minute:
    without a sign of life the watchdog gives the fans back.

    end() keeps trying for two minutes when FanControl does not answer, so a window
    should not call it on its own thread.
    """

    def __init__(
        self,
        rpc: Rpc,
        work_folder: Path,
        startup: Startup,
        start_watchdog: Callable[[Path], _Watchdog] = watchdog.start,
    ) -> None:
        self._rpc = rpc
        self._work_folder = work_folder.absolute()
        self._state_file = state_path(self._work_folder)
        self._startup = startup
        self._start_watchdog = start_watchdog
        self._restart_covered = False
        self._setup: _Setup | None = None
        self._running: _Running | None = None
        self._lock = RLock()  # closing the window may end a test that is starting

    @property
    def restart_covered(self) -> bool:
        return self._restart_covered

    def fans(self) -> list[Fan]:
        return self._look().fans

    def unused_headers(self) -> list[UnusedHeader]:
        return self._look().unused

    def temperatures(self) -> list[Temperature]:
        return self._look().temperatures

    def uses_fahrenheit(self) -> bool:
        return self._look().fahrenheit

    def read(self) -> Readings:
        setup = self._setup or self._look()
        if self._running is not None:
            beat(self._state_file)
            self._check_config(self._running.session)
            if self._running.stall is not None:
                self._running.stall.look()
                self._running.stall.check()
        fans = [f.identifier for f in setup.fans]
        temperatures = [t.identifier for t in setup.temperatures]
        power, usage = setup.power_sensors, setup.usage_sensors
        values = self._rpc.values(
            [
                *fans,
                *setup.speed_sensors.values(),
                *temperatures,
                *power.values(),
                *chain.from_iterable(usage.values()),
                *setup.other_speeds.values(),
            ]
        )
        return Readings(
            {f: values.get(setup.speed_sensors.get(f, "")) for f in fans},
            {f: values.get(f) for f in fans},
            {t: values.get(t) for t in temperatures},
            {source: values.get(sensor) for source, sensor in power.items()},
            {
                source: max(
                    (v for s in found if (v := values.get(s)) is not None),
                    default=None,
                )
                for source, found in usage.items()
            },
            {name: values.get(sensor) for name, sensor in setup.other_speeds.items()},
        )

    def begin(
        self,
        fans: Sequence[str],
        percent: float,
        limits: Mapping[str, float] | None = None,
    ) -> None:
        with self._lock:
            if self._running is not None:
                raise FanControlError("A test is already running.")
            if (old := load_session(self._state_file)) is not None:
                give_back(self._rpc, self._state_file, old, self._startup)
            setup = self._look()
            known = {f.identifier for f in setup.fans}
            if not fans or not known.issuperset(fans):
                raise FanControlError("Choose the fans to test again.")
            guards = with_limits(setup.temperatures, limits or {})
            self._refuse_if_hot(guards, setup.fahrenheit)
            self._running = self._prepare(setup.config, fans, percent, guards)
            try:
                self._switch(self._running.session)
                self._running = replace(self._running, stall=StallWatch(self._rpc))
            except BaseException:
                self._finish(reload=True)
                raise

    def set_percent(self, fan: str, percent: float) -> None:
        running = self._running
        if running is None or fan not in running.files:
            raise FanControlError("This fan is not being tested.")
        speed = _speed(percent)
        beat(self._state_file)
        if running.stall is not None:
            running.stall.check()
        try:
            when_free(lambda: _overwrite(running.files[fan], speed))
        except OSError as error:
            raise FanControlError("The fan's speed could not be set.") from error

    def end(self) -> None:
        with self._lock:
            self._finish()

    def _finish(self, *, reload: bool = False) -> None:
        if self._running is None:
            return
        if self._running.stall is not None:
            self._running.stall.stop()
        give_back(
            self._rpc,
            self._state_file,
            self._running.session,
            self._startup,
            reload=reload,
        )
        self._running.watchdog.stop()
        self._running = None

    def _look(self) -> _Setup:
        # During a test FanControl's own config is the test's.
        if self._running is None or self._setup is None:
            config = read_config(self._user_config())
            self._setup = _understand(config, self._rpc.sensors())
        return self._setup

    def _user_config(self) -> Path:
        path = self._rpc.current_config()
        if path.is_relative_to(self._work_folder):
            raise FanControlError(
                "FanControl is still using the settings of an earlier test. "
                "Choose your own config in FanControl, then try again."
            )
        return path

    def _refuse_if_hot(self, guards: Sequence[Temperature], fahrenheit: bool) -> None:
        if not guards:
            raise FanControlError(NO_TEMPERATURE)
        values = self._rpc.values([t.identifier for t in guards])
        for temperature in guards:
            value = values.get(temperature.identifier)
            if value is None:
                raise FanControlError(
                    f"{temperature.name} shows no temperature right now, "
                    "so the fans cannot be slowed safely."
                )
            if too_warm(temperature, value):
                shown = _in_unit(value, fahrenheit)
                raise FanControlError(
                    f"{temperature.name} is at {shown}, too warm to slow the fans. "
                    "Close what keeps your PC busy, let it cool down and try again."
                )

    def _prepare(
        self,
        config: Mapping[str, object],
        fans: Sequence[str],
        percent: float,
        guards: Sequence[Temperature],
    ) -> _Running:
        speed = _speed(percent)
        token = secrets.token_hex(4)
        folder = self._work_folder / f"test-{token}"
        session = Session(
            self._user_config(), folder / f"acousticurve-test-{token}.json"
        )
        made = make_test_config(config, fans, guards, folder)
        try:
            folder.mkdir(parents=True)
            for file in made.files.values():
                file.write_bytes(speed)
            session.test_config.write_text(
                json.dumps(made.config, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            save_session(self._state_file, session)
        except OSError as error:
            forget(self._state_file, session, self._startup)
            raise FanControlError(
                f"The test's files could not be written to {self._work_folder}."
            ) from error
        self._restart_covered = restart.prepare(self._state_file, self._startup)
        try:
            helper = self._start_watchdog(self._state_file)
        except BaseException:
            forget(self._state_file, session, self._startup)
            raise
        return _Running(session, made.files, helper)

    def _switch(self, session: Session) -> None:
        self._rpc.load_config(session.test_config)
        if not switched_to(self._rpc, session.test_config):
            raise FanControlError("FanControl did not switch to the test's settings.")
        beat(self._state_file)

    def _check_config(self, session: Session) -> None:
        if self._rpc.current_config().name != session.test_config.name:
            raise FanControlError(
                "The test stopped, because FanControl switched to another config."
            )


def _understand(config: dict[str, object], sensors: Sequence[Sensor]) -> _Setup:
    inner = section(config, "FanControl")
    hardware = {s.identifier: s for s in sensors if s.kind == "Control"}
    speeds = {s.identifier: s.value for s in sensors if s.kind == "Rpm"}
    entries = {
        identifier: entry
        for entry in objects(inner.get("Controls"))
        if (identifier := text(entry, "Identifier")) in hardware
    }
    fans: list[Fan] = []
    speed_sensors: dict[str, str] = {}
    for identifier, entry in entries.items():
        if identifier is None or not _in_use(identifier, entry, speeds):
            continue
        paired = text(section(entry, "PairedFanSensor"), "Identifier")
        if paired is not None and speeds.get(paired) is not None:
            speed_sensors[identifier] = paired
        own_name = hardware[identifier].name
        name = text(entry, "NickName") or own_name
        fans.append(
            Fan(
                identifier,
                name,
                identifier in speed_sensors,
                "pump" in f"{own_name} {name}".lower(),
            )
        )
    unused = [
        UnusedHeader(identifier, sensor.name)
        for identifier, sensor in hardware.items()
        # Only the motherboard's: nothing can be plugged into a graphics card.
        if identifier.startswith("/lpc/")
        and not _in_use(identifier, entries.get(identifier, {}), speeds)
    ]
    return _Setup(
        config,
        fans,
        unused,
        list_temperatures(config, sensors),
        speed_sensors,
        _power_sensors(sensors),
        _usage_sensors(sensors),
        _other_speeds(sensors, fans, speed_sensors),
        section(config, "MainWindow").get("Fahrenheit") is True,
    )


def _power_sensors(sensors: Sequence[Sensor]) -> dict[str, str]:
    """The first processor's and graphics card's own, all of its parts together."""
    found: dict[str, str] = {}
    for sensor in sensors:
        if sensor.kind != "Power" or not _WHOLE_DEVICE.fullmatch(sensor.name):
            continue
        source = "gpu" if "gpu" in sensor.identifier.lower() else "cpu"
        found.setdefault(source, sensor.identifier)
    return dict(sorted(found.items()))


def _usage_sensors(sensors: Sequence[Sensor]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for sensor in sensors:
        source = _WHOLE_USAGE.get(sensor.name)
        if sensor.kind == "UsagePercent" and source is not None:
            found.setdefault(source, []).append(sensor.identifier)
    return found


def _other_speeds(
    sensors: Sequence[Sensor], fans: Sequence[Fan], speed_sensors: Mapping[str, str]
) -> dict[str, str]:
    """Without the sensor that most likely belongs to a fan nobody paired with one."""
    known = {speed_sensors.get(f.identifier, _own_speed(f.identifier)) for f in fans}
    return {
        f"{s.origin} {s.name}".strip(): s.identifier
        for s in sensors
        if s.kind == "Rpm" and s.identifier not in known
    }


def _own_speed(identifier: str) -> str:
    return identifier.replace("/control/", "/fan/")


def _in_use(
    identifier: str, entry: Mapping[str, object], speeds: Mapping[str, float | None]
) -> bool:
    """Something drives it or it turns. Either will do: some fans send no speed."""
    driven = entry.get("ManualControl") is True or bool(
        section(entry, "SelectedFanCurve")
    )
    if entry.get("Enable") is True and driven:
        return True
    paired = text(section(entry, "PairedFanSensor"), "Identifier")
    return bool(speeds.get(paired or _own_speed(identifier)))


def _speed(percent: float) -> bytes:
    """Always five characters, so that FanControl never reads a half-written number."""
    if not 0 <= percent <= 100:
        raise ValueError(f"{percent} is not a percent")
    return f"{percent:05.1f}".encode("ascii")


def _overwrite(path: Path, content: bytes) -> None:
    with path.open("r+b", buffering=0) as file:
        file.write(content)


def _in_unit(celsius: float, fahrenheit: bool) -> str:
    if fahrenheit:
        return f"{celsius * 9 / 5 + 32:.0f} °F"
    return f"{celsius:.0f} °C"
