"""What each page of the window shows: words and numbers that are ready to draw.

Session makes these; the window draws them and decides nothing. The words and the rules
are in docs/superpowers/specs/2026-12-28-ui-design.md.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol, override, runtime_checkable

import numpy as np

from ..dsp.arrays import Floats
from ..measure.model import MicrophoneKind
from ..sensors.export import Period
from ..units import TemperatureUnit

if TYPE_CHECKING:
    from ..assistant.desk import Desk

type Page = Literal[
    "start",
    "microphone",
    "fans",
    "test",
    "results",
    "fan",
    "cooling",
    "curves",
    "live",
    "recording",
    "saved",
    "settings",
]
type Mark = Literal["good", "problem", "unknown", "none"]
"""The icon beside a text: a tick, a warning, an i, or nothing."""


@dataclass(frozen=True)
class Message:
    mark: Mark
    fact: str
    """Bold. Can be empty."""
    text: str = ""


@dataclass(frozen=True)
class Next:
    """The page's main button, at the bottom right."""

    label: str
    note: str = ""
    """Beside the button: why it cannot be pressed, or how long it will take."""
    enabled: bool = True


@dataclass(frozen=True)
class RailStep:
    page: Page
    label: str
    state: Literal["done", "current", "later"]
    enabled: bool
    running: bool = False
    """A test goes on there, whichever page is open."""
    group: str = ""
    """The heading above this step and those after it."""


@dataclass(frozen=True)
class FansStatus:
    """The lower left corner, on every page."""

    lamp: Literal["own", "test", "lost", "looking"]
    text: str
    detail: str
    """Two temperatures, or what is wrong."""
    too_warm: str = ""
    """Such as "CPU too warm to test"."""


type Water = Literal["", "ask", "yes", "no"]
"""Whether there is water cooling in the PC. Empty where no fan could be a pump."""
type GpuAnswer = Literal["ask", "yes", "no"]
"""Whether the PC has a separate GPU. ask: people are asked, or want to be again."""
type BarState = Literal["waiting", "measuring", "measured", "hums", "hidden"]


@dataclass(frozen=True)
class Bar:
    percent: float
    height: float
    """From 0 to 1, on one scale for all fans."""
    state: BarState


@dataclass(frozen=True)
class Strip:
    bars: tuple[Bar, ...]
    spoken: str
    """The whole strip as one sentence, for screen readers."""
    lines: tuple[float, ...]
    """The heights of 10 dB above the room, 20 dB and so on. Each sounds about twice as
    loud as the one below, which twice the height of a bar does not."""


@dataclass(frozen=True)
class Need:
    name: str
    message: Message
    help: str = ""
    """A second, smaller line."""
    button: Literal["", "try-again", "get-fancontrol"] = ""
    can_retry: bool = False
    """Show Try again beside Get FanControl, for when it is installed."""


@dataclass(frozen=True)
class StartPage:
    needs: tuple[Need, ...]
    next: Next


@dataclass(frozen=True)
class UpdatePanel:
    """About newer versions: for the Start page, the rail and Settings."""

    asks: bool
    """Nobody has said yet whether the app may look for them once a day."""
    allowed: bool
    found: str
    """Such as "Version 0.1.3 is available". Empty if there is none."""
    url: str
    """What is new in it."""
    last: str
    """When it looked last, and what came of it."""
    can_check: bool


@dataclass(frozen=True)
class MicrophoneRow:
    index: int
    """For Session.choose_device."""
    label: str
    kind: MicrophoneKind | None
    chosen: bool


@dataclass(frozen=True)
class PlaceNow:
    """While people look for a better place for the microphone."""

    advice: str
    share: float
    """How far the fans stand out from the room, from 0 to 1."""
    good_from: float
    """On the same bar."""
    good: bool
    can_go_on: bool
    hint: str
    waits: str
    """That the fans run at full speed on purpose, and for how long at most."""
    starts: str = ""
    """When the fans are recorded, if the microphone stays where it is."""
    at_least: bool = False
    """The fans may stand out by more than the bar shows."""


@dataclass(frozen=True)
class PositionCheck:
    """The first part of the sound test alone, which tells how good the microphone's
    position is."""

    running: bool
    title: str
    """What happens now. Empty before and after."""
    text: str
    """The details of that, or what would happen."""
    messages: tuple[Message, ...]
    """What the latest check found, until the microphone is another one."""
    next: Next
    """The button that starts it."""
    place: PlaceNow | None = None
    stopping: bool = False
    fresh: bool = False
    """The page is open for the first time since a check ended."""


