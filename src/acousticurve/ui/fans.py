"""FanControl: whether it is there, its fans and temperatures, and who has the fans."""

import logging
from collections import deque
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from ..fancontrol.board import FIRST_LIMIT_C, is_board
from ..fancontrol.model import (
    Fan,
    FansStandStillError,
    Finding,
    LongTestLink,
    NewerFanControlError,
    NotPump,
    OwnConfigError,
    PossiblePump,
    Readings,
    Temperature,
    Told,
    UnusedHeader,
    WrongFanControlError,
    without_water,
)
from ..fancontrol.options import is_graphics
from ..measure.disturbance import busy_with, spreads
from ..measure.model import SoundTestPlan
from ..measure.soundtest import estimate_range
from ..units import TemperatureUnit, format_temperature, shows_fahrenheit
from .heat import Obstacle, heat_rows, heat_text, obstacle
from .pages import FanRow, FansPage, FansStatus, Message, Need, Next, Water
from .results import split_reason
from .state import listed, number_of, range_text, unused_text
from .worker import Worker

type FanControlState = Literal["connecting", "connected", "missing"]

_CARD = (
    "GPU fans are not selected by default. The card may not "
    "allow them to stop, which makes other fans harder to "
    "measure."
)
_logger = logging.getLogger(__name__)

_READ_EVERY_S = 1.0
_STUCK_AFTER_S = 30.0
_TRY_AGAIN_S = 5.0
"""While the fans are not back after a test."""
_BUSY_READINGS = 5
"""Opening this window keeps a PC busy for a moment, which does not count."""


@dataclass(frozen=True)
class Found:
    """What FanControl says once, on connecting."""

    link: LongTestLink
    fans: list[Fan]
    unused: list[UnusedHeader]
    temperatures: list[Temperature]
    """The guarded ones: they protect the PC during a test."""
    others: list[Temperature]
    """Only measured, unless they are the board's and people set a limit."""
    findings: list[Finding]
    fahrenheit: bool
    still: str = ""
    """That a fan of the last test does not turn, as nobody was told before."""
    possible_pumps: Sequence[PossiblePump] = ()
    """As they were on connecting."""

    @property
    def with_board(self) -> list[Temperature]:
        """Those that can have a limit in the cooling test."""
        board = [t for t in self.others if is_board(t.identifier)]
        return [*self.temperatures, *board]


