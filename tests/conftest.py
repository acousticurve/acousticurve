import gc
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from clockwork import Clockwork
from PySide6.QtGui import QFontDatabase, QGuiApplication

from acousticurve.fancontrol.startup import RunKey
from acousticurve.ui.window import make_application


@pytest.fixture(autouse=True)
def no_startup_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test changes what Windows starts on this PC. A real test may need it."""

    def refuse(_key: RunKey, _command: str) -> None:
        raise OSError("not in a test")

    def nothing(_key: RunKey) -> None:
        pass

    monkeypatch.setattr(RunKey, "add", refuse)
    monkeypatch.setattr(RunKey, "remove", nothing)


@pytest.fixture(autouse=True)
def no_garbage_stays() -> Iterator[None]:
    """After a test with a window, Python's own collector is off in this process."""
    yield
    if not gc.isenabled():
        gc.collect()


@pytest.fixture
def clockwork() -> Iterator[Clockwork]:
    """The demo does not wait for its clock: demo_states.until() moves it."""
    with Clockwork(strict=False).running() as running:
        yield running
        running.finish()


@pytest.fixture(scope="session")
def application(tmp_path_factory: pytest.TempPathFactory) -> QGuiApplication:
    """No test opens a window on the screen."""
    os.environ["XDG_CACHE_HOME"] = str(tmp_path_factory.mktemp("cache"))
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    if sys.platform == "win32":  # that platform has no fonts of its own there
        os.environ["QT_QPA_FONTDIR"] = str(Path(os.environ["WINDIR"], "Fonts"))
    os.environ["QT_QUICK_BACKEND"] = "software"
    return make_application()


@pytest.fixture
def windows_font(application: QGuiApplication) -> Iterator[None]:
    """Text as wide as people see it. Selawik has the widths of Segoe UI, which Windows
    has itself. The usual fonts of Linux are wider, so less fits into the window."""
    before = application.font()
    for file in sorted((Path(__file__).parent / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(file))
    application.setFont("Selawik")
    yield
    application.setFont(before)
