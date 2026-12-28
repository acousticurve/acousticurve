import os

import pytest
from PySide6.QtGui import QGuiApplication

from acousticurve.ui.window import make_application


@pytest.fixture(scope="session")
def application(tmp_path_factory: pytest.TempPathFactory) -> QGuiApplication:
    """No test opens a window on the screen."""
    os.environ["XDG_CACHE_HOME"] = str(tmp_path_factory.mktemp("cache"))
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QT_QUICK_BACKEND"] = "software"
    return make_application()
