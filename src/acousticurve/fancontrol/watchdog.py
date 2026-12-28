"""A second process that gives the fans back when the app cannot."""

import os
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from contextlib import suppress
from pathlib import Path
from time import monotonic, sleep

from .dotnet import connect_rpc
from .model import FanControlError
from .restore import give_back, last_beat, load_session
from .rpc import Rpc
from .startup import RunKey, Startup

HEARTBEAT_LIMIT_S = 60.0
_START_LIMIT_S = 30.0
_KEEP_TRYING_S = 600.0


class Watchdog:
    """The app's hold on the running process.

    The process reads from a pipe that closes when the app ends, however it ends.
    """

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self._process = process

    def stop(self) -> None:
        """Only once the fans are back on the user's config."""
        if self._process.stdin is not None:
            self._process.stdin.close()
        try:
            self._process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()


def program() -> list[str]:
    """What starts this app once more."""
    if getattr(sys, "frozen", False):  # the packaged app has no Python to start
        return [sys.executable]
    return [sys.executable, "-m", "acousticurve"]


def command(state_file: Path) -> list[str]:
    return [*program(), "--watchdog", str(state_file)]


def start(state_file: Path) -> Watchdog:
    """Returns once it runs and has reached FanControl itself."""
    ready = _ready_path(state_file)
    ready.unlink(missing_ok=True)
    try:
        process = subprocess.Popen(
            command(state_file),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_hidden(),
        )
    except OSError as error:
        raise _not_started() from error
    watchdog = Watchdog(process)
    until = monotonic() + _START_LIMIT_S
    while process.poll() is None and monotonic() < until:
        if ready.exists():
            with suppress(OSError):
                ready.unlink()
            return watchdog
        sleep(0.05)
    process.kill()
    watchdog.stop()
    raise _not_started()


def main(argv: Sequence[str]) -> int:
    """The watchdog process. The only argument is the state file."""
    state_file = Path(argv[0])
    app_gone = _notice_end_of_app()
    try:
        rpc = connect_rpc()
    except FanControlError:
        return 1
    _ready_path(state_file).touch()
    return watch(state_file, app_gone, rpc, RunKey())


def watch(
    state_file: Path, app_gone: Callable[[], bool], rpc: Rpc, startup: Startup
) -> int:
    """Wait until the app has given the fans back, or do it when the app cannot."""
    seen: int | None = None
    since = monotonic()
    while (beat := last_beat(state_file)) is not None:
        if beat != seen:
            seen, since = beat, monotonic()
        if app_gone() or monotonic() - since >= HEARTBEAT_LIMIT_S:
            return _restore(state_file, rpc, startup)
        sleep(1)
    return 0


def _restore(state_file: Path, rpc: Rpc, startup: Startup) -> int:
    until = monotonic() + _KEEP_TRYING_S
    while monotonic() < until:
        with suppress(FanControlError):
            session = load_session(state_file)
            if session is not None:
                give_back(rpc, state_file, session, startup)
            return 0
        sleep(5)
    return 1


def _notice_end_of_app() -> Callable[[], bool]:
    gone = threading.Event()

    def wait() -> None:
        with suppress(OSError):
            while os.read(0, 1):
                pass
        gone.set()

    threading.Thread(target=wait, daemon=True).start()
    return gone.is_set


def _hidden() -> int:
    # Without a window, and not closed together with the app's own.
    if sys.platform == "win32":
        return subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    return 0


def _ready_path(state_file: Path) -> Path:
    return state_file.with_suffix(".ready")


def _not_started() -> FanControlError:
    return FanControlError(
        "The safety helper that gives your fans back did not start, so the test did "
        "not start either. Try again, or restart AcoustiCurve."
    )