@dataclass(frozen=True)
class CheckPhase:
    name: str
    text: str
    """What it is for, or how warm the PC is."""
    state: Literal["done", "now", "next"]


@dataclass(frozen=True)
class CheckLine:
    name: str
    text: str


@dataclass(frozen=True)
class CheckNow:
    """What the check of the microphone's position has heard so far."""

    phases: tuple[CheckPhase, ...]
    time_left: str
    """Empty once it is done."""
    lines: tuple[CheckLine, ...]
    done: bool
    """The lines are what the check found."""
    spoken: str
    """What is new in the lines, for a screen reader, and not every second."""
    has_full: bool
    """Lines in the chart."""
    has_room: bool
    position: PlaceNow | None = None
    """While people may move the microphone, before anything is recorded."""


@dataclass(frozen=True)
class CheckChart:
    """The fields are those of LivePage, for the same chart."""

    now: Curve
    peaks: Curve
    """The fans at full speed, as they were recorded."""
    tones: tuple[ToneMark, ...]
    room: Curve


@dataclass(frozen=True)
class MicrophonePage:
    real: tuple[MicrophoneRow, ...]
    virtual: tuple[MicrophoneRow, ...]
    kind: MicrophoneKind | None
    """None shows as "Choose, if you know"."""
    advice: str
    state: Literal["off", "busy", "on"]
    message: Message
    can_retry: bool
    level: float | None
    """From 0 to 1 along the bar; None while nothing is heard."""
    highest: float | None
    calibration: str | None
    """The file's name. Shown, like the volume tick, for a measurement microphone."""
    volume_confirmed: bool
    next: Next
    check: PositionCheck | None = None
    hint: str = ""
    """What to do for a list that may not be complete."""


@dataclass(frozen=True)
class FanRow:
    identifier: str
    name: str
    ticked: bool
    percent: float | None
    speed: str
    """Such as "690 RPM" or "No RPM"."""


@dataclass(frozen=True)
class HeatRow:
    name: str
    reading: str
    filled: float
    limit: float
    """Both from 0 to 1 along the bar. The limit is negative if there is none."""
    limit_text: str
    full_names: str
    """For the tooltip."""
    warm: bool = False
    """Too near the limit to start a test: the bar turns amber."""
    group: str = ""
    """A heading above this row and those after it, such as "Others"."""


@dataclass(frozen=True)
class HeatLine:
    name: str
    reading: str
    """The last one."""
    values: tuple[float | None, ...]
    """At each of the chart's minutes; None leaves a gap."""


@dataclass(frozen=True)
class HeatBand:
    kind: Literal["full speed", "off", "fan", "break"]
    """What the ticked fans did. fan: one of them was listened to. break: a line where
    the test went on later."""
    start: float
    end: float
    """In minutes."""
    name: str


@dataclass(frozen=True)
class HeatKey:
    kind: Literal["full speed", "off", "fan", "guard", "break"]
    text: str


@dataclass(frozen=True)
class HeatChart:
    """The temperatures during a sound test, over bands for what the fans did."""

    minutes: tuple[float, ...]
    """Since the test began, of each reading."""
    lines: tuple[HeatLine, ...]
    """Empty before the first reading."""
    bands: tuple[HeatBand, ...]
    present: str
    """The name of the last band while that goes on. Else empty."""
    guards: tuple[float, ...]
    """The minutes at which a guard sped up the fans."""
    speeds_up_from: float | None
    """Where the guard on the CPU starts, or in a cooling test the limit that the
    hottest part has to keep."""
    limits: tuple[float, float]
    levels: tuple[float, ...]
    """Temperatures to draw a line at."""
    unit: str
    until: float
    """The right end, in minutes."""
    times: tuple[float, ...]
    """Minutes to write below."""
    key: tuple[HeatKey, ...]
    spoken: str
    """For screen readers. While a test runs, it changes only with the phase."""
    line_text: str = "Fans speed up above this"
    """On the line at speeds_up_from."""


