"""Test the user's fans through a running FanControl."""

import json
import logging
import math
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from itertools import chain
from pathlib import Path
from threading import Event, RLock
from typing import Protocol

from . import restart, stall, watchdog
from .card_limit import Card, nvidia_cards
from .checks import (
    CPU_COOLER,
    Check,
    FrozenProcessor,
    LostGuards,
    OthersSlowDown,
    Unticked,
    names_a_pump,
    shown_only,
)
from .config import objects, read_config, section, text
from .dotnet import connect_rpc
from .findings import find_gaps
from .floors import Floor
from .following import Followed
from .guards import (
    GUARD_BAND_C,
    LONG_TEST_BAND_C,
    is_believable,
    list_temperatures,
    with_limits,
)
from .listen import ListenedRpc, Listener, own_names
from .model import (
    Fan,
    FanControlError,
    FansStandStillError,
    Finding,
    NewerFanControlError,
    PossiblePump,
    Readings,
    Temperature,
    Told,
    TooWarmError,
    UnusedHeader,
    WrongFanControlError,
    without_water,
)
from .options import (
    WHOLE_POWER,
    WHOLE_USAGE,
    is_driven,
    is_graphics,
    stands_still_below,
    turns_from,
)
from .pairing import speed_sensor_of
from .restore import (
    Session,
    TestedFan,
    beat,
    forget,
    give_back,
    is_test_config,
    keep_own_config,
    load_session,
    overwrite,
    run_at_full_speed,
    save_session,
    speed,
    state_path,
    switched_to,
    test_config,
    when_free,
)
from .rpc import Rpc, Sensor
from .stall import GuardWatch
from .startup import RunKey, Startup
from .testconfig import make_test_config, offsets_of_holdable
from .warmth import (
    NO_CPU_HELP,
    ended_by_heat,
    starts_below_c,
    too_warm,
    why_unprotected,
)

_logger = logging.getLogger(__name__)


class _Watchdog(Protocol):
    def stop(self) -> None: ...


@dataclass(frozen=True)
class _Setup:
    """What the user's config and FanControl's sensors say together."""

    config: dict[str, object]
    fans: list[Fan]
    unused: list[UnusedHeader]
    possible_pumps: list[PossiblePump]
    pump_sensors: dict[str, str]
    """Where each of them shows its RPM."""
    temperatures: list[Temperature]
    speed_sensors: dict[str, str]
    """Of the fans that have one."""
    power_sensors: dict[str, list[str]]
    """Of the processor and the graphics cards, where FanControl has them. Many
    processors have graphics of their own, so there can be two."""
    usage_sensors: dict[str, list[str]]
    other_speeds: dict[str, str]
    """By name, the sensors of fans that are not among the fans above."""
    findings: list[Finding]
    fahrenheit: bool
    followed: Followed


@dataclass(frozen=True)
class _Running:
    session: Session
    files: dict[str, Path]
    floors: dict[str, Floor]
    watchdog: _Watchdog
    asleep: Sequence[Temperature] = ()
    """They showed nothing at the start, so FanControl does not guard them."""
    watch: GuardWatch | None = None
    """Only once the test config is loaded."""
    others: OthersSlowDown | None = None
    asked: dict[str, float] = field(default_factory=dict)
    """The percent of each tested fan."""


def connect(
    work_folder: Path,
    told: Told | None = None,
    has_only_an_nvidia_card: Callable[[], bool] = lambda: False,
    listener: Listener | None = None,
) -> FanControlLink:
    """work_folder is the app's own, for what a test needs while it runs.

    has_only_an_nvidia_card: whether Windows has one separate GPU, which is one. Only
    asked if that can decide something, as it may take seconds.
    """
    rpc, told, cards = connect_rpc(), told or Told(), nvidia_cards()
    remind(rpc, work_folder, RunKey())
    return FanControlLink(
        rpc,
        work_folder,
        RunKey(),
        told=told,
        cards=cards,
        only_nvidia=bool(told.gpu_sensor)
        and len(cards) == 1
        and has_only_an_nvidia_card(),
        listener=listener,
    )


