"""Hands the pages to QML, and what people press back to the session."""

import logging
import re
import time
from collections.abc import Buffer, Callable, Iterator
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import cast

import numpy as np
import shiboken6
from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QPolygonF
from PySide6.QtQml import QQmlPropertyMap

from ..measure.model import MicrophoneKind
from ..sensors.export import Period
from ..units import TemperatureUnit
from .pages import Colours, Curve, GpuAnswer, Message, Page, Pages, Water
from .state import KINDS

_EVERY_MS = 33
_TELL_EVERY_S = 60.0
"""At most this often, Windows shows a notification about requests of assistants."""
_PAGES: tuple[Page, ...] = (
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
)
_KINDS: tuple[MicrophoneKind, ...] = tuple(k.kind for k in KINDS)
_UNITS: tuple[TemperatureUnit, ...] = ("same", "celsius", "fahrenheit")
_COLOURS: tuple[Colours, ...] = ("windows", "light", "dark")
_WATER: tuple[Water, ...] = ("ask", "yes", "no")
_GPU: tuple[GpuAnswer, ...] = ("ask", "yes", "no")
_PERIODS: tuple[Period, ...] = ("hour", "day", "readings", "averages")

# Its type hints know only one of its arguments.
_MEMORY = cast("Callable[[object, int, bool], Buffer]", shiboken6.VoidPtr)
"""Of where, how many bytes, and whether to write there."""

_logger = logging.getLogger(__name__)


