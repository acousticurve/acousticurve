"""A second process that gives the fans back when the app cannot.

Task Manager shows a program together with the programs it has started, and End task on
such a group ends them all. So the helper has a program of its own, with a name that
says what it is, and is started by a launcher that ends at once. That leaves the helper
without a parent: it belongs to no group, and no tree of processes leads to it.
"""

import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from time import monotonic, sleep
from typing import Protocol

from ..log import log_to
from . import processes
from .dotnet import connect_rpc
from .model import FanControlError, FansStandStillError
from .processes import Identity, Process
from .restore import (
    Session,
    give_back,
    kept_own_config,
    last_beat,
    load_session,
    run_at_full_speed,
    when_free,
)
from .rpc import Rpc
from .startup import RunKey, Startup

HELPER = "internal-safety-helper"
"""The name of its program, which is what Task Manager shows. It tells people that they
have no reason to open it, and comes after AcoustiCurve.exe in the folder."""
HEARTBEAT_LIMIT_S = 60.0
_START_LIMIT_S = 30.0
_KEEP_TRYING_S = 600.0
_END_LIMIT_S = 5.0
_LOOK_S = 1.0
_RESTARTS = 3
"""Whatever ends the helper more often than that will not stop doing so."""

_logger = logging.getLogger(__name__)


class _Helper(Protocol):
    def running(self) -> bool: ...

    def leave(self) -> None:
        """Let it end by itself, which it does once the test is over."""
        ...

    def end(self) -> None: ...


class Watchdog:
    """The app's hold on the helper. If somebody ends it, another one is started."""

    def __init__(self, state_file: Path, helper: _Helper) -> None:
        self._state_file = state_file
        self._begun = _begun(state_file)
        self._helper: _Helper | None = helper
        self._over = threading.Event()
        self._keeper = threading.Thread(target=self._keep, daemon=True)
        self._keeper.start()

    def stop(self) -> None:
        """Only once the fans are back on the user's config."""
        self._over.set()
        self._keeper.join()
        if self._helper is not None:
            self._helper.leave()

    def _keep(self) -> None:
        restarts = 0
        while self._helper is not None and not self._over.wait(_LOOK_S):
            # Whatever goes wrong with a helper here, this thread has to live on: it is
            # what gives the fans back when there is none.
            running = False
            with suppress(OSError):
                running = self._helper.running()
            if running:
                continue
            if last_beat(self._state_file) is None:
                return  # it has given the fans back, or the app has
            _logger.warning("The safety helper stopped during a test")
            with suppress(OSError):
                self._helper.leave()
            self._helper = None
            if restarts < _RESTARTS:
                restarts += 1
                try:
                    self._helper = _start_helper(self._state_file)
                except (FanControlError, OSError) as error:
                    _logger.warning(
                        "The safety helper could not be restarted: %s", error
                    )
        if self._helper is None:
            self._give_back()

    def _give_back(self) -> None:
        """The app notices at its next sign of life that its test is over."""
        if last_beat(self._state_file) is not None:
            _logger.warning(
                "No test without a safety helper: restoring the fan settings"
            )
            _restore(self._state_file, connect_rpc, RunKey(), self._begun)


class _Apart:
    """A helper that has nothing to do with the app but its name."""

    def __init__(self, process: Process) -> None:
        self._process = process

    def running(self) -> bool:
        return self._process.running()

    def leave(self) -> None:
        if not self._process.ends_within(_END_LIMIT_S):
            self._process.end()
        self._process.close()

    def end(self) -> None:
        self._process.end()
        self._process.close()


class _Child:
    """A helper that End task on the app ends too, for when there is no other way.

    It reads from a pipe that closes when the app ends, however it ends.
    """

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self._process = process

    def running(self) -> bool:
        return self._process.poll() is None

    def leave(self) -> None:
        if self._process.stdin is not None:
            self._process.stdin.close()
        try:
            self._process.wait(timeout=_END_LIMIT_S)
        except subprocess.TimeoutExpired:
            self.end()

    def end(self) -> None:
        if self._process.stdin is not None:
            self._process.stdin.close()
        self._process.kill()
        self._process.wait()


def show_message(text: str) -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "AcoustiCurve", 0x40)
    else:
        print(text, file=sys.stderr)


def program() -> list[str]:
    """What starts this app once more."""
    if getattr(sys, "frozen", False):  # the packaged app has no Python to start
        return [sys.executable]
    return [sys.executable, "-m", "acousticurve"]


def helper_program() -> list[str]:
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).with_name(f"{HELPER}.exe"))]
    return program()


def start(state_file: Path) -> Watchdog:
    """Returns once the helper runs and has reached FanControl itself."""
    return Watchdog(state_file, _start_helper(state_file))


def launch(argv: Sequence[str]) -> int:
    """The launcher: start the helper, say which process it is, and end."""
    try:
        helper = subprocess.Popen(
            [*helper_program(), "--watchdog", *argv],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_hidden(),
        )
        identity = processes.identify(helper.pid)
        os.write(1, f"{identity.pid} {identity.started}".encode())
    except OSError:
        return 1
    return 0