@dataclass(frozen=True)
class FansPage:
    fans: tuple[FanRow, ...]
    maybe_pumps: tuple[FanRow, ...]
    """By name. None once people have said that there is no water cooling."""
    unused: str
    """Which fans are not listed or not ticked, and why. Can be empty."""
    heat: tuple[HeatRow, ...]
    warning: Message | None
    next: Next
    explained_in: str = ""
    """The page of docs/ that "What this means" opens, about `unused`."""
    pump_note: Message | None = None
    """That a water cooler's pump may hang on one of the fans."""
    water: Water = ""
    """"ask" while the note is a question that waits for an answer."""


@dataclass(frozen=True)
class PartOfTest:
    name: str
    share: float
    """Of the whole time; all parts together make 1."""
    done: float
    """From 0 to 1."""
    current: bool


@dataclass(frozen=True)
class FanInTest:
    name: str
    message: Message
    strip: Strip


@dataclass(frozen=True)
class StepOfTest:
    title: str
    text: str
    time: str


@dataclass(frozen=True)
class SoundTestPage:
    running: bool
    title: str
    text: str
    steps: tuple[StepOfTest, ...]
    """What will happen. Shown before a test."""
    warning: Message | None
    minutes_left: int | None
    parts: tuple[PartOfTest, ...]
    fans: tuple[FanInTest, ...]
    stopping: bool
    next: Next
    """While the test runs, the window shows Stop instead."""
    place: PlaceNow | None = None
    can_skip: bool = False
    """What is left does not belong to a single fan."""
    same_place: Message | None = None
    """The question whether the microphone is still where it was, once the button was
    pressed. Nothing starts before the answer."""


@dataclass(frozen=True)
class ResultRow:
    index: int
    """For Session.show_fan."""
    verdict: Literal["hums", "pulses", "fine", "unknown", "unfinished", "not-tested"]
    title: str
    text: str
    link: str
    strip: Strip
    loudness: str = ""
    """How loud the fan is. Empty for one without all speeds."""


@dataclass(frozen=True, eq=False)
class Curve:
    """The points of a line, as parts of its chart's width and height."""

    across: Floats
    down: Floats

    @override
    def __eq__(self, other: object) -> bool:
        if self is other:
            return True
        return (
            isinstance(other, Curve)
            and np.array_equal(self.across, other.across)
            and np.array_equal(self.down, other.down)
        )

    @override
    def __hash__(self) -> int:
        return hash((len(self.across), len(self.down)))


NO_CURVE = Curve(np.zeros(0), np.zeros(0))


@dataclass(frozen=True)
class ToneMark:
    """Where the peak of a tone is in the chart, and its name."""

    across: float
    down: float
    text: str


@dataclass(frozen=True)
class SoundCurves:
    """By pitch, the ticked fans at full speed and the room with them off. The fields
    are those of LivePage, for the same chart."""

    now: Curve
    """At full speed."""
    peaks: Curve
    """The room."""
    tones: tuple[ToneMark, ...]
    text: str
    """Both levels, and what the test needs."""


@dataclass(frozen=True)
class ResultsPage:
    title: str
    text: str
    messages: tuple[Message, ...]
    rows: tuple[ResultRow, ...]
    measured: str
    """Such as "Measured today with HD Webcam"."""
    can_save: bool
    saved: str
    saved_file: str | None
    next: Next | None = None
    """What to do after a test that did not finish, such as "Test the 2 remaining
    fans"; None after a whole one."""
    again: str = ""
    """A second button, which goes on with the test when `next` leads elsewhere."""
    sound: SoundCurves | None = None
    heat: tuple[HeatRow, ...] = ()
    """At the end, if that is why the test ended."""
    loudest: str = ""
    """Which fan is the loudest, where one stands out."""
    onward: str = ""
    """The main button after a whole test. It leads to the cooling test."""
    together: Next | None = None
    """Listens to pairs of fans that could pulse and were not listened to yet."""


@dataclass(frozen=True)
class Headline:
    """About one fan. The window shortens a long name, never what follows."""

    name: str
    does: str
    """Beside the name. Can be empty."""
    where: str


@dataclass(frozen=True)
class CardRow:
    name: str
    text: str
    strip: Strip


@dataclass(frozen=True)
class CardLine:
    verdict: Literal["pulses", "unknown", "fine"]
    names: str
    text: str


