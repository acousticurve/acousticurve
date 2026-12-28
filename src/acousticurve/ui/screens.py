"""The four screens. They draw what the session says and hand it what people do."""

from collections.abc import Callable, Sequence
from pathlib import Path

from ..units import TemperatureUnit
from .live import HIGHEST_HZ, LOWEST_HZ, label_rows, level_fraction
from .results import FanView, loudness_label
from .session import Session
from .state import (
    KINDS,
    MAY_TAKE_MICROPHONE,
    QUESTION,
    SAVE_FIRST,
    STAY_QUIET,
    WHAT_WILL_HAPPEN,
    FanChoice,
    advice,
    chosen_file,
    device_labels,
    duration_text,
    estimate_seconds,
    fan_text,
    level_text,
    tone_label,
    unused_text,
)
from .theme import BLUE, INK, QUIET_INK, WARNING, Theme

type Item = int | str
type Callback = Callable[[Item, object], None]
type Forward = Callable[[Callable[[object], None]], Callback]
"""Turns what is to happen into a callback that has it happen on the window's thread."""

_UNITS: dict[str, TemperatureUnit] = {
    "Same as FanControl": "same",
    "Celsius": "celsius",
    "Fahrenheit": "fahrenheit",
}
_LEFT_WIDTH = 540
_MARKERS = 5
_LABEL_HEIGHT = 24
_TICKS_HZ = (20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000)