def _changed(path: Path) -> int | None:
    """When. None if nobody can tell now."""
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def recover(work_folder: Path) -> bool:
    """Give the fans back if the last test could not. True if there was one."""
    state_file = state_path(work_folder.absolute())
    session = load_session(state_file)
    if session is None:
        return False
    run_at_full_speed(state_file, session)  # also when FanControl is not there
    try:
        rpc = connect_rpc()
    except (WrongFanControlError, NewerFanControlError) as error:
        raise type(error)(
            f"{error} A test was interrupted, and your own config "
            f"{session.user_config.name} may not be loaded yet. You can load it "
            "in FanControl."
        ) from error
    give_back(rpc, state_file, session, RunKey())
    return True


def remind(
    rpc: Rpc, work_folder: Path, startup: Startup, *, loaded: bool = False
) -> None:
    """If FanControl would start with the config of an earlier test, as it can after one
    with version 0.1.1 or older, have it start with the one that it uses now.

    loaded: the app itself has just loaded the one in use, so that any other is wrong.
    """
    try:
        noted = rpc.remembered_config()
    except FanControlError as error:
        _logger.warning("%s", error)
        noted = None
    if not loaded and (noted is None or not is_test_config(noted)):
        return
    current = rpc.current_config()
    if is_test_config(current):
        return  # whoever asks for the user's config hears about it
    if not current.name or current.is_dir():
        return  # it is still starting
    if not current.is_file():
        raise FanControlError(
            "FanControl started without your config, so it doesn't control your fans. "
            "Load your config in FanControl, then try again."
        )
    work_folder = work_folder.absolute()
    state_file = state_path(work_folder)
    session = Session(current, test_config(work_folder))
    try:
        session.test_config.parent.mkdir(parents=True)
        save_session(state_file, session)
    except OSError:
        _logger.warning("no note of the config in use", exc_info=True)
        return
    keep_own_config(session, startup)
    give_back(rpc, state_file, session, startup, slowed=False)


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
        told: Told | None = None,
        cards: Sequence[Card] = (),
        *,
        only_nvidia: bool = False,
        listener: Listener | None = None,
    ) -> None:
        self._rpc = rpc if listener is None else ListenedRpc(rpc, listener)
        self._listener = listener
        self._named: tuple[Path, int | None] | None = None
        """The config that the listener has the names from, and when it was saved."""
        self._told = told or Told()
        self._cards = cards
        self._only_nvidia = only_nvidia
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

    def possible_pumps(self) -> list[PossiblePump]:
        return self._look().possible_pumps

    def temperatures(self) -> list[Temperature]:
        return self._look().temperatures

    def findings(self) -> list[Finding]:
        return self._look().findings

    def user_config(self) -> Path:
        """The file that FanControl uses now. Not for while a test runs."""
        return self._user_config()

    def uses_fahrenheit(self) -> bool:
        return self._look().fahrenheit

    def read(self) -> Readings:
        setup = self._setup or self._look()
        if self._running is not None:
            beat(self._state_file)
            if self._running.watch is not None:
                # First, as nothing below may get an answer, and a caller can wait for
                # the next one.
                self._running.watch.check()
            self._check_config(self._running.session)
            if self._running.watch is not None:
                self._running.watch.look()
                self._running.watch.check()
        fans = [f.identifier for f in setup.fans]
        temperatures = [t.identifier for t in setup.temperatures]
        power, usage = setup.power_sensors, setup.usage_sensors
        wanted = [
            *fans,
            *setup.speed_sensors.values(),
            *temperatures,
            *chain.from_iterable([*power.values(), *usage.values()]),
            *setup.other_speeds.values(),
            *setup.pump_sensors.values(),
        ]
        if self._running is None and self._listener is not None and self._listener.on:
            # One question for both. During a test, GuardWatch looks at all sensors.
            self._name_again(self._listener)
            shown = {s.identifier: s.value for s in self._rpc.sensors()}
            values = {identifier: shown.get(identifier) for identifier in wanted}
        else:
            values = self._rpc.values(wanted)
        tested: set[str] = set()
        others = None if self._running is None else self._running.others
        if self._running is not None:
            for fan, floor in self._running.floors.items():
                floor.follow(values.get(fan), stall.monotonic())
            tested = {_own_speed(fan) for fan in self._running.files}
            for temperature in self._running.asleep:
                value = values.get(temperature.identifier)
                # While a card wakes up, it can show a number that no part has.
                if value is None or not is_believable(value):
                    continue
                if too_warm(temperature, value):
                    text = ended_by_heat(temperature)
                    raise TooWarmError(text, temperature, value)
        return Readings(
            {f: values.get(setup.speed_sensors.get(f, "")) for f in fans},
            {f: values.get(f) for f in fans},
            {t: values.get(t) for t in temperatures},
            {source: _highest(values, found) for source, found in power.items()},
            {source: _highest(values, found) for source, found in usage.items()},
            {
                name: values.get(sensor)
                for name, sensor in setup.other_speeds.items()
                if sensor not in tested
            },
            () if others is None else others.standing,
            () if others is None else others.let_be,
            () if others is None else others.along,
            {pump: values.get(sensor) for pump, sensor in setup.pump_sensors.items()},
        )

    def begin(
        self,
        fans: Sequence[str],
        percent: float,
        limits: Mapping[str, float] | None = None,
        *,
        hold_others: bool = False,
        air_cooled: bool = False,
        cancelled: Event | None = None,
    ) -> None:
        with self._lock:
            if self._running is not None:
                raise FanControlError("A test is already running.")
            if (old := load_session(self._state_file)) is not None:
                give_back(self._rpc, self._state_file, old, self._startup)
            setup = self._look()
            if air_cooled:
                setup = replace(setup, fans=without_water(setup.fans))
            known = {f.identifier for f in setup.fans}
            if not fans or not known.issuperset(fans):
                raise FanControlError("Select the fans to test again.")
            guards = with_limits(setup.temperatures, limits or {})
            values = self._rpc.values([t.identifier for t in guards])
            usual = {t.identifier: t.limit_c for t in setup.temperatures}
            _refuse_unless_safe(
                [_at_limit(guard, limits or {}) for guard in guards],
                values,
                usual,
                setup.fahrenheit,
            )
            # Nobody knows what a guard on a sensor without a value does.
            asleep = [t for t in guards if values.get(t.identifier) is None]
            awake = [t for t in guards if t not in asleep]
            floors = self._floors(setup, fans, hold_others=hold_others)
            others = self._others(setup, fans, floors, air_cooled=air_cooled)
            tested = self._tested(setup, fans)
            band_c = GUARD_BAND_C if limits is None else LONG_TEST_BAND_C
            running = self._prepare(
                setup.config, tested, percent, awake, floors, band_c
            )
            self._running = replace(running, asleep=asleep)
            stopped = cancelled is not None and cancelled.is_set()
            loading = False
            try:
                if stopped:
                    raise FanControlError("The test was stopped before it started.")
                loading = True
                self._switch(self._running.session)
                _logger.info(
                    "The test config is loaded instead of %s, with overheat "
                    "protection for %s",
                    self._running.session.user_config.name,
                    ", ".join(t.name for t in awake),
                )
                names = {f.identifier: f.name for f in setup.fans}
                for fan, floor in running.floors.items():
                    _logger.info(
                        "%s stays on its own curve, at %.0f%% or faster%s",
                        names[fan],
                        floor.percent,
                        ", as it follows a tested fan" if floor.fixed else "",
                    )
                checks: list[Check] = [
                    LostGuards(guards, values, stall.monotonic()),
                    FrozenProcessor(
                        guards, stall.monotonic(), {} if limits is None else usual
                    ),
                    others,
                ]
                others.begin(stall.monotonic())
                asked = dict.fromkeys(fans, percent)
                others.tested_run_at(asked.values(), stall.monotonic())
                watch = GuardWatch(self._rpc, checks)
                self._running = replace(
                    self._running, watch=watch, others=others, asked=asked
                )
            except BaseException:
                self._finish(reload=loading, slowed=loading)
                raise

    def set_percent(self, fan: str, percent: float) -> None:
        running = self._running
        if running is None or fan not in running.files:
            raise FanControlError("This fan is not being tested.")
        command = speed(percent)
        beat(self._state_file)
        if running.watch is not None:
            running.watch.check()
        try:
            when_free(lambda: overwrite(running.files[fan], command))
        except OSError as error:
            raise FanControlError("The fan speed could not be set.") from error
        running.asked[fan] = percent
        if running.others is not None:
            running.others.tested_run_at(running.asked.values(), stall.monotonic())

    def end(self, on_trouble: Callable[[], None] | None = None) -> None:
        with self._lock:
            self._finish(on_trouble=on_trouble)

    def _finish(
        self,
        *,
        reload: bool = False,
        slowed: bool = True,
        on_trouble: Callable[[], None] | None = None,
    ) -> None:
        if self._running is None:
            return
        watch = self._running.watch
        if watch is not None:
            watch.stop()
        still: FansStandStillError | None = None
        # First of all: a look at the sensors or the helper can take seconds to end.
        try:
            give_back(
                self._rpc,
                self._state_file,
                self._running.session,
                self._startup,
                reload=reload,
                slowed=slowed,
                on_trouble=on_trouble,
            )
        except FansStandStillError as error:
            still = error
        self._running.watchdog.stop()
        if watch is not None:
            watch.join()
        self._running = None
        if still is not None:
            raise still

    def _look(self) -> _Setup:
        # During a test FanControl's own config is the test's.
        if self._running is None or self._setup is None:
            path = self._user_config()
            config = read_config(path)
            if self._listener is not None:
                # Before the sensors, which it hears next.
                self._listener.name(own_names(config))
                self._named = path, _changed(path)
            sensors = self._rpc.sensors()
            self._setup = _understand(
                config, sensors, self._told, self._cards, self._only_nvidia
            )
        return self._setup

    def _name_again(self, listener: Listener) -> None:
        """People may rename a sensor in FanControl at any time."""
        if self._named is None:
            return
        path, before = self._named
        changed = _changed(path)
        if changed in (None, before):
            return
        self._named = path, changed
        with suppress(FanControlError):  # FanControl may be writing it
            listener.name(own_names(read_config(path)))

    def _user_config(self) -> Path:
        path = self._rpc.current_config()
        if is_test_config(path) or path.is_relative_to(self._work_folder):
            raise FanControlError(
                "FanControl is still using the config from an earlier test. "
                "Load your own config in FanControl, then try again."
            )
        return path

    def _floors(
        self, setup: _Setup, fans: Sequence[str], *, hold_others: bool
    ) -> dict[str, Floor]:
        """For the other fans, at the speed they have now. Still without their files.

        Raises if one of them could slow down with the tested fans.
        """
        others = [f for f in setup.fans if f.identifier not in fans]
        offsets = offsets_of_holdable(setup.config, [f.identifier for f in others])
        shown = self._rpc.values([*offsets, *setup.speed_sensors.values()])
        floors: dict[str, Floor] = {}
        for fan in others:
            identifier = fan.identifier
            following = setup.followed.of(identifier, fans)
            if following.unclear:
                raise FanControlError(_not_certain(fan, following.unclear))
            percent = shown.get(identifier)
            offset = offsets.get(identifier)
            if leaders := [
                f.name
                for f in setup.fans
                if f.identifier in fans and f.identifier in following.fans
            ]:
                turns = bool(shown.get(setup.speed_sensors.get(identifier, "")))
                if offset is None:
                    raise FanControlError(_cannot_hold(fan, leaders, _IN_RPM))
                if percent is None or (percent <= 0 and turns):
                    raise FanControlError(_cannot_hold(fan, leaders, _NOT_SHOWN))
                floors[identifier] = Floor(Path(), offset, percent, fixed=True)
            elif hold_others and offset is not None and not fan.maybe_pump:
                floors[identifier] = Floor(Path(), offset, percent or 0.0)
        return floors

    def _others(
        self,
        setup: _Setup,
        fans: Sequence[str],
        floors: Mapping[str, Floor],
        *,
        air_cooled: bool,
    ) -> OthersSlowDown:
        """All that turns and is not in the test. Not a graphics card's: it stops its
        fans by itself, unless they have to run at least at a floor because they follow
        a tested fan."""
        sensors = self._rpc.sensors()
        values = {s.identifier: s.value for s in sensors}
        speeds = {s.identifier: s for s in sensors if s.kind == "Rpm"}
        likely = {
            f.identifier: _likely_speed(f.identifier, setup.speed_sensors)
            for f in setup.fans
        }
        tested = {likely[fan] for fan in fans}
        found: list[Unticked] = []
        for fan in setup.fans:
            identifier = fan.identifier
            floor = floors.get(identifier)
            follows = floor is not None and floor.fixed
            if identifier in fans or (is_graphics(identifier) and not follows):
                continue
            sensor = likely[identifier]
            rpm = None if sensor in tested else values.get(sensor)
            danger = "cooler" if fan.for_cpu_cooler else ""
            found.append(
                Unticked(
                    fan.name,
                    identifier,
                    values.get(identifier) if floor is None else floor.percent,
                    sensor if rpm else None,
                    rpm or 0.0,
                    held=floor is not None,
                    danger="pump" if fan.maybe_pump else danger,
                    paired=identifier in setup.speed_sensors,
                )
            )
        watched = tested | {other.speed_sensor for other in found}
        for identifier, sensor in speeds.items():
            if identifier in watched or is_graphics(identifier) or not sensor.value:
                continue
            found.append(shown_only(sensor, sensor.value, air_cooled=air_cooled))
        return OthersSlowDown(
            found,
            {sensor: values.get(sensor) or 0.0 for sensor in tested},
            {
                f.name: likely[f.identifier]
                for f in setup.fans
                if f.identifier in fans and f.identifier not in setup.speed_sensors
            },
            stall.monotonic(),
            air_cooled=air_cooled,
        )

    def _tested(self, setup: _Setup, fans: Sequence[str]) -> tuple[TestedFan, ...]:
        """With what tells afterwards whether they turn again."""
        found: list[TestedFan] = []
        sensors = self._rpc.sensors()
        shown = {s.identifier: s.value for s in sensors if s.kind == "Rpm"}
        percents = {s.identifier: s.value for s in sensors if s.kind != "Rpm"}
        for fan in setup.fans:
            if fan.identifier not in fans:
                continue
            sensor = setup.speed_sensors.get(fan.identifier, _own_speed(fan.identifier))
            rpm = shown.get(sensor)
            turns_from = fan.turns_from
            percent = percents.get(fan.identifier)
            # What turns at this speed now can do so afterwards, calibrated or not. A
            # graphics card may stop its fans by itself.
            if turns_from and rpm and percent and not is_graphics(fan.identifier):
                turns_from = min(turns_from, percent)
            found.append(
                TestedFan(
                    fan.name,
                    fan.identifier,
                    None if rpm is None else sensor,
                    turned=bool(rpm),
                    stands_still_below=fan.stands_still_below,
                    turns_from=turns_from,
                )
            )
        return tuple(found)

    def _prepare(
        self,
        config: Mapping[str, object],
        tested: tuple[TestedFan, ...],
        percent: float,
        guards: Sequence[Temperature],
        floors: Mapping[str, Floor],
        band_c: float,
    ) -> _Running:
        """floors: of the other fans that get one."""
        command = speed(percent)
        session = Session(self._user_config(), test_config(self._work_folder), tested)
        folder = session.test_config.parent
        fans = [fan.control for fan in tested]
        made = make_test_config(config, fans, guards, folder, floors, band_c)
        floors = {f: replace(floors[f], file=file) for f, file in made.floors.items()}
        try:
            folder.mkdir(parents=True)
            for file in made.files.values():
                file.write_bytes(command)
            for floor in floors.values():
                floor.file.write_bytes(b"")
                floor.write()
            session.test_config.write_text(
                json.dumps(made.config, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            save_session(self._state_file, session)
        except OSError as error:
            forget(self._state_file, session, self._startup)
            raise FanControlError(
                f"The test files could not be written to {self._work_folder}."
            ) from error
        keep_own_config(session, self._startup)
        self._restart_covered = restart.prepare(self._state_file, self._startup)
        try:
            helper = self._start_watchdog(self._state_file)
        except BaseException:
            forget(self._state_file, session, self._startup)
            raise
        return _Running(session, made.files, floors, helper)

    def _switch(self, session: Session) -> None:
        self._rpc.load_config(session.test_config)
        if not switched_to(self._rpc, session.test_config):
            raise FanControlError("FanControl did not load the test config.")
        beat(self._state_file)

    def _check_config(self, session: Session) -> None:
        if self._rpc.current_config().name != session.test_config.name:
            raise FanControlError(
                "The test stopped because a different config was loaded in FanControl."
            )


_IN_RPM = "its curve is set in RPM, which the test cannot hold"
_NOT_SHOWN = "FanControl does not show its speed"


def _cannot_hold(fan: Fan, leaders: Sequence[str], why: str) -> str:
    return (
        f"{fan.name} follows {', '.join(leaders)}, and {why}. It "
        f"could stop during the test. {_own_curve(fan)}"
    )


def _not_certain(fan: Fan, unclear: str) -> str:
    return (
        f"{fan.name} might stop during the test, because AcoustiCurve "
        f'does not support "{unclear}" in FanControl. '
        f"{_own_curve(fan)}"
    )


def _own_curve(fan: Fan) -> str:
    """Nobody should tick a pump."""
    own = "its own curve in FanControl, then try again."
    if fan.maybe_pump:
        return f"Give {fan.name} {own}"
    return f"Select {fan.name} too, or give it {own}"


def _at_limit(guard: Temperature, limits: Mapping[str, float]) -> Temperature:
    """As if it had all fans at 100% at the user's own limit, and not above that: a test
    starts with a cool PC."""
    limit = limits.get(guard.identifier, math.inf)
    return replace(guard, limit_c=min(guard.limit_c, limit))


def _refuse_unless_safe(
    guards: Sequence[Temperature],
    values: Mapping[str, float | None],
    usual: Mapping[str, float],
    fahrenheit: bool,
) -> None:
    """usual: the limits without the user's own."""
    if (why := why_unprotected(guards, values)) is not None:
        raise FanControlError(f"{why} {NO_CPU_HELP}")
    for temperature in guards:
        value = values.get(temperature.identifier)
        if value is not None and too_warm(temperature, value):
            shown = _in_unit(value, fahrenheit)
            text = (
                f"{temperature.name} is at {shown}, which is too hot to slow "
                "the fans down. Close demanding programs, let the PC cool "
                "down and try again."
            )
            allowed = replace(temperature, limit_c=usual[temperature.identifier])
            if not too_warm(allowed, value):
                limit = _in_unit(temperature.limit_c, fahrenheit)
                below = _in_unit(starts_below_c(temperature), fahrenheit)
                text = (
                    f"{temperature.name} is at {shown}. You set its limit to {limit}, "
                    f"so the test can only start below {below}. Let the PC cool down, "
                    "then try again."
                )
            raise TooWarmError(text, temperature, value)


def _highest(
    values: Mapping[str, float | None], sensors: Sequence[str]
) -> float | None:
    known = [v for sensor in sensors if (v := values.get(sensor)) is not None]
    return max(known, default=None)


def _understand(
    config: dict[str, object],
    sensors: Sequence[Sensor],
    told: Told,
    cards: Sequence[Card],
    only_nvidia: bool,
) -> _Setup:
    inner = section(config, "FanControl")
    hardware = {s.identifier: s for s in sensors if s.kind == "Control"}
    speeds = {s.identifier: s.value for s in sensors if s.kind == "Rpm"}
    known = {s.identifier: s for s in sensors}
    entries = {
        identifier: entry
        for entry in objects(inner.get("Controls"))
        if (identifier := text(entry, "Identifier")) in hardware
    }
    followed = Followed(config, sensors)
    fans: list[Fan] = []
    speed_sensors: dict[str, str] = {}
    for identifier, entry in entries.items():
        if identifier is None or not _in_use(identifier, entry, known):
            continue
        paired = speed_sensor_of(identifier, entry, known)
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
                stands_still_below(entry),
                CPU_COOLER.search(f"{own_name} {name}") is not None,
                followed.of(identifier).fans,
                turns_from(entry),
            )
        )
    unused = [
        UnusedHeader(identifier, sensor.name)
        for identifier, sensor in hardware.items()
        # Only the motherboard's: nothing can be plugged into a graphics card.
        if identifier.startswith("/lpc/")
        and not _in_use(identifier, entries.get(identifier, {}), known)
    ]
    temperatures = list_temperatures(
        config,
        sensors,
        told.gpu_sensor,
        cards,
        told.maximums,
        only_nvidia=only_nvidia,
    )
    likely = {f: _likely_speed(f.identifier, speed_sensors) for f in fans}
    named = [
        (fan.identifier, fan.name, sensor)
        for fan, sensor in likely.items()
        if fan.maybe_pump
    ]
    named += [
        (s.identifier, f"{s.origin} {s.name}".strip(), s.identifier)
        for s in sensors
        if s.kind == "Rpm"
        and s.identifier not in likely.values()
        and not is_graphics(s.identifier)
        and names_a_pump(s)
    ]
    return _Setup(
        config,
        fans,
        unused,
        [PossiblePump(one, name, speeds.get(sensor)) for one, name, sensor in named],
        {one: sensor for one, _, sensor in named},
        temperatures,
        speed_sensors,
        _power_sensors(sensors),
        _usage_sensors(sensors),
        _other_speeds(sensors, fans, speed_sensors),
        find_gaps(config, sensors, fans, temperatures),
        section(config, "MainWindow").get("Fahrenheit") is True,
        followed,
    )


