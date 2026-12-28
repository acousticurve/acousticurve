import os
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QGuiApplication

from acousticurve.ui.window import make_application


@pytest.fixture(scope="session")
def application(tmp_path_factory: pytest.TempPathFactory) -> QGuiApplication:
    """No test opens a window on the screen."""
    os.environ["XDG_CACHE_HOME"] = str(tmp_path_factory.mktemp("cache"))
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    if sys.platform == "win32":  # that platform has no fonts of its own there
        os.environ["QT_QPA_FONTDIR"] = str(Path(os.environ["WINDIR"], "Fonts"))
    os.environ["QT_QUICK_BACKEND"] = "software"
    return make_application()