class SetupScreen:
    def __init__(self, session: Session, theme: Theme, forward: Forward) -> None:
        self._session = session
        self._theme = theme
        self._forward = forward
        self._drawn_fans: list[FanChoice] | None = None
        self._fan_texts: dict[str, Item] = {}
        self._temperature_texts: list[Item] = []

    def build(self) -> None:
        import dearpygui.dearpygui as dpg

        with dpg.group(horizontal=True):
            with dpg.child_window(width=_LEFT_WIDTH, always_use_window_padding=True):
                self._build_microphone()
            with dpg.child_window(always_use_window_padding=True):
                self._build_fans()

    def _build_microphone(self) -> None:
        import dearpygui.dearpygui as dpg

        session, forward = self._session, self._forward
        labels = [k.label for k in KINDS]
        heading("Your microphone", self._theme)
        dpg.add_text(QUESTION)
        self._kind = dpg.add_radio_button(
            labels,
            callback=forward(
                lambda v: session.choose_kind(KINDS[labels.index(str(v))].kind)
            ),
        )
        self._advice = dpg.add_text(wrap=0, color=QUIET_INK)
        dpg.add_spacer(height=6)
        with dpg.group(horizontal=True):
            self._devices = dpg.add_combo(callback=forward(self._pick), width=390)
            self._refresh = dpg.add_button(
                label="Refresh",
                callback=forward(lambda _: session.refresh_microphones()),
            )
        with dpg.group(horizontal=True):
            self._start = dpg.add_button(
                label="Start microphone",
                callback=forward(lambda _: self._start_or_stop()),
            )
            dpg.add_text(MAY_TAKE_MICROPHONE, color=QUIET_INK)
        with dpg.group(show=False) as self._level_group:
            self._level = dpg.add_progress_bar(width=-1, height=14)
            self._level_text = dpg.add_text()
        self._notices = dpg.add_text(wrap=0, color=WARNING)
        with dpg.group(show=False) as self._calibration_group:
            dpg.add_button(
                label="Choose calibration file",
                callback=forward(lambda _: dpg.configure_item(self._dialog, show=True)),
            )
            self._calibration = dpg.add_text(wrap=0, color=QUIET_INK)
            self._volume = dpg.add_checkbox(
                label="Input volume is at 100 %",
                callback=forward(lambda v: session.confirm_volume(v is True)),
            )
        with dpg.file_dialog(
            label="Choose the calibration file",
            width=700,
            height=450,
            show=False,
            modal=True,
            callback=forward(self._load_calibration),
        ) as self._dialog:
            dpg.add_file_extension(".txt")
            dpg.add_file_extension(".*")

    def _build_fans(self) -> None:
        import dearpygui.dearpygui as dpg

        session, forward = self._session, self._forward
        heading("Your fans", self._theme)
        self._fan_message = dpg.add_text(wrap=0, color=WARNING)
        self._try_again = dpg.add_button(
            label="Try again", callback=forward(lambda _: session.connect())
        )
        with dpg.group() as self._connected:
            dpg.add_text("Tick the ones to test.")
            with dpg.group() as self._fans:
                pass
            self._unused = dpg.add_text(wrap=0, color=QUIET_INK)
            dpg.add_spacer(height=8)
            heading("Temperatures", self._theme)
            with dpg.group() as self._temperatures:
                pass
            dpg.add_text("Show temperatures in")
            self._unit = dpg.add_combo(
                list(_UNITS),
                callback=forward(lambda v: session.choose_unit(_UNITS[str(v)])),
                width=220,
            )
        dpg.add_spacer(height=12)
        following = dpg.add_button(
            label="Next: listen", callback=forward(lambda _: session.show("live"))
        )
        dpg.bind_item_theme(following, self._theme.primary)

    def update(self) -> None:
        self._update_microphone()
        self._update_fans()

    def _update_microphone(self) -> None:
        import dearpygui.dearpygui as dpg

        session = self._session
        kind = next((k.label for k in KINDS if k.kind == session.kind), "")
        dpg.set_value(self._kind, kind)
        dpg.set_value(self._advice, advice(session.kind))
        labels = device_labels(session.devices)
        dpg.configure_item(self._devices, items=labels)
        chosen = "No microphone found"
        if session.device is not None:
            chosen = labels[session.devices.index(session.device)]
        dpg.set_value(self._devices, chosen)
        busy = session.microphone_state == "busy"
        dpg.configure_item(self._refresh, enabled=not busy)
        dpg.configure_item(
            self._start,
            label="Stop microphone" if session.listening else "Start microphone",
            enabled=not busy and session.device is not None,
        )
        dpg.configure_item(self._level_group, show=session.listening)
        if session.live is None:
            dpg.set_value(self._level, 0.0)
            dpg.set_value(self._level_text, "Listening...")
        else:
            level = session.live.snapshot.level_db
            dpg.set_value(self._level, level_fraction(level))
            dpg.set_value(self._level_text, level_text(level, session.dba_offset))
        show_text(self._notices, "\n".join(session.microphone_messages()))
        dpg.configure_item(self._calibration_group, show=session.kind == "measurement")
        file = session.settings.calibration_file
        known = session.calibration is not None and file is not None
        dpg.set_value(
            self._calibration,
            Path(file).name
            if known and file is not None
            else "It came with the microphone. Without it, levels are only relative.",
        )
        dpg.set_value(self._volume, session.volume_confirmed)

    def _update_fans(self) -> None:
        import dearpygui.dearpygui as dpg

        session = self._session
        connected = session.fancontrol == "connected"
        connecting = session.fancontrol == "connecting"
        message = "Looking for FanControl..." if connecting else ""
        show_text(self._fan_message, message or session.fancontrol_message)
        dpg.configure_item(self._try_again, show=session.fancontrol == "missing")
        dpg.configure_item(self._connected, show=connected)
        if not connected:
            return
        if session.fans != self._drawn_fans:
            self._draw_fans(session.fans)
        for identifier, item in self._fan_texts.items():
            dpg.set_value(item, fan_text(session.readings, identifier))
        show_text(self._unused, unused_text(session.unused))
        rows = session.temperature_rows()
        if len(rows) != len(self._temperature_texts):
            dpg.delete_item(self._temperatures, children_only=True)
            self._temperature_texts = [
                dpg.add_text(parent=self._temperatures, wrap=0) for _ in rows
            ]
        for item, (name, now, limit) in zip(self._temperature_texts, rows, strict=True):
            dpg.set_value(item, f"{name}: {now} (fans at full speed from {limit})")
        unit = session.settings.temperature_unit
        dpg.set_value(self._unit, next(k for k, v in _UNITS.items() if v == unit))

    def _draw_fans(self, fans: list[FanChoice]) -> None:
        import dearpygui.dearpygui as dpg

        self._drawn_fans = fans
        self._fan_texts = {}
        dpg.delete_item(self._fans, children_only=True)
        for choice in fans:
            identifier = choice.fan.identifier
            with dpg.group(parent=self._fans, horizontal=True, horizontal_spacing=16):
                dpg.add_checkbox(
                    label=choice.fan.name,
                    default_value=choice.ticked,
                    callback=self._forward(self._ticker(identifier)),
                )
                self._fan_texts[identifier] = dpg.add_text(color=QUIET_INK)
            if choice.hint:
                dpg.add_text(choice.hint, parent=self._fans, wrap=0, color=WARNING)

    def _ticker(self, identifier: str) -> Callable[[object], None]:
        return lambda value: self._session.tick(identifier, value is True)

    def _pick(self, label: object) -> None:
        labels = device_labels(self._session.devices)
        if isinstance(label, str) and label in labels:
            self._session.choose_device(labels.index(label))

    def _start_or_stop(self) -> None:
        if self._session.listening:
            self._session.stop_microphone()
        else:
            self._session.start_microphone()

    def _load_calibration(self, chosen: object) -> None:
        if (path := chosen_file(chosen)) is not None:
            self._session.load_calibration(path)