class Bridge(QObject):
    """QML reads `shown`, whose values are named like the pages, and calls the slots."""

    changed = Signal(str)
    """The name of a value in `shown` that is new."""
    test_ended = Signal(str, str)
    """What came of it, as a title and a sentence."""
    needs_people = Signal(str, str)
    """Something waits for them or concerns them now, as a title and a sentence."""
    ended = Signal()
    """Close the window: people asked for it, or `error` says what went wrong."""

    def __init__(
        self, pages: Pages, clock: Callable[[], float] = time.monotonic
    ) -> None:
        super().__init__()
        self.shown = QQmlPropertyMap.create(self)
        self.error: Exception | None = None
        self.test_share: float | None = None
        """How much of a running test is done, from 0 to 1."""
        self._pages = pages
        self._read: dict[str, Callable[[], object]] = {
            "start": pages.start_page,
            "microphone": pages.microphone_page,
            "fans": pages.fans_page,
            "test": pages.test_page,
            "results": pages.results_page,
            "fan": pages.fan_page,
            "cooling": pages.cooling_page,
            "curves": pages.curves_page,
            "live": pages.live_page,
            "recording": pages.recording_page,
            "saved": pages.saved_page,
        }
        self._known: dict[str, object] = {}
        self._logged: set[str] = set()
        """Faults that were shown, without their numbers, which keep changing."""
        self._calls = False
        """Whether people were called by needs_people already."""
        self._clock = clock
        self._request = ""
        """The line about the open request of an assistant."""
        self._told_at: float | None = None
        self._ended = False
        self._timer = QTimer(self)
        # Windows' usual timers are 16 ms off at times, and moving curves show that.
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(_EVERY_MS)
        self._timer.timeout.connect(self.tick)
        kinds = [{"value": k.kind, "label": k.label} for k in KINDS]
        self.shown.insert("kinds", kinds)
        self._refresh()

    def run(self) -> None:
        self._timer.start()
        self._do(self._pages.start)

    def tick(self) -> None:
        self._do(self._pages.pump)

    @Slot(str)
    def show(self, page: str) -> None:
        self._do(lambda: self._pages.show(_one_of(_PAGES, page)))

    @Slot()
    def show_next(self) -> None:
        self._do(self._pages.show_next)

    @Slot(int)
    def show_fan(self, index: int) -> None:
        self._do(lambda: self._pages.show_fan(index))

    @Slot()
    def back(self) -> None:
        self._do(self._pages.back)

    @Slot()
    def connect_fancontrol(self) -> None:
        self._do(self._pages.connect)

    @Slot(int)
    def choose_device(self, index: int) -> None:
        self._do(lambda: self._pages.choose_device(index))

    @Slot(str)
    def choose_kind(self, kind: str) -> None:
        self._do(lambda: self._pages.choose_kind(_one_of(_KINDS, kind)))

    @Slot()
    def refresh_microphones(self) -> None:
        self._do(self._pages.refresh_microphones)

    @Slot()
    def start_microphone(self) -> None:
        self._do(self._pages.start_microphone)

    @Slot()
    def stop_microphone(self) -> None:
        self._do(self._pages.stop_microphone)

    @Slot(QUrl)
    def load_calibration(self, file: QUrl) -> None:
        self._do(lambda: self._pages.load_calibration(Path(file.toLocalFile())))

    @Slot(bool)
    def confirm_volume(self, confirmed: bool) -> None:
        self._do(lambda: self._pages.confirm_volume(confirmed))

    @Slot(str, bool)
    def tick_fan(self, identifier: str, ticked: bool) -> None:
        self._do(lambda: self._pages.tick(identifier, ticked))

    @Slot(str)
    def answer_water(self, water: str) -> None:
        self._do(lambda: self._pages.answer_water(_one_of(_WATER, water)))

    @Slot(str)
    def answer_gpu(self, answer: str) -> None:
        self._do(lambda: self._pages.answer_gpu(_one_of(_GPU, answer)))

    @Slot(str)
    def choose_gpu_sensor(self, key: str) -> None:
        self._do(lambda: self._pages.choose_gpu_sensor(key))

    @Slot()
    def start_test(self) -> None:
        self._do(self._pages.start_test)

    @Slot()
    def stop_test(self) -> None:
        self._do(self._pages.stop_test)

    @Slot(bool)
    def answer_same_place(self, same: bool) -> None:
        self._do(lambda: self._pages.answer_same_place(same))

    @Slot()
    def check_position(self) -> None:
        self._do(self._pages.check_position)

    @Slot()
    def check_place(self) -> None:
        self._do(self._pages.check_place)

    @Slot()
    def go_on_anyway(self) -> None:
        self._do(self._pages.go_on_anyway)

    @Slot()
    def check_together(self) -> None:
        self._do(self._pages.check_together)

    @Slot()
    def skip_pairs(self) -> None:
        self._do(self._pages.skip_pairs)

    @Slot()
    def resume_test(self) -> None:
        self._do(self._pages.resume_test)

    @Slot(str)
    def choose_cooling_test(self, key: str) -> None:
        self._do(lambda: self._pages.choose_cooling_test(key))

    @Slot(str, int)
    def set_limit(self, part: str, degrees: int) -> None:
        self._do(lambda: self._pages.set_limit(part, degrees))

    @Slot(str)
    def choose_level(self, key: str) -> None:
        self._do(lambda: self._pages.choose_level(key))

    @Slot(str, int)
    def enter_maximum(self, part: str, degrees: int) -> None:
        self._do(lambda: self._pages.enter_maximum(part, degrees))

    @Slot()
    def change_cooling_limits(self) -> None:
        self._do(self._pages.change_cooling_limits)

    @Slot(bool)
    def record_everyday(self, wanted: bool) -> None:
        self._do(lambda: self._pages.record_everyday(wanted))

    @Slot()
    def skip_everyday(self) -> None:
        self._do(self._pages.skip_everyday)

    @Slot()
    def begin_cooling_afresh(self) -> None:
        self._do(self._pages.begin_cooling_afresh)

    @Slot()
    def save_result(self) -> None:
        self._do(self._pages.save_result)

    @Slot()
    def open_share(self) -> None:
        self._do(self._pages.open_share)

    @Slot()
    def close_share(self) -> None:
        self._do(self._pages.close_share)

    @Slot()
    def open_report(self) -> None:
        self._do(self._pages.open_report)

    @Slot()
    def close_report(self) -> None:
        self._do(self._pages.close_report)

    @Slot(QUrl)
    def save_report(self, place: QUrl) -> None:
        self._do(lambda: self._pages.save_report(Path(place.toLocalFile())))

    @Slot()
    def reset_peaks(self) -> None:
        self._do(self._pages.reset_peaks)

    @Slot(bool)
    def record_sensors(self, on: bool) -> None:
        self._do(lambda: self._pages.record_sensors(on))

    @Slot(str)
    def choose_period(self, period: str) -> None:
        self._do(lambda: self._pages.choose_period(_one_of(_PERIODS, period)))

    @Slot(bool)
    def choose_point(self, point: bool) -> None:
        self._do(lambda: self._pages.choose_point(point))

    @Slot(QUrl)
    def export_sensors(self, place: QUrl) -> None:
        self._do(lambda: self._pages.export_sensors(Path(place.toLocalFile())))

    @Slot()
    def stop_export(self) -> None:
        self._do(self._pages.stop_export)

    @Slot(bool)
    def ask_to_delete(self, asks: bool) -> None:
        self._do(lambda: self._pages.ask_to_delete(asks))

    @Slot()
    def delete_sensors(self) -> None:
        self._do(self._pages.delete_sensors)

    @Slot(str)
    def choose_entry(self, key: str) -> None:
        self._do(lambda: self._pages.choose_entry(key))

    @Slot(str)
    def open_entry(self, key: str) -> None:
        self._do(lambda: self._pages.open_entry(key))

    @Slot()
    def open_newest(self) -> None:
        self._do(self._pages.open_newest)

    @Slot(str, str)
    def rename_entry(self, key: str, name: str) -> None:
        self._do(lambda: self._pages.rename_entry(key, name))

    @Slot(bool)
    def ask_to_use(self, asks: bool) -> None:
        self._do(lambda: self._pages.ask_to_use(asks))

    @Slot(str)
    def use_entry(self, key: str) -> None:
        self._do(lambda: self._pages.use_entry(key))

    @Slot(bool)
    def answer_same_fans(self, same: bool) -> None:
        self._do(lambda: self._pages.answer_same_fans(same))

    @Slot(bool)
    def ask_to_go_back(self, asks: bool) -> None:
        self._do(lambda: self._pages.ask_to_go_back(asks))

    @Slot()
    def go_back_to_own(self) -> None:
        self._do(self._pages.go_back_to_own)

    @Slot(str)
    def choose_unit(self, unit: str) -> None:
        self._do(lambda: self._pages.choose_unit(_one_of(_UNITS, unit)))

    @Slot(str)
    def choose_colours(self, colours: str) -> None:
        self._do(lambda: self._pages.choose_colours(_one_of(_COLOURS, colours)))

    @Slot(bool)
    def choose_assistants(self, allowed: bool) -> None:
        self._do(lambda: self._pages.choose_assistants(allowed))

    @Slot(bool)
    def allow_updates(self, allowed: bool) -> None:
        self._do(lambda: self._pages.allow_updates(allowed))

    @Slot()
    def check_for_update(self) -> None:
        self._do(self._pages.check_for_update)

    @Slot()
    def show_request(self) -> None:
        self._do(self._pages.desk.show_request)

    @Slot()
    def hide_request(self) -> None:
        self._do(self._pages.desk.hide_request)

    @Slot(int)
    def accept_request(self, number: int) -> None:
        self._do(lambda: self._pages.desk.accept(number))

    @Slot(int)
    def decline_request(self, number: int) -> None:
        self._do(lambda: self._pages.desk.decline(number))

    @Slot()
    def close_news(self) -> None:
        self._do(self._pages.desk.close_news)

    @Slot(result=bool)
    def ask_to_close(self) -> bool:
        """Whether the window can go now."""
        self._do(self._pages.ask_to_close)
        return self._ended

    def _do(self, action: Callable[[], None]) -> None:
        """Qt would only print an exception; here it closes the window, and the
        fans go back to their own settings."""
        if self._ended:
            return
        try:
            action()
            self._refresh()
        except Exception as error:
            _logger.exception("AcoustiCurve cannot continue")
            self.fail(error)
        else:
            if self._pages.can_close:
                self._end()

    def fail(self, error: Exception) -> None:
        self.error = error
        self._end()
        self._pages.give_back()

    def _end(self) -> None:
        self._ended = True
        self._timer.stop()
        self.ended.emit()

    def _refresh(self) -> None:
        pages = self._pages
        tested = self.test_share is not None
        self.test_share = _share(pages) if pages.testing else None
        if tested != pages.testing:
            self._logged.clear()
        self._show("share", self.test_share)
        problem = pages.problem or ""
        if problem and problem != self._known.get("problem"):
            _logger.warning("Shown: %s", problem)
        self._show("problem", problem)
        self._show("fans_left", pages.fans_left)
        self._show("closing", pages.closing)
        self._show("testing", pages.testing)
        self._show("colours", pages.colours)
        self._show("unit", pages.temperature_unit)
        self._show("status", pages.status())
        self._show("rail", pages.rail())
        self._show("recording_alert", pages.recording_alert)
        self._show("opened", pages.opened_line())
        self._show("sharing", pages.share_panel())
        self._show("report", pages.report_panel())
        self._show("assistants_allowed", pages.assistants)
        self._show("updates", pages.update_panel())
        self._show("assistants", pages.desk.shown())
        # Apart from the page, which would be drawn anew with it each second.
        self._show("temperatures", pages.temperatures())
        self._show("check", pages.check_now())
        self._show("heard", pages.check_chart())
        name = "microphone" if pages.page == "settings" else pages.page
        self._show(name, self._read[name]())
        self._show("page", pages.page)  # last, so that a new page has all it draws
        if tested and self.test_share is None:
            self.test_ended.emit(*_outcome(pages))
        call = _call(pages)
        if call is not None and not self._calls:
            self.needs_people.emit(*call)
        self._calls = call is not None
        self._tell_of_request(pages.desk.shown().line)

    def _tell_of_request(self, line: str) -> None:
        """Rarely, whatever an assistant does. The line itself is on every page."""
        if line and not self._request:
            now = self._clock()
            if self._told_at is None or now - self._told_at >= _TELL_EVERY_S:
                self._told_at = now
                self.needs_people.emit("An AI assistant asks for something", line)
        self._request = line

    def _show(self, name: str, value: object) -> None:
        if name in self._known and self._known[name] == value:
            return
        self._known[name] = value
        for fault in _faults(value):
            kind = re.sub(r"\d+", "", fault)
            if kind not in self._logged:
                self._logged.add(kind)
                _logger.warning("Shown: %s", fault)
        self.shown.insert(name, plain_value(value))
        self.changed.emit(name)