@dataclass(frozen=True)
class Card:
    """One of three pictures: one fan with a large strip, a row for each fan, or what
    the microphone heard."""

    title: str
    """Empty where there is a headline."""
    headline: Headline | None
    lead: str
    strip: Strip | None
    rows: tuple[CardRow, ...]
    more: str
    """The fans without a row, counted."""
    sound: SoundCurves | None
    key: str
    lines: tuple[CardLine, ...]
    note: str
    address: str
    text: str
    """To paste. It also describes the picture to a screen reader."""


@dataclass(frozen=True)
class SharePanel:
    """Lies over Results while people share one."""

    is_open: bool = False
    cards: tuple[Card, ...] = ()
    """With the names of the fans, and with "Fan 1, Fan 2" instead. Empty while there is
    nothing to share."""


@dataclass(frozen=True)
class ChartPoint:
    percent: float
    db: float
    """Above the quiet room."""
    rpm: float | None
    state: Literal["measured", "hums", "hidden"]


@dataclass(frozen=True)
class FanPage:
    title: str
    text: str
    actions: tuple[str, ...]
    """What to do, in order."""
    points: tuple[ChartPoint, ...]
    hums: tuple[tuple[float, float], ...]
    """From and to, in percent, for shading."""
    hums_label: str
    top_db: float
    notes: tuple[Message, ...]
    header: tuple[str, ...]
    table: tuple[tuple[str, ...], ...]
    loudness: str = ""
    """At full speed, and what slowing down saves."""


@dataclass(frozen=True)
class LivePage:
    state: Literal["off", "busy", "on"]
    message: Message | None
    now: Curve
    peaks: Curve
    tones: tuple[ToneMark, ...]
    """Loudest first."""


@dataclass(frozen=True)
class Option:
    """One of a few choices side by side, each with the same lines."""

    key: str
    name: str
    text: str
    facts: tuple[str, ...]
    chosen: bool
    tag: str = ""
    """Such as "Recommended"."""


@dataclass(frozen=True)
class LimitRow:
    """How hot one part of the PC may get in the cooling test."""

    part: str
    """For Session.set_limit."""
    degrees: int
    lowest: int
    highest: int
    """All three in Celsius, one step apart for each press."""
    text: str
    """The limit as people read it, in their unit."""
    reading: str
    """What it shows now, and its maximum if that is known."""
    maximum_c: float | None = None
    on_board: bool = False
    """A sensor of the motherboard. Most of them have no limit: degrees is 0 then."""
    can_be_removed: bool = False
    """With Session.set_limit and 0."""
    first: int = 0
    """Where a limit begins, if it has none."""


@dataclass(frozen=True)
class MaximumQuestion:
    """How hot a CPU or GPU may get, where only people can find out."""

    part: str
    """For Session.enter_maximum."""
    message: Message
    lowest: int
    highest: int
    """In Celsius, as on the pages of all manufacturers."""
    entered_c: float | None
    maker: str
    """Whose page may have it. Empty if that is not known."""
    page: str
    """Its address."""


@dataclass(frozen=True)
class CoolingFan:
    name: str
    message: Message
    """What it does now, or what it cools."""


@dataclass(frozen=True)
class CoolingPage:
    state: Literal["before", "running", "after"]
    title: str
    text: str
    next: Next
    messages: tuple[Message, ...] = ()
    fans: tuple[CoolingFan, ...] = ()
    """What each one does, or did."""

    tests: tuple[Option, ...] = ()
    """These and the next few are for before the test."""
    levels: tuple[Option, ...] = ()
    """How warm the CPU and GPU may get."""
    maximums: tuple[MaximumQuestion, ...] = ()
    limits: tuple[LimitRow, ...] = ()
    everyday: bool = False
    """Record normal use first."""
    steps: tuple[StepOfTest, ...] = ()
    steps_title: str = "What happens"
    fans_text: str = ""
    """Which fans are in the test, and which are not."""
    same_fans: Message | None = None
    """Whether the fans are still those of the test, if only people can say so."""
    said_same: str = ""
    """That people said so earlier, where this is why they may go on."""
    question: Message | None = None
    """Whether the PC has a separate GPU, or what people answered."""
    gpu: GpuAnswer | Literal[""] = ""
    sensors: tuple[Option, ...] = ()
    """Of which people can say that one shows their separate GPU."""
    explained_in: str = ""
    """The page of docs/ that says more about the steps."""

    time_left: str = ""
    """These and the next few are for while it runs."""
    time_unit: str = ""
    parts: tuple[PartOfTest, ...] = ()
    can_skip: bool = False
    """Normal use is being recorded, and the rest of it can be left out."""
    starts_soon: bool = False
    """The PC must be left alone in a minute."""
    stopping: bool = False

    again: str = ""
    """These are for after the test. again: a second button, to begin afresh."""
    can_change_limits: bool = False
    """With another button, although the main one leads elsewhere."""
    notes: tuple[str, ...] = ()
    heat: tuple[HeatRow, ...] = ()
    heat_title: str = ""
    measured: str = ""
    """When, or where it is saved."""