class LiveScreen:
    def __init__(self, session: Session, theme: Theme, forward: Forward) -> None:
        self._session = session
        self._theme = theme
        self._forward = forward

    def build(self) -> None:
        import dearpygui.dearpygui as dpg

        session = self._session
        with dpg.child_window(always_use_window_padding=True):
            heading("What the microphone hears", self._theme)
            self._level = dpg.add_text()
            self._notices = dpg.add_text(wrap=0, color=WARNING)
            with dpg.plot(
                width=-1,
                height=-52,
                no_title=True,
                no_menus=True,
                no_box_select=True,
                no_mouse_pos=True,
                no_inputs=True,
            ):
                dpg.add_plot_legend(location=dpg.mvPlot_Location_NorthEast)
                x = dpg.add_plot_axis(
                    dpg.mvXAxis, label="Pitch, Hz", scale=dpg.mvPlotScale_Log10
                )
                dpg.set_axis_limits(x, LOWEST_HZ, HIGHEST_HZ)
                ticks = tuple((_short(f), float(f)) for f in _TICKS_HZ)
                dpg.set_axis_ticks(x, ticks)
                self._y = dpg.add_plot_axis(dpg.mvYAxis, label=loudness_label(None))
                self._peaks = dpg.add_line_series(
                    [], [], label="Highest", parent=self._y
                )
                self._line = dpg.add_line_series([], [], label="Now", parent=self._y)
                dpg.bind_item_theme(self._peaks, self._theme.peak_line)
                dpg.bind_item_theme(self._line, self._theme.live_line)
                self._markers = [
                    dpg.add_plot_annotation(label="", color=BLUE, show=False)
                    for _ in range(_MARKERS)
                ]
            with dpg.group(horizontal=True):
                dpg.add_button(
                    label="Clear highest",
                    callback=self._forward(lambda _: session.reset_peaks()),
                )
                following = dpg.add_button(
                    label="Next: sound test",
                    callback=self._forward(lambda _: session.show("test")),
                )
                dpg.bind_item_theme(following, self._theme.primary)

    def update(self) -> None:
        import dearpygui.dearpygui as dpg

        session, frame = self._session, self._session.live
        show_text(self._notices, "\n".join(session.microphone_messages()))
        if frame is None:
            waiting = "Listening..."
            stopped = "Start the microphone in Set up to see its sound here."
            dpg.set_value(self._level, waiting if session.listening else stopped)
            for item in (self._line, self._peaks):
                dpg.set_value(item, [[], []])
        else:
            level = level_text(frame.snapshot.level_db, session.dba_offset)
            dpg.set_value(self._level, f"Level: {level}")
            dpg.set_value(self._line, [frame.freqs, frame.live_db])
            dpg.set_value(self._peaks, [frame.peak_freqs, frame.peak_db])
            dpg.set_axis_limits(self._y, *frame.limits)
        tones = () if frame is None else frame.snapshot.tones
        rows = label_rows([t.freq_hz for t in tones])
        for i, marker in enumerate(self._markers):
            if i >= len(tones):
                dpg.configure_item(marker, show=False)
                continue
            dpg.configure_item(
                marker,
                show=True,
                label=tone_label(tones[i]),
                default_value=(tones[i].freq_hz, tones[i].level_db),
                offset=(12, -12 - _LABEL_HEIGHT * rows[i]),
            )


class SoundTestScreen:
    def __init__(self, session: Session, theme: Theme, forward: Forward) -> None:
        self._session = session
        self._theme = theme
        self._forward = forward

    def build(self) -> None:
        import dearpygui.dearpygui as dpg

        session = self._session
        with dpg.child_window(always_use_window_padding=True):
            heading("Sound test", self._theme)
            for i, line in enumerate(WHAT_WILL_HAPPEN, 1):
                dpg.add_text(f"{i}.  {line}", wrap=0)
            dpg.add_spacer(height=4)
            dpg.add_text(STAY_QUIET, wrap=0)
            self._time = dpg.add_text(wrap=0)
            dpg.add_spacer(height=8)
            with dpg.group() as self._before:
                self._message = dpg.add_text(wrap=0, color=WARNING)
                dpg.add_text(SAVE_FIRST, wrap=0, color=WARNING)
                self._start = dpg.add_button(
                    label="Start",
                    width=160,
                    height=40,
                    callback=self._forward(lambda _: session.start_test()),
                )
                dpg.bind_item_theme(self._start, self._theme.primary)
                self._reason = dpg.add_text(wrap=0, color=QUIET_INK)
            with dpg.group(show=False) as self._during:
                self._step = dpg.add_text()
                self._bar = dpg.add_progress_bar(width=-1, height=18)
                self._notices = dpg.add_text(wrap=0, color=WARNING)
                self._stop = dpg.add_button(
                    label="Stop",
                    width=160,
                    height=40,
                    callback=self._forward(lambda _: session.stop_test()),
                )

    def update(self) -> None:
        import dearpygui.dearpygui as dpg

        session = self._session
        dpg.configure_item(self._before, show=not session.testing)
        dpg.configure_item(self._during, show=session.testing)
        plan = session.plan()
        length = duration_text(estimate_seconds(plan))
        count = len(plan.fans)
        fans = "1 fan" if count == 1 else f"{count} fans"
        show_text(self._time, f"It takes {length} for {fans}." if count else "")
        if session.testing:
            progress = session.progress
            message = "Getting ready" if progress is None else progress.message
            if session.stopping:
                message = "Stopping, and giving your fans back"
            dpg.set_value(self._step, message)
            share = 0.0 if progress is None else progress.done / max(progress.total, 1)
            dpg.set_value(self._bar, share)
            show_text(self._notices, "\n".join(session.microphone_messages()))
            dpg.configure_item(self._stop, enabled=not session.stopping)
            return
        reason = session.why_not_start()
        dpg.configure_item(self._start, enabled=reason is None)
        show_text(self._reason, reason or "")
        show_text(self._message, session.test_message or "")


