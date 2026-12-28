"""The window's colours and fonts."""

import os
from dataclasses import dataclass
from pathlib import Path

type Colour = tuple[int, int, int, int]

PAGE: Colour = (11, 11, 11, 255)
SURFACE: Colour = (25, 25, 25, 255)
CONTROL: Colour = (48, 48, 48, 255)
CONTROL_HOVER: Colour = (62, 62, 62, 255)
GRID: Colour = (48, 48, 48, 255)
INK: Colour = (239, 239, 239, 255)
QUIET_INK: Colour = (156, 156, 156, 255)
FAINT_INK: Colour = (104, 104, 104, 255)
CLEAR: Colour = (0, 0, 0, 0)
BLUE: Colour = (51, 140, 237, 255)
ORANGE: Colour = (231, 102, 36, 255)
ACCENT: Colour = (35, 112, 205, 255)
ACCENT_HOVER: Colour = (37, 125, 224, 255)
WARNING: Colour = (251, 179, 21, 255)
WARNING_WASH: Colour = (251, 179, 21, 60)

_TEXT_SIZE = 19
_HEADING_SIZE = 24


@dataclass(frozen=True)
class Theme:
    """What the screens bind to their items."""

    primary: int | str
    """For the one button that leads on, and the screen being shown."""
    live_line: int | str
    peak_line: int | str
    loudness: int | str
    hidden: int | str
    hum: int | str
    heading_font: int | str | None


def make_theme() -> Theme:
    import dearpygui.dearpygui as dpg

    core, plots = dpg.mvThemeCat_Core, dpg.mvThemeCat_Plots
    with dpg.theme() as everything:
        with dpg.theme_component(dpg.mvAll):
            for target, colour in (
                (dpg.mvThemeCol_WindowBg, PAGE),
                (dpg.mvThemeCol_ChildBg, SURFACE),
                (dpg.mvThemeCol_PopupBg, SURFACE),
                (dpg.mvThemeCol_TitleBgActive, SURFACE),
                (dpg.mvThemeCol_Border, GRID),
                (dpg.mvThemeCol_Text, INK),
                (dpg.mvThemeCol_FrameBg, CONTROL),
                (dpg.mvThemeCol_FrameBgHovered, CONTROL_HOVER),
                (dpg.mvThemeCol_FrameBgActive, CONTROL_HOVER),
                (dpg.mvThemeCol_Button, CONTROL),
                (dpg.mvThemeCol_ButtonHovered, CONTROL_HOVER),
                (dpg.mvThemeCol_ButtonActive, CONTROL_HOVER),
                (dpg.mvThemeCol_Header, CONTROL),
                (dpg.mvThemeCol_HeaderHovered, CONTROL_HOVER),
                (dpg.mvThemeCol_CheckMark, BLUE),
                (dpg.mvThemeCol_PlotHistogram, ACCENT),
            ):
                dpg.add_theme_color(target, colour, category=core)
            for target, colour in (
                (dpg.mvPlotCol_FrameBg, CLEAR),
                (dpg.mvPlotCol_PlotBg, CLEAR),
                (dpg.mvPlotCol_PlotBorder, GRID),
                (dpg.mvPlotCol_AxisGrid, GRID),
                (dpg.mvPlotCol_AxisText, QUIET_INK),
                (dpg.mvPlotCol_LegendBg, SURFACE),
                (dpg.mvPlotCol_LegendBorder, CLEAR),
                (dpg.mvPlotCol_LegendText, INK),
            ):
                dpg.add_theme_color(target, colour, category=plots)
            for target, x, y in (
                (dpg.mvStyleVar_WindowPadding, 16, 14),
                (dpg.mvStyleVar_FramePadding, 10, 6),
                (dpg.mvStyleVar_ItemSpacing, 10, 6),
                (dpg.mvStyleVar_FrameRounding, 4, -1),
                (dpg.mvStyleVar_ChildRounding, 6, -1),
                (dpg.mvStyleVar_ChildBorderSize, 0, -1),
            ):
                dpg.add_theme_style(target, x, y, category=core)
        with dpg.theme_component(dpg.mvButton, enabled_state=False):
            for target in (
                dpg.mvThemeCol_Button,
                dpg.mvThemeCol_ButtonHovered,
                dpg.mvThemeCol_ButtonActive,
            ):
                dpg.add_theme_color(target, SURFACE, category=core)
            dpg.add_theme_color(dpg.mvThemeCol_Text, FAINT_INK, category=core)
    dpg.bind_theme(everything)

    with dpg.theme() as primary, dpg.theme_component(dpg.mvButton):
        dpg.add_theme_color(dpg.mvThemeCol_Button, ACCENT, category=core)
        dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, ACCENT_HOVER, category=core)
        dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, ACCENT_HOVER, category=core)
    with dpg.theme() as hum, dpg.theme_component(dpg.mvShadeSeries):
        dpg.add_theme_color(dpg.mvPlotCol_Fill, WARNING_WASH, category=plots)
    return Theme(
        primary=primary,
        live_line=_line(BLUE, 2),
        peak_line=_line(ORANGE, 1.5),
        loudness=_line(BLUE, 2, marker=BLUE),
        hidden=_line(QUIET_INK, 1.5, marker=SURFACE),
        hum=hum,
        heading_font=_fonts(),
    )


def _line(colour: Colour, weight: float, marker: Colour | None = None) -> int | str:
    """marker: its fill, where the points themselves are to be seen."""
    import dearpygui.dearpygui as dpg

    plots = dpg.mvThemeCat_Plots
    with dpg.theme() as theme:
        for kind in (dpg.mvLineSeries, dpg.mvScatterSeries):
            with dpg.theme_component(kind):
                dpg.add_theme_color(dpg.mvPlotCol_Line, colour, category=plots)
                dpg.add_theme_style(
                    dpg.mvPlotStyleVar_LineWeight, weight, category=plots
                )
                if marker is None:
                    continue
                dpg.add_theme_color(dpg.mvPlotCol_MarkerFill, marker, category=plots)
                dpg.add_theme_color(dpg.mvPlotCol_MarkerOutline, colour, category=plots)
                for target, value in (
                    (dpg.mvPlotStyleVar_Marker, dpg.mvPlotMarker_Circle),
                    (dpg.mvPlotStyleVar_MarkerSize, 4),
                    (dpg.mvPlotStyleVar_MarkerWeight, 1.5),
                ):
                    dpg.add_theme_style(target, value, category=plots)
    return theme


def _fonts() -> int | str | None:
    """Windows' own font, if it is there. Returns the one for headings."""
    import dearpygui.dearpygui as dpg

    folder = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    text, heading = folder / "segoeui.ttf", folder / "seguisb.ttf"
    if not (text.exists() and heading.exists()):
        return None
    with dpg.font_registry():
        dpg.bind_font(dpg.add_font(str(text), _TEXT_SIZE))
        return dpg.add_font(str(heading), _HEADING_SIZE)