type Points = tuple[tuple[float, float], ...]
"""Of a curve: degrees, in the unit that people chose, and percent."""


@dataclass(frozen=True)
class CurveChart:
    """One fan: its curve now, and the new one."""

    name: str
    text: str
    """What it follows and which speeds it skips."""
    part: str
    """Along the chart are the temperatures of this one."""
    now: Points
    """Empty where the curve of now cannot be drawn on this chart."""
    new: Points
    skips: tuple[tuple[float, float], ...]
    """From and to, in percent."""
    limit: float
    ends: tuple[float, float]
    """The lowest and the highest temperature of the chart."""
    marks: tuple[float, ...]
    """Temperatures to write below."""
    unit: str
    spoken: str


@dataclass(frozen=True)
class CurvesPage:
    state: Literal["none", "making", "ready", "saving", "saved", "switching", "in-use"]
    """none: there are no curves to show, and messages or text say why."""
    title: str
    text: str
    next: Next | None
    messages: tuple[Message, ...] = ()
    fans: tuple[CurveChart, ...] = ()
    heat: tuple[HeatRow, ...] = ()
    """What to expect under load of every part with a limit, or that it is not known."""
    loudness: str = ""
    """Of all fans together under that load."""
    notes: tuple[str, ...] = ()
    can_change_limits: bool = False
    same_fans: Message | None = None
    """Whether the fans are still those of the test, if only people can say so."""
    said_same: str = ""
    """That people said so earlier, where this is why they may go on."""


@dataclass(frozen=True)
class RecordingPage:
    """The sensors that are recorded while the app is open."""

    on: bool
    message: Message | None
    """Whether it works, or why not."""
    kept: str
    """How much there is, and since when."""
    has_data: bool
    period: Period
    """What to export."""
    can_change: bool
    """Whether the recording can be exported or deleted now."""
    waits: str = ""
    """Why not, if there is something."""
    exporting: bool = False
    asks_delete: bool = False
    """People have to say it again."""
    news: Message | None = None
    """What came of the last export, or of deleting."""
    file: str = ""
    """The CSV file, once it is there."""
    file_name: str = ""
    """Suggested for the next one."""
    numbers: str = ""
    """How this PC writes numbers. Empty if that is with a point and commas."""
    point: bool = False
    """People want a point and commas all the same."""


@dataclass(frozen=True)
class SavedRow:
    """One test, or one config with new curves."""

    key: str
    title: str
    """What people called it, or what it is."""
    name: str
    """Empty if people gave none."""
    kind: str
    made: str
    marks: tuple[str, ...]
    """Such as "Open now" and "In use"."""
    config: str
    fans: str
    limits: str
    """Empty also while nobody knows yet whose they are."""
    state: Message
    spoken: str
    """All of it, for screen readers."""


@dataclass(frozen=True)
class SavedChoice:
    """What people can do with the row that they selected."""

    key: str
    name: str
    open: Next
    use: Next
    """Without a label for what has no curves, or whose curves are in use."""
    asks: bool
    """People have to say again that FanControl is to switch."""
    messages: tuple[Message, ...]
    same_fans: Message | None = None
    """Whether the fans are still those of the test, if only people can say so."""
    said_same: str = ""
    """That people said so earlier, where this is why they may go on."""


@dataclass(frozen=True)
class SavedPage:
    """Everything that is saved, the newest first."""

    text: str
    looking: bool
    """Nobody knows yet what there is."""
    rows: tuple[SavedRow, ...]
    chosen: str
    """The key of the selected row. Empty if there is none."""
    choice: SavedChoice | None
    news: Message | None
    """What came of the last thing that people did here."""
    config: str
    """Which one FanControl uses. Empty while that is not known."""
    go_back: Next
    """To the user's own config. Without a label if that is in use."""
    asks_to_go_back: bool