class ResultsScreen:
    def __init__(self, session: Session, theme: Theme, forward: Forward) -> None:
        self._session = session
        self._theme = theme
        self._forward = forward
        self._drawn: Sequence[FanView] = ()

    def build(self) -> None:
        import dearpygui.dearpygui as dpg

        session = self._session
        with dpg.child_window(always_use_window_padding=True):
            with dpg.group(horizontal=True):
                self._save = dpg.add_button(
                    label="Save result",
                    callback=self._forward(lambda _: session.save_result()),
                )
                dpg.bind_item_theme(self._save, self._theme.primary)
                self._saved = dpg.add_text(color=QUIET_INK)
            self._notices = dpg.add_text(wrap=0, color=WARNING)
            with dpg.group() as self._fans:
                pass

    def update(self) -> None:
        import dearpygui.dearpygui as dpg

        session = self._session
        dpg.configure_item(self._save, enabled=session.can_save)
        dpg.set_value(self._saved, session.saved_message or "")
        show_text(self._notices, "\n".join(session.result_messages()))
        if session.views is self._drawn:
            return
        self._drawn = session.views
        dpg.delete_item(self._fans, children_only=True)
        for view in session.views:
            with dpg.group(parent=self._fans):
                self._draw(view)

    def _draw(self, view: FanView) -> None:
        import dearpygui.dearpygui as dpg

        dpg.add_spacer(height=6)
        heading(view.name, self._theme)
        dpg.add_text(view.sentence, wrap=0)
        low, high = view.level_limits
        with dpg.plot(
            width=-1,
            height=250,
            no_title=True,
            no_menus=True,
            no_box_select=True,
            no_mouse_pos=True,
            no_inputs=True,
        ):
            dpg.add_plot_legend(location=dpg.mvPlot_Location_SouthEast)
            x = dpg.add_plot_axis(dpg.mvXAxis, label="Fan speed, %")
            dpg.set_axis_limits(x, 0, 102)
            dpg.set_axis_ticks(x, tuple((str(p), float(p)) for p in range(0, 101, 10)))
            y = dpg.add_plot_axis(
                dpg.mvYAxis, label=loudness_label(self._session.result_offset)
            )
            dpg.set_axis_limits(y, low, high)
            for start, end in view.hums:
                shade = dpg.add_shade_series(
                    [start, end], [low, low], y2=[high, high], label="Hums", parent=y
                )
                dpg.bind_item_theme(shade, self._theme.hum)
            line = dpg.add_line_series(
                view.percent, view.level_db, label="Loudness", parent=y
            )
            dpg.bind_item_theme(line, self._theme.loudness)
            if view.hidden_percent:
                hidden = dpg.add_scatter_series(
                    view.hidden_percent,
                    view.hidden_level_db,
                    label="At most this loud: the room hides the fan",
                    parent=y,
                )
                dpg.bind_item_theme(hidden, self._theme.hidden)
        for note in view.notes:
            dpg.add_text(note, wrap=0, bullet=True, color=QUIET_INK)
        if view.worth_trying:
            dpg.add_text("Worth trying", color=INK)
            for suggestion in view.worth_trying:
                dpg.add_text(suggestion, wrap=0, color=QUIET_INK)


def heading(text: str, theme: Theme) -> None:
    import dearpygui.dearpygui as dpg

    item = dpg.add_text(text)
    if theme.heading_font is not None:
        dpg.bind_item_font(item, theme.heading_font)


def show_text(item: Item, text: str) -> None:
    """An empty text takes no room."""
    import dearpygui.dearpygui as dpg

    dpg.set_value(item, text)
    dpg.configure_item(item, show=bool(text))


def _short(hz: int) -> str:
    return str(hz) if hz < 1000 else f"{hz // 1000}k"