def _share(pages: Pages) -> float:
    cooling = pages.cooling_page()
    parts = pages.test_page().parts if cooling.state != "running" else cooling.parts
    return sum(part.share * part.done for part in parts)


def _call(pages: Pages) -> tuple[str, str] | None:
    """What people have to know although they may be at another program."""
    if not pages.testing:
        return None
    test, cooling = pages.test_page(), pages.cooling_page()
    if test.place is not None:
        return test.title, f"{test.text} {test.place.waits}"
    check = pages.microphone_page().check
    if check is not None and check.place is not None:
        return check.title, f"{check.text} {check.place.waits}"
    if cooling.starts_soon:
        message = cooling.messages[-1]
        return message.fact.rstrip("."), message.text
    return None


def _outcome(pages: Pages) -> tuple[str, str]:
    """Of the test that has just ended, whose page is open."""
    message = pages.fans_left
    check = pages.microphone_page().check
    if pages.page == "microphone" and check is not None:
        found = message or next(iter(check.messages), None)
        text = "" if found is None else f"{found.fact} {found.text}".strip()
        return "The position check has ended", text
    if pages.page == "cooling":
        page = pages.cooling_page()
        if message is None and page.messages and page.messages[0].mark == "problem":
            message = page.messages[0]
    else:
        page = pages.results_page()
        if message is None and page.next is not None and page.messages:
            message = page.messages[0]
    if message is None:
        return page.title, page.text
    return page.title, f"{message.fact} {message.text}".strip()