class Fans:
    """Belongs to the window's thread, like the session."""

    def __init__(
        self,
        connect: Callable[[Told], LongTestLink],
        worker: Worker,
        clock: Callable[[], float],
    ) -> None:
        self._connect = connect
        self._worker = worker
        self._clock = clock
        self.unit: TemperatureUnit = "same"
        self.gpu_sensor = ""
        """The one that people named for their separate GPU, for the next connection."""
        self.maximums: Mapping[str, float] = {}
        """What people entered, as in Told. The same."""
        self.found: Found | None = None
        self.readings: Readings | None = None
        self._state: FanControlState = "connecting"
        self._message = ""
        self._needs_install = False
        self._needs_update = False
        """AcoustiCurve itself."""
        self.needs_config = False
        """The user's own, which people have to load in FanControl."""
        self._ticks: dict[str, bool] = {}
        self._water_cooled: bool | None = None
        """Whether people have water cooling in their PC. None before they said so."""
        self.water_fans: tuple[str, ...] = ()
        """The fans that this answer counts for, by identifier."""
        self.not_pumps: tuple[NotPump, ...] = ()
        """What people have said is no pump although its name speaks of one: with a
        "no", or by selecting it themselves after a "yes"."""
        self._turned: set[str] = set()
        """The possible pumps that have shown an RPM outside of a test."""
        self._news: Readings | None = None
        """The latest readings that are from outside of a test."""
        self._water_before: Water = ""
        self._reading = False
        self._next_reading = 0.0
        self._connecting = 0
        self._next_try = 0.0
        self._warm_since: float | None = None
        self._unchanged: dict[str, tuple[float | None, float]] = {}
        """What each temperature shows, and since when."""
        self._usage: deque[Mapping[str, float | None]] = deque(maxlen=_BUSY_READINGS)

    def connect(self, *, quietly: bool = False) -> None:
        """quietly: until it succeeds, the window shows what it showed."""
        if not quietly:
            self._state = "connecting"
            self._needs_install = self._needs_update = self.needs_config = False
        self._connecting += 1
        needs_install = needs_update = needs_config = False
        told = Told(self.gpu_sensor, self.maximums)

        def connect() -> Found:
            nonlocal needs_install, needs_update, needs_config
            still = ""
            try:
                try:
                    link = self._connect(told)
                except FansStandStillError as error:
                    still = str(error)
                    link = self._connect(told)
            except WrongFanControlError:
                needs_install = True
                raise
            except NewerFanControlError:
                needs_update = True
                raise
            except OwnConfigError:
                needs_config = True
                raise
            temperatures = link.temperatures()
            return Found(
                link,
                link.fans(),
                link.unused_headers(),
                [t for t in temperatures if t.guarded],
                [t for t in temperatures if not t.guarded],
                link.findings(),
                link.uses_fahrenheit(),
                still,
                link.possible_pumps(),
            )

        def connected(found: Found) -> None:
            self._connecting -= 1
            self._connected(found)

        def failed(message: str) -> None:
            self._connecting -= 1
            self._next_try = self._clock() + _TRY_AGAIN_S
            if not quietly or needs_config > self.needs_config:
                self.lose(message)
                self._needs_install = needs_install
                self._needs_update = needs_update
                self.needs_config = needs_config

        self._worker.submit(connect, connected, failed)

    def keep_trying(self, later_s: float = 0.0) -> None:
        """Connecting gives the fans of the last test back.

        later_s: how much longer to wait each time, where nothing is urgent."""
        waits = self._connecting or self._clock() < self._next_try + later_s
        if self.found is None and not waits:
            self.connect(quietly=True)

    def tick(self, identifier: str, ticked: bool) -> None:
        self._ticks[identifier] = ticked
        fan = self._by_identifier(identifier)
        if fan is None or not _by_name(fan) or self._water() not in ("yes", ""):
            return
        others = [one for one in self.not_pumps if one.identifier != identifier]
        said = [NotPump(identifier, fan.name, turned=True)] if ticked else []
        self.not_pumps = (*others, *said)

    def remember_water(
        self,
        cooled: bool | None,
        fans: tuple[str, ...],
        not_pumps: tuple[NotPump, ...],
    ) -> None:
        """An answer from an earlier run."""
        self._water_cooled, self.water_fans = cooled, fans
        self.not_pumps = not_pumps

    def answer_water(self, cooled: bool | None) -> None:
        """This decides anew, also about fans that people have ticked by hand before."""
        now = [f.identifier for f in self._board_fans()]
        # One that comes and goes, as FanControl may list it only while it turns, is no
        # reason to ask again and again.
        before = self.water_fans if cooled is self._water_cooled is not None else ()
        self.water_fans = (
            () if cooled is None else tuple(dict.fromkeys([*before, *now]))
        )
        # What they selected after a yes does not tell whether it turned.
        said = self.not_pumps if self._water_cooled is False else ()
        self._turned |= {one.identifier for one in said if one.turned}
        known = {one.identifier: one for one in said}
        if cooled is False:
            known |= {
                one.identifier: NotPump(
                    one.identifier, one.name, one.identifier in self._turned
                )
                for one in self._named_pumps()
            }
        self.not_pumps = tuple(known.values()) if cooled is False else ()
        self._water_cooled = cooled
        self._forget_ticks()
        self._water_before = self._water()

    def _forget_ticks(self) -> None:
        for fan in () if self.found is None else self.found.fans:
            if fan.maybe_pump or not is_graphics(fan.identifier):
                self._ticks.pop(fan.identifier, None)

    def look_at_pumps(self) -> None:
        """Not during a test: that makes fans turn which rested before."""
        readings, self._news = self._news, None
        if readings is None or self.found is None:
            return
        for one in self._named_pumps():
            shown = (readings.pump_rpm, readings.rpm)
            if any(rpm.get(one.identifier) for rpm in shown):
                self._turned.add(one.identifier)
        self._forget_ticks_of_a_no()

    def _forget_ticks_of_a_no(self) -> None:
        """What people selected when they knew of no pump says nothing any more."""
        now = self._water()
        if self._water_before == "no" != now:
            self._forget_ticks()
        self._water_before = now

    def _board_fans(self) -> list[Fan]:
        if self.found is None:
            return []
        return [f for f in self.found.fans if not is_graphics(f.identifier)]

    def _by_identifier(self, identifier: str) -> Fan | None:
        fans = () if self.found is None else self.found.fans
        return next((fan for fan in fans if fan.identifier == identifier), None)

    def _named_pumps(self) -> list[PossiblePump]:
        """All that could be a pump by its name, whatever people have said."""
        if self.found is None:
            return []
        fans = [
            PossiblePump(f.identifier, f.name, None)
            for f in self.found.fans
            if f.maybe_pump
        ]
        known = {one.identifier for one in fans}
        shown = self.found.possible_pumps
        return [*fans, *(one for one in shown if one.identifier not in known)]

    def _is_no_pump(self, identifier: str, name: str) -> bool:
        """People have said so, and nothing tells that it is another thing now."""
        return any(
            one.identifier == identifier
            and one.name == name
            and (one.turned or identifier not in self._turned)
            for one in self.not_pumps
        )

    def _is_settled(self, one: PossiblePump) -> bool:
        """After a "no". A speed that FanControl only shows is nothing until it turns:
        boards also show one for a header without anything on it."""
        if self._is_no_pump(one.identifier, one.name):
            return True
        is_fan = self._by_identifier(one.identifier) is not None
        return not is_fan and one.identifier not in self._turned

    def possible_pumps(self, fans: Collection[str] | None = None) -> list[Fan]:
        """Those of these fans, or of all, that could be a pump for all that is known:
        by name, and neither a "no" nor a selection after a "yes" counts for them."""
        found: Sequence[Fan] = () if self.found is None else self.found.fans
        return [
            fan
            for fan in found
            if (fans is None or fan.identifier in fans)
            and _by_name(fan)
            and not self._is_no_pump(fan.identifier, fan.name)
            and not (
                self._water_cooled is False
                and not fan.maybe_pump
                and fan.identifier in self.water_fans
            )
        ]

    def if_no_pump(self) -> str:
        """What people can do about one that is a fan."""
        if self._water() == "ask":
            return "Then answer the question about water cooling on the Fans page."
        return "Only if you are sure that it is a fan, select it on the Fans page."

    def why_no_curves(self, fans: Collection[str]) -> str:
        """Why none of these may get new curves now. Empty if they may."""
        pumps = self.possible_pumps(fans)
        if not pumps:
            return ""
        which = listed([fan.name for fan in pumps])
        if self._water() == "ask":
            return (
                f"{which} could be a pump, which must keep running. Answer the "
                "question about water cooling on the Fans page first."
            )
        return (
            f"{which} could be a pump, which must keep running. Only if you are sure "
            "that it is a fan, select it on the Fans page. Otherwise, run the tests "
            "again without it."
        )

    def lose(self, message: str) -> None:
        _logger.warning("Lost connection to FanControl: %s", message)
        self._state = "missing"
        self._message = message
        self._next_try = self._clock() + _TRY_AGAIN_S
        self.found = None
        self.readings = None
        self._warm_since = None
        self._usage.clear()

    def ask_for_readings(self, *, steadily: bool = False) -> None:
        """steadily: as often as FanControl has new values, which is once a second."""
        found = self.found
        if found is None or self._reading or self._clock() < self._next_reading:
            return
        self._reading = True
        asked = self._clock()
        due = max(self._next_reading, asked - _READ_EVERY_S / 2)

        def show(readings: Readings) -> None:
            self._reading = False
            if found is self.found:
                self.show(readings)
                self._news = readings
                now = self._clock()
                # A second after this one was due, so that none is missed. A FanControl
                # that is slow gets the usual pause.
                if steadily and now - asked < _READ_EVERY_S / 2:
                    self._next_reading = max(due + _READ_EVERY_S, now)

        def lost(message: str) -> None:
            self._reading = False
            if found is self.found:
                self.lose(message)

        self._worker.submit(found.link.read, show, lost)

    def show(self, readings: Readings) -> None:
        first, self.readings = self.readings is None, readings
        if first and self.found is not None:
            for temperature in self.found.temperatures:
                shown = readings.temperatures.get(temperature.identifier)
                _logger.info(
                    "Temperature: %s %s, limit %s",
                    temperature.name,
                    format_temperature(shown, fahrenheit=False),
                    format_temperature(temperature.limit_c, fahrenheit=False),
                )
        for sensor, celsius in readings.temperatures.items():
            if self._unchanged.get(sensor, (None, 0.0))[0] != celsius:
                self._unchanged[sensor] = celsius, self._clock()
        self._usage.append(readings.usage)
        self._next_reading = self._clock() + _READ_EVERY_S
        if self.obstacle() is None:
            self._warm_since = None
        elif self._warm_since is None:
            self._warm_since = self._clock()

    # What the window shows

    @property
    def chosen(self) -> list[Fan]:
        return [f for f in self._fans() if self._is_ticked(f)]

    @property
    def air_cooled(self) -> bool:
        """The whole PC, as people have said. Then nothing in it is a pump."""
        return self._water() == "no"

    def _fans(self) -> list[Fan]:
        """Only these tell what could be a pump for all that is known, as the link does
        in a test with the same answer."""
        if self.found is None:
            return []
        return without_water(self.found.fans) if self.air_cooled else self.found.fans

    def obstacle(self, limits: Mapping[str, float] | None = None) -> Obstacle | None:
        """What about the temperatures keeps a test from starting.

        limits: those of a cooling test, by temperature.
        """
        if self.found is None:
            return None
        temperatures = self.found.temperatures
        if limits:
            guarded = {t.identifier for t in temperatures}
            temperatures = [
                replace(t, limit_c=min(t.limit_c, limits.get(t.identifier, t.limit_c)))
                for t in self.found.with_board
                if t.identifier in guarded
                or (t.identifier in limits and not self._is_stuck(t, limits))
            ]
        since = self._warm_since
        warm_for_s = 0.0 if since is None else self._clock() - since
        return obstacle(temperatures, self.readings, self.fahrenheit, warm_for_s)

    def _is_stuck(self, board: Temperature, limits: Mapping[str, float]) -> bool:
        """It has shown one value for so long that it is no reading. The test then does
        without the limit, unless people set that themselves."""
        if limits[board.identifier] != FIRST_LIMIT_C:
            return False
        _, since = self._unchanged.get(board.identifier, (0.0, self._clock()))
        return self._clock() - since >= _STUCK_AFTER_S

    @property
    def is_connecting(self) -> bool:
        """Also while the window shows what it showed before."""
        return self._connecting > 0

    @property
    def is_missing(self) -> bool:
        """FanControl was looked for and cannot be used."""
        return self._state == "missing"

    def why_not_ready(self) -> str | None:
        """What to do before a test can use FanControl; None when it can."""
        match self._state:
            case "connecting":
                return "Looking for FanControl..."
            case "missing":
                if self._needs_install:
                    return "Install or update FanControl first."
                if self._needs_update:
                    return "Update AcoustiCurve first."
                if self.needs_config:
                    return "Load your own config in FanControl first."
                return "Start FanControl first."
            case "connected":
                return None

    def warning(self, limits: Mapping[str, float] | None = None) -> Message | None:
        found = self.obstacle(limits)
        if found is None:
            return None
        help_text = found.help
        if found.can_retry:
            help_text = "Then press Try again on the Start page."
        return Message("problem", found.fact, f"{found.text} {help_text}")

    def busy(self) -> Message | None:
        """Other programs at work, which a test can do without. It only informs."""
        usage = spreads(list(self._usage))
        found = busy_with({source: s.typical for source, s in usage.items()})
        if not found:
            return None
        return Message(
            "problem",
            f"The PC is under load: {found}.",
            "Close demanding programs for a better result.",
        )

    def status(self) -> FansStatus:
        match self._state:
            case "connecting":
                return FansStatus("looking", "Looking for FanControl", "")
            case "missing":
                what = self._message.split(". ")[0].rstrip(".")
                return FansStatus("lost", "Not connected", what)
            case "connected":
                found = self.obstacle()
                return FansStatus(
                    "own",
                    "Using your settings",
                    self.heat_text(),
                    "" if found is None else found.short,
                )

    def heat_text(self, *, long: bool = False) -> str:
        if self.found is None:
            return ""
        return heat_text(
            self.found.temperatures,
            self.readings,
            fahrenheit=self.fahrenheit,
            long=long,
        )

    def needs(self) -> tuple[Need, Need]:
        """FanControl itself, and a cool PC."""
        name, cool = "FanControl", "A cool PC"
        later = Need(cool, Message("unknown", "", "Shown once FanControl is running."))
        if self._state == "connecting":
            looking = Message("unknown", "", "Looking for FanControl...")
            return Need(name, looking), later
        if self.found is None:
            missing = Message("problem", "", self._message)
            button = "get-fancontrol" if self._needs_install else "try-again"
            return Need(name, missing, "", button, self._needs_install), later
        fans = number_of(len(self.found.fans), "fan")
        running = Need(name, Message("good", "", f"Running, {fans} found"))
        if not self.found.fans:
            text = (
                "FanControl is not controlling any fans yet. Assign a curve "
                "to your fans in FanControl, then try again."
            )
            if not self.found.unused:
                text = (
                    "FanControl cannot control any fans on this PC. This is "
                    "common on laptops."
                )
            running = Need(name, Message("problem", "", text), "", "try-again")
        if self.found.still:
            message = Message("problem", *split_reason(self.found.still))
            running = Need(name, message, "", "try-again")
        in_the_way = self.obstacle()
        if in_the_way is not None:
            message = Message("problem", in_the_way.fact, in_the_way.text)
            button = "try-again" if in_the_way.can_retry else ""
            return running, Need(cool, message, in_the_way.help, button)
        if self.readings is None:
            return running, Need(
                cool, Message("unknown", "", "Reading the temperatures...")
            )
        return running, Need(cool, Message("good", "", self.heat_text(long=True)))

    def page(self) -> FansPage:
        found = self.found
        waits = self.why_not_ready()
        fans = self._fans()
        count = len(self.chosen)
        note = waits or self.why_none_chosen()
        if waits is None and count:
            plan = SoundTestPlan(tuple(f.identifier for f in self.chosen))
            note = f"{number_of(count, 'fan')}, {range_text(estimate_range(plan))}"
        warning = self.warning()
        if self._state == "missing":
            warning = Message("problem", "", self._message)
        return FansPage(
            self._rows([f for f in fans if not f.maybe_pump]),
            self._rows([f for f in fans if f.maybe_pump]),
            "" if found is None else _not_listed(found),
            ()
            if found is None
            else heat_rows(
                found.temperatures, self.readings, fahrenheit=self.fahrenheit
            ),
            warning,
            Next("Set up the microphone", note, waits is None and count > 0),
            "fancontrol-settings" if found and _about_the_card(found) else "",
            self._about_the_pump(),
            self._water(),
        )

    def _rows(self, fans: Sequence[Fan]) -> tuple[FanRow, ...]:
        now = self.readings
        rows: list[FanRow] = []
        for fan in fans:
            speed, percent = "", None
            if now is not None:
                rpm = now.rpm.get(fan.identifier)
                speed = "No RPM" if rpm is None else f"{rpm:,.0f} RPM"
                percent = now.percent.get(fan.identifier)
            rows.append(
                FanRow(fan.identifier, fan.name, self._is_ticked(fan), percent, speed)
            )
        return tuple(rows)

    def _is_ticked(self, fan: Fan) -> bool:
        """A pump can hang on a connector with any name, so none is ticked before
        people say that there is none. A graphics card holds or drives its fans as it
        likes, also when all others are off. That hides the others' hums, so testing
        them is the user's choice."""
        left_out = fan.maybe_pump or is_graphics(fan.identifier)
        at_first = not left_out and self._water() == "no"
        return self._ticks.get(fan.identifier, at_first)

    def _water(self) -> Water:
        fans = self._board_fans()
        if not fans:
            return ""
        now = {fan.identifier for fan in fans}
        if self._water_cooled is None or not now.issubset(self.water_fans):
            return "ask"
        if self._water_cooled:
            return "yes"
        return "no" if all(map(self._is_settled, self._named_pumps())) else "ask"

    def why_none_chosen(self, *, elsewhere: bool = False) -> str:
        """What to do when no fan is ticked. elsewhere: than on the Fans page."""
        there = " on the Fans page first" if elsewhere else ""
        match self._water():
            case "ask":
                first = there or " first"
                return f"Answer the question about water cooling{first}."
            case "yes":
                return f"Select at least one fan that is not the pump{there}."
            case _:
                return f"Select at least one fan{there}."

    def may_go_on(self, identifier: str) -> bool:
        """Whether a test from before may go on with this fan. Then it was ticked, but
        perhaps on another day, and by somebody who had not thought of the pump."""
        ticked = self._ticks.get(identifier)
        if ticked is None:
            fan = self._by_identifier(identifier)
            may_be_pump = fan is not None and fan.maybe_pump
            card = is_graphics(identifier) and not may_be_pump
            return card or self._water() == "no"
        return ticked

    def may_be_asked_for(self, identifier: str) -> bool:
        """By an assistant. It cannot know which one is a pump, so only what people have
        selected, or what the app selects by itself or leaves out only for the noise."""
        fan = next((f for f in self._fans() if f.identifier == identifier), None)
        if fan is None:
            return False
        return self._is_ticked(fan) or (
            not fan.maybe_pump and self.may_go_on(identifier)
        )

    def why_not_go_on(self, fans: Sequence[str], *, elsewhere: bool) -> str:
        """What to do when a test from before may go on with none of these."""
        if self._water() == "ask":
            return self.why_none_chosen(elsewhere=elsewhere)
        found: Sequence[Fan] = () if self.found is None else self.found.fans
        names = [f.name for f in found if f.identifier in fans]
        which = listed(names, "or") if len(names) < 3 else "the remaining fans"
        where = "on the Fans page first" if elsewhere else "to continue"
        if self._water() == "no":
            return f"Select {which} {where}."
        pump = "unless it is the pump" if len(names) == 1 else "but not the pump"
        return f"Select {which} {where}, {pump}."

    def _about_the_pump(self) -> Message | None:
        match self._water():
            case "ask":
                return Message(
                    "unknown",
                    "Does your PC have water cooling?",
                    "For the CPU, the GPU or anything else, including AIO coolers. A "
                    "pump must keep running, so no fans are selected until you answer.",
                )
            case "yes":
                return Message(
                    "none",
                    "Your PC has water cooling.",
                    "One of these may be the pump, which must keep running. Only "
                    "select fans that you are sure about. If you are not sure, "
                    "check in FanControl which one is which. Pumps often run "
                    "above 2,000 RPM at an almost constant speed, but not always.",
                )
            case "no":
                return Message("none", "Your PC has no water cooling.", "")
            case "":
                return None

    @property
    def fahrenheit(self) -> bool:
        fancontrol = self.found is not None and self.found.fahrenheit
        return shows_fahrenheit(self.unit, fancontrol=fancontrol)

    def _connected(self, found: Found) -> None:
        self.found = found
        self._turned |= {one.identifier for one in found.possible_pumps if one.rpm}
        self._forget_ticks_of_a_no()
        self._log(found)
        self._state = "connected"
        self._message = ""
        self.needs_config = False
        self._next_reading = 0.0

    def _log(self, found: Found) -> None:
        for fan in self._fans():
            about = {
                "no RPM reading": not fan.has_speed_signal,
                "could be a pump": fan.maybe_pump,
                "ticked": self._is_ticked(fan),
            }
            _logger.info(
                "Fan: %s", ", ".join([fan.name, *(a for a in about if about[a])])
            )
        if found.unused:
            _logger.info(unused_text(found.unused))
        for finding in found.findings:
            _logger.info(finding.text)


def _by_name(fan: Fan) -> bool:
    """Whether its name speaks of a pump, or of a cooler that can have one: what
    without_water() takes away. Nothing of a graphics card is called after the CPU's."""
    return fan.maybe_pump or (fan.for_cpu_cooler and not is_graphics(fan.identifier))


def _not_listed(found: Found) -> str:
    """The headers that look unused, and what is to know about a graphics card's."""
    parts = (unused_text(found.unused), *_about_the_card(found))
    return " ".join(text for text in parts if text)


def _about_the_card(found: Found) -> list[str]:
    """That FanControl does not even see its fans, or why they are not ticked."""
    texts = [f.text for f in found.findings if f.about == "card-fans"]
    if any(is_graphics(fan.identifier) for fan in found.fans):
        texts.append(_CARD)
    return texts
