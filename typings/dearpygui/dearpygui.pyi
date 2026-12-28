"""The parts of Dear PyGui 2.3 that AcoustiCurve uses."""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager

type _Item = int | str
type _Callback = Callable[[_Item, object], None]
type _Colour = tuple[int, int, int, int]

# Every constant is a number whose name breaks the naming rules, mvAll for one.
def __getattr__(name: str) -> int: ...
def create_context() -> None: ...
def destroy_context() -> None: ...
def create_viewport(
    *,
    title: str,
    width: int,
    height: int,
    min_width: int,
    min_height: int,
    disable_close: bool,
    clear_color: _Colour,
) -> None: ...
def setup_dearpygui() -> None: ...
def show_viewport() -> None: ...
def is_dearpygui_running() -> bool: ...
def render_dearpygui_frame() -> None: ...
def set_exit_callback(callback: Callable[[], None]) -> str: ...
def set_primary_window(window: _Item, value: bool) -> None: ...
def window(
    *,
    label: str = "",
    show: bool = True,
    modal: bool = False,
    no_close: bool = False,
    no_resize: bool = False,
    no_move: bool = False,
    no_title_bar: bool = False,
    autosize: bool = False,
    pos: Sequence[int] = ...,
) -> AbstractContextManager[_Item]: ...
def group(
    *,
    parent: _Item = 0,
    horizontal: bool = False,
    horizontal_spacing: float = -1,
    show: bool = True,
) -> AbstractContextManager[_Item]: ...
def child_window(
    *,
    width: int = 0,
    height: int = 0,
    border: bool = True,
    show: bool = True,
    always_use_window_padding: bool = False,
) -> AbstractContextManager[_Item]: ...
def file_dialog(
    *,
    label: str,
    width: int,
    height: int,
    show: bool,
    modal: bool,
    callback: _Callback,
) -> AbstractContextManager[_Item]: ...
def add_file_extension(extension: str) -> _Item: ...
def add_text(
    default_value: str = "",
    *,
    parent: _Item = 0,
    wrap: int = -1,
    bullet: bool = False,
    color: _Colour = ...,
    show: bool = True,
) -> _Item: ...
def add_button(
    *, label: str, callback: _Callback, width: int = 0, height: int = 0
) -> _Item: ...
def add_checkbox(
    *,
    label: str,
    callback: _Callback,
    default_value: bool = False,
) -> _Item: ...
def add_combo(
    items: Sequence[str] = ...,
    *,
    label: str = "",
    callback: _Callback,
    default_value: str = "",
    width: int = 0,
) -> _Item: ...
def add_radio_button(items: Sequence[str], *, callback: _Callback) -> _Item: ...
def add_progress_bar(*, width: int = 0, height: int = 0) -> _Item: ...
def add_spacer(*, width: int = 0, height: int = 0) -> _Item: ...
def plot(
    *,
    width: int = 0,
    height: int = 0,
    no_title: bool = True,
    no_menus: bool = True,
    no_box_select: bool = True,
    no_mouse_pos: bool = True,
    no_inputs: bool = True,
) -> AbstractContextManager[_Item]: ...
def add_plot_legend(*, location: int, horizontal: bool = False) -> _Item: ...
def add_plot_axis(
    axis: int,
    *,
    label: str,
    scale: int = ...,
    no_gridlines: bool = False,
    no_highlight: bool = False,
) -> _Item: ...
def add_line_series(
    x: Sequence[float], y: Sequence[float], *, label: str, parent: _Item
) -> _Item: ...
def add_scatter_series(
    x: Sequence[float], y: Sequence[float], *, label: str, parent: _Item
) -> _Item: ...
def add_shade_series(
    x: Sequence[float],
    y1: Sequence[float],
    *,
    y2: Sequence[float],
    label: str,
    parent: _Item,
) -> _Item: ...
def add_plot_annotation(
    *,
    label: str,
    default_value: tuple[float, float] = ...,
    offset: tuple[float, float] = ...,
    color: _Colour = ...,
    clamped: bool = True,
    show: bool = True,
) -> _Item: ...
def set_axis_limits(axis: _Item, ymin: float, ymax: float) -> None: ...
def set_axis_ticks(axis: _Item, label_pairs: tuple[tuple[str, float], ...]) -> None: ...
def theme() -> AbstractContextManager[_Item]: ...
def theme_component(
    item_type: int = 0, *, enabled_state: bool = True
) -> AbstractContextManager[_Item]: ...
def add_theme_color(target: int, value: _Colour, *, category: int = 0) -> _Item: ...
def add_theme_style(
    target: int, x: float, y: float = -1, *, category: int = 0
) -> _Item: ...
def bind_theme(theme: _Item) -> None: ...
def bind_item_theme(item: _Item, theme: _Item) -> None: ...
def font_registry() -> AbstractContextManager[_Item]: ...
def add_font(file: str, size: int) -> _Item: ...
def bind_font(font: _Item) -> _Item: ...
def bind_item_font(item: _Item, font: _Item) -> None: ...
def set_value(item: _Item, value: object) -> None: ...
def configure_item(item: _Item, **settings: object) -> None: ...
def delete_item(item: _Item, *, children_only: bool = False) -> None: ...