def _one_of[T: str](choices: tuple[T, ...], answer: str) -> T:
    """QML has only strings."""
    return next(choice for choice in choices if choice == answer)


def _faults(value: object) -> Iterator[str]:
    """What a page shows with the sign of a warning."""
    if isinstance(value, Message):
        if value.mark == "problem":
            yield f"{value.fact} {value.text}".strip()
    elif is_dataclass(value):
        for field in fields(value):
            yield from _faults(getattr(value, field.name))
    elif isinstance(value, tuple):
        for item in value:
            yield from _faults(item)


def plain_value(value: object) -> object:
    """Dataclasses as the maps and lists that QML knows."""
    if isinstance(value, Curve):
        return {"line": _polygon(value), "area": _polygon(_closed(value))}
    if is_dataclass(value):
        return {f.name: plain_value(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, tuple):
        return [plain_value(item) for item in value]
    return value


def _closed(curve: Curve) -> Curve:
    """Down to the bottom at both ends, to fill what is below it."""
    if not len(curve.across):
        return curve
    return Curve(
        np.concatenate(([0.0], curve.across, [1.0])),
        np.concatenate(([1.0], curve.down, [1.0])),
    )


def _polygon(curve: Curve) -> QPolygonF:
    """Written in one piece: one QPointF at a time takes 50 times as long."""
    count = len(curve.across)
    polygon = QPolygonF()
    if count:
        polygon.resize(count)
        bytes_long = count * 2 * np.dtype(np.float64).itemsize
        memory = _MEMORY(polygon.data(), bytes_long, True)
        points = np.frombuffer(memory, np.float64).reshape(count, 2)
        points[:, 0], points[:, 1] = curve.across, curve.down
    return polygon