@dataclass(frozen=True)
class OpenedLine:
    """Above a page whose result is not the newest one."""

    text: str
    button: Next


@dataclass(frozen=True)
class ReportPanel:
    """Lies over the page while people save a report."""

    state: Literal["closed", "open", "saving", "saved", "failed"]
    title: str = ""
    text: str = ""
    parts: tuple[str, ...] = ()
    """What is in it."""
    note: str = ""
    name: str = ""
    """Suggested for the file."""
    file: str = ""
    """Where it is, once it is saved."""


@dataclass(frozen=True)
class Fact:
    name: str
    text: str


@dataclass(frozen=True)
class AssistantRequest:
    """What an AI assistant asks for, with everything that would happen."""

    number: int
    """For Desk.accept."""
    title: str
    text: str
    accept: Next
    messages: tuple[Message, ...] = ()
    facts: tuple[Fact, ...] = ()
    steps: tuple[StepOfTest, ...] = ()


@dataclass(frozen=True)
class Assistants:
    connected: str = ""
    """Who is, for the rail. Empty if nobody is."""
    line: str = ""
    """Above every page while a request is open. Nothing in it is by the assistant but
    its name."""
    request: AssistantRequest | None = None
    is_open: bool = False
    """People look at the request."""
    news: Message | None = None
    """What an assistant did, or what became of a request, until people close it."""


type Colours = Literal["windows", "light", "dark"]
type Level = Literal["low", "medium", "high"]
"""How warm the CPU and GPU may get."""


