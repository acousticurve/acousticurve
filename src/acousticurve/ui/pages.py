"""What each page of the window shows: words and numbers that are ready to draw.

Session makes these; the window draws them and decides nothing. The words and the rules
are in docs/superpowers/specs/2026-12-28-ui-design.md.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from ..measure.model import MicrophoneKind
from ..units import TemperatureUnit

type Page = Literal[
    "start", "microphone", "fans", "test", "results", "fan", "live", "settings"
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
"""Whether water cools the CPU. Empty where no fan's name makes that matter."""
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
class MicrophoneRow:
    index: int
    """For Session.choose_device."""
    label: str
    kind: MicrophoneKind | None
    chosen: bool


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
    """Both from 0 to 1 along the bar."""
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
    """Where the guard on the CPU starts."""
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


@dataclass(frozen=True)
class FansPage:
    fans: tuple[FanRow, ...]
    maybe_pumps: tuple[FanRow, ...]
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
    """How long the fans run like this until the test ends by itself."""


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


@dataclass(frozen=True)
class SoundCurves:
    """By pitch, the ticked fans at full speed and the room with them off. The fields
    are those of LivePage, for the same chart."""

    freqs: tuple[float, ...]
    now_db: tuple[float, ...]
    """At full speed."""
    peak_freqs: tuple[float, ...]
    peak_db: tuple[float, ...]
    """The room."""
    limits: tuple[float, float]
    tones: tuple[tuple[float, str], ...]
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
    freqs: tuple[float, ...]
    now_db: tuple[float, ...]
    peak_freqs: tuple[float, ...]
    peak_db: tuple[float, ...]
    limits: tuple[float, float]
    tones: tuple[tuple[float, str], ...]
    """Hz and label, loudest first."""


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


type Colours = Literal["windows", "light", "dark"]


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

    def rail(self) -> tuple[RailStep, ...]:
        """The steps of the path that are built; Live spectrum and Settings are not."""
        ...

    def status(self) -> FansStatus: ...
    def start_page(self) -> StartPage: ...
    def microphone_page(self) -> MicrophonePage: ...
    def fans_page(self) -> FansPage: ...
    def test_page(self) -> SoundTestPage: ...
    def results_page(self) -> ResultsPage: ...
    def temperatures(self) -> HeatChart | None:
        """Of the test that runs, else of the result. Apart from their pages, as it
        changes each second."""
        ...

    def fan_page(self) -> FanPage: ...
    def live_page(self) -> LivePage: ...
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
        """ "yes" or "no" to whether water cools the CPU, "ask" to be asked again."""
        ...

    def start_test(self) -> None: ...
    def stop_test(self) -> None: ...
    def check_place(self) -> None: ...
    def go_on_anyway(self) -> None:
        """Test although the microphone hears the fans only a little."""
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
    def reset_peaks(self) -> None: ...
    def choose_unit(self, unit: TemperatureUnit) -> None: ...
    def choose_colours(self, colours: Colours) -> None: ...
    def give_back(self) -> None: ...
    def ask_to_close(self) -> None: ...
    def close(self) -> None: ...