def main(argv: Sequence[str]) -> int:
    """The helper: the state file, then the app's process id and start time.

    Without those two, the pipe on its standard input says when the app has ended.
    """
    state_file = Path(argv[0])
    with log_to(helper_log(state_file)):
        try:
            app_gone = _notice_end_of(_identity(argv[1:])) if argv[1:] else _hung_up()
            rpc = connect_rpc()
        except (FanControlError, OSError, ValueError) as error:
            _logger.warning("The safety helper could not start: %s", error)
            return 1
        ready = _ready_path(state_file)
        _logger.info("The safety helper is ready")
        ready.touch()
        try:
            return watch(state_file, app_gone, rpc, RunKey())
        finally:
            ready.unlink(missing_ok=True)  # if the app did not live to see it


def helper_log(state_file: Path) -> Path:
    """Beside the app's own log, which the app has open."""
    return state_file.parent.parent / "acousticurve-helper.log"


def watch(
    state_file: Path, app_gone: Callable[[], bool], rpc: Rpc, startup: Startup
) -> int:
    """Wait until the app has given the fans back, or do it when the app cannot."""
    begun = _begun(state_file)
    seen: int | None = None
    since = monotonic()
    while (beat := last_beat(state_file)) is not None:
        if beat != seen:
            seen, since = beat, monotonic()
        gone = app_gone()
        if gone or monotonic() - since >= HEARTBEAT_LIMIT_S:
            why = "is gone" if gone else f"was silent for {HEARTBEAT_LIMIT_S:.0f} s"
            _logger.warning("AcoustiCurve %s during a test", why)
            return _restore(state_file, lambda: rpc, startup, begun)
        sleep(1)
    _logger.info("The test is over; the safety helper exits")
    return 0


def _begun(state_file: Path) -> Session | None:
    """What the app has just written, as it starts a test."""
    with suppress(FanControlError, OSError):
        return load_session(state_file)
    return None


def _restore(
    state_file: Path,
    connect: Callable[[], Rpc],
    startup: Startup,
    begun: Session | None = None,
) -> int:
    """begun: if the note is still the same, it needs no other proof. Only the registry
    can know better."""
    first: Path | None = None
    until = monotonic() + _KEEP_TRYING_S
    while monotonic() < until:
        # An OSError when a virus scanner, say, holds one of the test's files.
        with suppress(FanControlError, OSError):
            session = load_session(state_file)
            if session is None:
                return 0
            first = first or session.test_config
            if session.test_config != first:
                return 0  # the app has given the fans back, and begun another test
            kept = kept_own_config(session, startup)
            session = replace(session, is_known=kept is None and session == begun)
            run_at_full_speed(state_file, session)
            try:
                give_back(connect(), state_file, session, startup, nobody_looks=True)
            except FansStandStillError:
                return 1
            return 0
        sleep(5)
    _logger.warning("The fan settings could not be restored; no more attempts")
    return 1


def _start_helper(state_file: Path) -> _Helper:
    ways: list[tuple[str, Callable[[Path], _Helper]]] = [
        ("on its own", _start_apart),
        ("as a part of the app", _start_child),
    ]
    for how, begin in ways:
        try:
            # One that stays would say that the new helper is ready before it is.
            when_free(lambda: _ready_path(state_file).unlink(missing_ok=True))
            helper = begin(state_file)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            _logger.warning("The safety helper did not start %s: %s", how, error)
            continue
        if _gets_ready(helper, state_file):
            _logger.info("The safety helper runs %s", how)
            return helper
        _logger.warning("The safety helper started %s, but was never ready", how)
        helper.end()
    raise _not_started()


def _start_apart(state_file: Path) -> _Helper:
    app = processes.current()
    launcher = [*helper_program(), "--launch", str(state_file)]
    launcher += [str(app.pid), str(app.started)]
    try:
        answer = _run(launcher, _outside_of_jobs())
    except PermissionError:
        # Whoever started the app keeps what it starts in one job, and may end that.
        _logger.warning("The safety helper has to share the app's job object")
        answer = _run(launcher, 0)
    return _Apart(processes.open_process(_identity(answer.split())))


def _run(launcher: Sequence[str], flags: int) -> str:
    return subprocess.run(
        launcher,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=_START_LIMIT_S,
        creationflags=_hidden() | flags,
        check=True,
        encoding="ascii",
    ).stdout


def _start_child(state_file: Path) -> _Helper:
    process = subprocess.Popen(
        [*program(), "--watchdog", str(state_file)],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=_hidden(),
    )
    return _Child(process)


def _gets_ready(helper: _Helper, state_file: Path) -> bool:
    ready = _ready_path(state_file)
    until = monotonic() + _START_LIMIT_S
    while helper.running() and monotonic() < until:
        if ready.exists():
            with suppress(OSError):
                ready.unlink()
            return True
        sleep(0.05)
    return False


def _identity(words: Sequence[str]) -> Identity:
    pid, started = words
    return Identity(int(pid), int(started))


def _notice_end_of(app: Identity) -> Callable[[], bool]:
    try:
        process = processes.open_process(app)
    except ProcessLookupError:
        return lambda: True
    return lambda: not process.running()


def _hung_up() -> Callable[[], bool]:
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


def _outside_of_jobs() -> int:
    if sys.platform == "win32":
        return subprocess.CREATE_BREAKAWAY_FROM_JOB
    return 0


def _ready_path(state_file: Path) -> Path:
    return state_file.with_suffix(".ready")


def _not_started() -> FanControlError:
    return FanControlError(
        "The safety helper, which restores your fan settings if the "
        "app crashes, did not start, so the test did not start "
        "either. Try again, or restart AcoustiCurve."
    )
