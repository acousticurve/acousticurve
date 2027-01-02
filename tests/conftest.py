import gc
import os
import sys
import time
import zlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from clockwork import Clockwork
from PySide6.QtGui import QFontDatabase, QGuiApplication

from acousticurve.fancontrol.startup import RunKey
from acousticurve.ui.window import make_application

_MOST_CPU_S = 45
_MOST_S = 90
"""For one test on GitHub. The slowest took 28 s in all on a busy PC with Windows. Time
on the CPU, as a busy runner does not change that much; the other for one that waits."""


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--part", default="1/1", help="2/3 runs the second of three parts")


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Each test is in exactly one part, the same on every worker and system."""
    part, parts = (int(n) for n in config.getoption("--part").split("/"))
    if not 1 <= part <= parts:
        raise pytest.UsageError("--part has to be one of its parts, such as 1/2")
    here = [i for i in items if zlib.crc32(i.nodeid.encode()) % parts == part - 1]
    if left := [*set(items) - set(here)]:
        config.hook.pytest_deselected(items=left)
    items[:] = here


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    """On GitHub, a test that got too slow fails, before all of them do."""
    cpu, since = time.process_time(), time.monotonic()
    yield
    if "GITHUB_ACTIONS" not in os.environ:
        return
    cpu, took = time.process_time() - cpu, time.monotonic() - since
    if cpu > _MOST_CPU_S or took > _MOST_S:
        pytest.fail(
            f"{item.name} is too slow: {cpu:.0f} s on the CPU, {took:.0f} s in all. "
            f"The most is {_MOST_CPU_S} s on the CPU and {_MOST_S} s in all. "
            "docs/developing.md says what to do.",
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def no_startup_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test changes the registry of this PC. A real test may need what is there."""

    def refuse(_key: RunKey, *_: str) -> None:
        raise OSError("not in a test")

    def nothing(_key: RunKey, *_: str) -> None:
        pass

    monkeypatch.setattr(RunKey, "add", refuse)
    monkeypatch.setattr(RunKey, "remove", nothing)
    monkeypatch.setattr(RunKey, "keep_config", refuse)
    monkeypatch.setattr(RunKey, "kept_config", nothing)
    monkeypatch.setattr(RunKey, "drop_config", nothing)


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
