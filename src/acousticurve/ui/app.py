"""The window itself."""

from collections.abc import Callable
from queue import SimpleQueue

from .screens import (
    Callback,
    Item,
    LiveScreen,
    ResultsScreen,
    SetupScreen,
    SoundTestScreen,
    heading,
    show_text,
)
from .services import Services
from .session import Screen, Session
from .theme import PAGE, WARNING, make_theme

_TITLES: dict[Screen, str] = {
    "setup": "1  Set up",
    "live": "2  Listen",
    "test": "3  Sound test",
    "results": "4  Results",
}


def run_window(services: Services) -> int:
    """Show the window until people close it. Returns the program's exit code."""
    import dearpygui.dearpygui as dpg

    dpg.create_context()
    session = Session(services)
    try:
        window = Window(session)
        window.build()
        dpg.setup_dearpygui()
        dpg.show_viewport()
        session.start()
        while dpg.is_dearpygui_running() and not session.can_close:
            window.update()
            dpg.render_dearpygui_frame()
    finally:
        session.close()
        dpg.destroy_context()
    return 0


class Window:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._clicks: SimpleQueue[Callable[[], None]] = SimpleQueue()
        self._highlighted: Screen | None = None
        self._buttons: dict[Screen, Item] = {}
        self._pages: dict[Screen, Item] = {}

    def build(self) -> None:
        import dearpygui.dearpygui as dpg

        self._theme = make_theme()
        session, theme = self._session, self._theme
        self._screens = {
            "setup": SetupScreen(session, theme, self._forward),
            "live": LiveScreen(session, theme, self._forward),
            "test": SoundTestScreen(session, theme, self._forward),
            "results": ResultsScreen(session, theme, self._forward),
        }
        with dpg.window() as main:
            with dpg.group(horizontal=True):
                for screen, title in _TITLES.items():
                    self._buttons[screen] = dpg.add_button(
                        label=title, callback=self._forward(self._opener(screen))
                    )
            self._problem = dpg.add_text(wrap=0, color=WARNING, show=False)
            for screen in _TITLES:
                with dpg.group(show=False) as page:
                    self._screens[screen].build()
                self._pages[screen] = page
        with dpg.window(
            show=False,
            modal=True,
            no_close=True,
            no_move=True,
            no_resize=True,
            no_title_bar=True,
            autosize=True,
            pos=(340, 300),
        ) as self._closing:
            heading("Giving your fans back", theme)
            dpg.add_text("The window closes in a moment.")
        dpg.create_viewport(
            title="AcoustiCurve",
            width=1120,
            height=800,
            min_width=900,
            min_height=640,
            disable_close=True,
            clear_color=PAGE,
        )
        # With disable_close, this is where a click on the window's X arrives.
        dpg.set_exit_callback(lambda: self._clicks.put(session.ask_to_close))
        dpg.set_primary_window(main, True)

    def update(self) -> None:
        import dearpygui.dearpygui as dpg

        while not self._clicks.empty():
            self._clicks.get()()
        session = self._session
        session.pump()
        show_text(self._problem, session.problem or "")
        dpg.configure_item(self._closing, show=session.closing)
        for screen, button in self._buttons.items():
            dpg.configure_item(button, enabled=session.can_show(screen))
        if session.screen != self._highlighted:
            self._highlighted = session.screen
            for screen, button in self._buttons.items():
                shown = screen == session.screen
                dpg.configure_item(self._pages[screen], show=shown)
                dpg.bind_item_theme(button, self._theme.primary if shown else 0)
        self._screens[session.screen].update()

    def _opener(self, screen: Screen) -> Callable[[object], None]:
        return lambda _: self._session.show(screen)

    def _forward(self, action: Callable[[object], None]) -> Callback:
        """Dear PyGui calls back on its own thread; the session wants the window's."""

        def callback(sender: Item, value: object) -> None:
            self._clicks.put(lambda: action(value))

        return callback
