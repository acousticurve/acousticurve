"""The page about the recorded sensors."""

import logging
import threading
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from queue import SimpleQueue

from ..sensors.export import Period, StoppedError, export_csv
from ..sensors.recorder import Recorder, Status
from ..sensors.style import Style
from .pages import Message, RecordingPage
from .state import day_name, day_text
from .worker import Action, Worker

_logger = logging.getLogger(__name__)
_CALLED = {";": "a semicolon", ",": "a comma", "\t": "a tab"}


class Recording:
    """Belongs to the window's thread, like the session."""

    def __init__(
        self,
        recorder: Recorder,
        inbox: SimpleQueue[Action],
        today: Callable[[], date],
        style_of_this_pc: Callable[[], Style],
    ) -> None:
        self.recorder = recorder
        self._style_of_this_pc = style_of_this_pc
        self._style = Style()
        self._point = False
        self._worker = Worker("sensor export", inbox)
        self._today = today
        self._period: Period = "day"
        self._stopped = threading.Event()
        self._busy = False
        self._exporting = False
        self._asks = False
        self._news: Message | None = None
        self._file = ""

    def opened(self) -> None:
        self._asks = False
        if not self._busy:
            self._news, self._file = None, ""
        self._style = self._style_of_this_pc()
        self.recorder.look()

    @property
    def alert(self) -> str:
        status = self.recorder.status
        return "Recording stopped" if status.on and status.trouble else ""

    def page(self, *, testing: bool) -> RecordingPage:
        status = self.recorder.status
        has_data = status.first_s is not None
        waits = ""
        if testing and has_data:
            waits = "Export and Delete are available again after the test."
        return RecordingPage(
            status.on,
            _message(status),
            self._kept(status),
            has_data,
            self._period,
            has_data and not testing and not self._busy,
            waits,
            self._exporting,
            self._asks and not testing,
            self._news,
            self._file,
            f"Sensors {day_name(self._today())}.csv",
            _numbers(self._style),
            self._point,
        )

    def _kept(self, status: Status) -> str:
        if status.first_s is None:
            return "Nothing recorded yet."
        megabytes = max(status.size_bytes / 1e6, 0.1)
        size = f"{megabytes:.1f}" if megabytes < 10 else f"{megabytes:,.0f}"
        day = datetime.fromtimestamp(status.first_s).date()
        since = "today" if day == self._today() else day_text(day, self._today())[3:]
        return f"{size} MB, since {since}."

    def switch(self, on: bool) -> None:
        self.recorder.switch(on)
        _logger.info("Recording all sensors: %s", on)

    def choose_period(self, period: Period) -> None:
        self._period = period

    def choose_point(self, point: bool) -> None:
        self._point = point

    def export(self, place: Path) -> None:
        if self._busy:
            return
        recorder, period, stopped = self.recorder, self._period, threading.Event()
        style = Style() if self._point else self._style
        self._stopped = stopped
        self._busy = self._exporting = True
        self._news, self._file = None, ""
        was_stopped = False

        def work() -> int:
            nonlocal was_stopped
            recorder.save()
            try:
                return export_csv(recorder.path, place, period, stopped, style=style)
            except StoppedError:
                was_stopped = True
                raise

        def done(rows: int) -> None:
            self._end(Message("good", "Exported.", f"{place.name} has {rows:,} rows."))
            self._file = str(place)

        def failed(why: str) -> None:
            mark, fact = (
                ("unknown", "") if was_stopped else ("problem", "Not exported.")
            )
            self._end(Message(mark, fact, why))

        self._worker.submit(work, done, failed)

    def stop_export(self) -> None:
        self._stopped.set()

    def ask_to_delete(self, asks: bool) -> None:
        self._asks = asks and not self._busy

    def delete(self) -> None:
        """Only after ask_to_delete."""
        if not self._asks or self._busy:
            return
        self._asks, self._busy = False, True
        self._news, self._file = None, ""

        def done(_: None) -> None:
            self._end(Message("good", "Deleted.", "All recorded sensors are gone."))

        def failed(why: str) -> None:
            self._end(Message("problem", "Not deleted.", why))

        self._worker.submit(self.recorder.delete, done, failed)

    def _end(self, news: Message) -> None:
        self._busy = self._exporting = False
        self._news = news

    def close(self, patience_s: float) -> None:
        self._stopped.set()
        self._worker.finish(patience_s)
        self.recorder.close(patience_s)


def _numbers(style: Style) -> str:
    if style == Style():
        return ""
    between = _CALLED.get(style.separator, style.separator)
    return (
        f"As Windows is set on this PC: numbers like 45{style.decimal}3, with "
        f"{between} between the columns. Excel opens that correctly with a double "
        "click."
    )


def _message(status: Status) -> Message | None:
    if status.trouble:
        if not status.on:
            return Message("problem", "", status.trouble)
        text = f"{status.trouble} AcoustiCurve tries again every minute."
        return Message("problem", "Recording has stopped.", text)
    if not status.on:
        return None
    if status.waits:
        text = "Recording continues as soon as FanControl responds."
        return Message("unknown", "Waiting for FanControl.", text)
    if not status.sensors:
        return Message("unknown", "", "Recording is starting.")
    return Message("good", "Recording.", f"{status.sensors} sensors, once a second.")