def _power_sensors(sensors: Sequence[Sensor]) -> dict[str, list[str]]:
    """One for each processor and graphics card: all of its parts together."""
    found: dict[str, list[str]] = {}
    for source, names in WHOLE_POWER.items():
        best: dict[str, Sensor] = {}
        for sensor in sensors:
            if sensor.kind != "Power" or sensor.name not in names:
                continue
            if is_graphics(sensor.identifier) != (source == "gpu"):
                continue
            device = sensor.identifier.rpartition("/")[0]
            rival = best.setdefault(device, sensor)
            if names.index(sensor.name) < names.index(rival.name):
                best[device] = sensor
        if best:
            found[source] = [sensor.identifier for sensor in best.values()]
    return found


def _usage_sensors(sensors: Sequence[Sensor]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for sensor in sensors:
        source = WHOLE_USAGE.get(sensor.name)
        if sensor.kind == "UsagePercent" and source is not None:
            found.setdefault(source, []).append(sensor.identifier)
    return found


def _other_speeds(
    sensors: Sequence[Sensor], fans: Sequence[Fan], speed_sensors: Mapping[str, str]
) -> dict[str, str]:
    """Without the sensor that most likely belongs to a fan nobody paired with one. A
    graphics card's stays, because the card speeds it up by itself."""
    known = {*speed_sensors.values()}
    known |= {_own_speed(i) for f in fans if not is_graphics(i := f.identifier)}
    return {
        f"{s.origin} {s.name}".strip(): s.identifier
        for s in sensors
        if s.kind == "Rpm" and s.identifier not in known
    }


def _own_speed(identifier: str) -> str:
    return identifier.replace("/control/", "/fan/")


def _likely_speed(identifier: str, speed_sensors: Mapping[str, str]) -> str:
    """Without a pair, a fan has most likely the sensor with its own number."""
    return speed_sensors.get(identifier, _own_speed(identifier))


def _in_use(
    identifier: str, entry: Mapping[str, object], sensors: Mapping[str, Sensor]
) -> bool:
    """Something drives it or it turns. Either will do: some fans send no speed. And
    unlike a header, a graphics card's fan is always there, although it often rests."""
    if is_graphics(identifier):
        return True
    if is_driven(entry):
        return True
    paired = speed_sensor_of(identifier, entry, sensors)
    speed = sensors.get(paired or _own_speed(identifier))
    return speed is not None and bool(speed.value)


def _in_unit(celsius: float, fahrenheit: bool) -> str:
    if fahrenheit:
        return f"{celsius * 9 / 5 + 32:.0f} °F"
    return f"{celsius:.0f} °C"