@runtime_checkable
class Pages(Protocol):
    """What the window asks of Session, all of it from the window's own thread."""

    @property
    def page(self) -> Page: ...
    @property
    def problem(self) -> str | None:
        """For a line above the page, such as settings that could not be saved."""
        ...

    @property
    def closing(self) -> bool: ...
    @property
    def can_close(self) -> bool: ...
    @property
    def fans_left(self) -> Message | None:
        """Set while the fans did not come back after a test."""
        ...

    @property
    def testing(self) -> bool: ...
    @property
    def temperature_unit(self) -> TemperatureUnit: ...
    @property
    def colours(self) -> Colours: ...
    @property
    def assistants(self) -> bool:
        """AI assistants may connect."""
        ...

    @property
    def desk(self) -> Desk:
        """Where assistants ask, and where people accept or decline."""
        ...

    def rail(self) -> tuple[RailStep, ...]:
        """The steps of the path. What is below them, such as Settings, is not in it."""
        ...

    def status(self) -> FansStatus: ...
    def start_page(self) -> StartPage: ...
    def microphone_page(self) -> MicrophonePage: ...
    def fans_page(self) -> FansPage: ...
    def test_page(self) -> SoundTestPage: ...
    def results_page(self) -> ResultsPage: ...
    def check_now(self) -> CheckNow | None:
        """None while no check of the position runs that the open page shows."""
        ...

    def check_chart(self) -> CheckChart | None: ...
    def temperatures(self) -> HeatChart | None:
        """Of the test that runs, else of the result. Apart from their pages, as it
        changes each second."""
        ...

    def fan_page(self) -> FanPage: ...
    def live_page(self) -> LivePage: ...
    def cooling_page(self) -> CoolingPage: ...
    def curves_page(self) -> CurvesPage: ...
    def recording_page(self) -> RecordingPage: ...
    def saved_page(self) -> SavedPage: ...
    def opened_line(self) -> OpenedLine | None:
        """Above the open page, if it shows an earlier result."""
        ...

    def update_panel(self) -> UpdatePanel: ...
    def share_panel(self) -> SharePanel: ...
    def report_panel(self) -> ReportPanel: ...

    def start(self) -> None: ...
    def pump(self) -> None:
        """Take in what the workers finished. Call it about 30 times a second."""
        ...

    def show(self, page: Page) -> None: ...
    def show_next(self) -> None:
        """The main button of the page."""
        ...

    def show_fan(self, index: int) -> None: ...
    def back(self) -> None: ...
    def connect(self) -> None: ...
    def choose_device(self, index: int) -> None: ...
    def choose_kind(self, kind: MicrophoneKind) -> None: ...
    def refresh_microphones(self) -> None: ...
    def start_microphone(self) -> None: ...
    def stop_microphone(self) -> None: ...
    def load_calibration(self, path: Path) -> None: ...
    def confirm_volume(self, confirmed: bool) -> None: ...
    def tick(self, identifier: str, ticked: bool) -> None: ...
    def answer_water(self, water: Water) -> None:
        """ "yes" or "no" to whether there is water cooling in the PC, "ask" to be asked
        again."""
        ...

    def start_test(self) -> None: ...
    def answer_same_place(self, same: bool) -> None:
        """Whether the microphone is still where it was when its position was checked.
        Starts the test, which checks it again after a no."""
        ...

    def stop_test(self) -> None: ...
    def check_position(self) -> None:
        """Run only the first part of the sound test, on the Microphone page."""
        ...

    def check_place(self) -> None: ...
    def go_on_anyway(self) -> None:
        """Test although the microphone hears the fans only a little."""
        ...

    def check_together(self) -> None:
        """Listen to the pairs that are left, without testing a fan again."""
        ...

    def skip_pairs(self) -> None:
        """Do not listen to any more fans that run together."""
        ...

    def resume_test(self) -> None:
        """Test the remaining fans, or all again if none is finished; or show the page
        with what has to be done first."""
        ...

    def save_result(self) -> None: ...
    def open_share(self) -> None: ...
    def close_share(self) -> None: ...
    def open_report(self) -> None: ...
    def close_report(self) -> None: ...
    def save_report(self, place: Path) -> None: ...
    def choose_cooling_test(self, key: str) -> None:
        """The key of one of the page's options."""
        ...

    def set_limit(self, part: str, degrees: int) -> None:
        """In Celsius."""
        ...

    def choose_level(self, key: str) -> None:
        """How warm the CPU and GPU may get: the key of one of the page's options."""
        ...

    def enter_maximum(self, part: str, degrees: int) -> None:
        """In Celsius. 0 to be asked again."""
        ...

    def change_cooling_limits(self) -> None:
        """After a test, also from the page of the curves: show the limits, to go on
        with what it measured."""
        ...

    def record_everyday(self, wanted: bool) -> None: ...
    def skip_everyday(self) -> None:
        """Go on with the test, with what was recorded of normal use so far."""
        ...

    def answer_gpu(self, answer: GpuAnswer) -> None: ...
    def choose_gpu_sensor(self, key: str) -> None:
        """The key of one of the page's options."""
        ...

    def begin_cooling_afresh(self) -> None:
        """Show what can be chosen before a cooling test again."""
        ...

    def reset_peaks(self) -> None: ...
    def record_sensors(self, on: bool) -> None: ...
    def choose_period(self, period: Period) -> None: ...
    def choose_point(self, point: bool) -> None: ...

    @property
    def recording_alert(self) -> str:
        """For every page, if it should record but cannot."""
        ...

    def export_sensors(self, place: Path) -> None: ...
    def stop_export(self) -> None: ...
    def ask_to_delete(self, asks: bool) -> None:
        """Show the question first, or take it back."""
        ...

    def delete_sensors(self) -> None: ...
    def choose_entry(self, key: str) -> None:
        """Select a row of the saved results. Empty for none."""
        ...

    def open_entry(self, key: str) -> None: ...
    def open_newest(self) -> None: ...
    def rename_entry(self, key: str, name: str) -> None: ...
    def ask_to_use(self, asks: bool) -> None:
        """Show the question first, or take it back."""
        ...

    def use_entry(self, key: str) -> None: ...
    def answer_same_fans(self, same: bool) -> None:
        """To the question of the page that is open. False also takes back what people
        said earlier."""
        ...

    def ask_to_go_back(self, asks: bool) -> None: ...
    def go_back_to_own(self) -> None: ...
    def choose_unit(self, unit: TemperatureUnit) -> None: ...
    def choose_colours(self, colours: Colours) -> None: ...
    def choose_assistants(self, allowed: bool) -> None: ...
    def allow_updates(self, allowed: bool) -> None:
        """Look for a newer version once a day, or never."""
        ...

    def check_for_update(self) -> None:
        """Now, because people ask for it."""
        ...

    def give_back(self) -> None: ...
    def ask_to_close(self) -> None: ...
    def close(self) -> None: ...
