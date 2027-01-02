"""Give the fans back after a restart, when the app and its watchdog are gone.

FanControl then starts with the config it had last, which is the test's.
"""

import logging
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from time import monotonic, sleep

from ..log import log_to
from . import watchdog
from .dotnet import connect_rpc
from .model import FanControlError, FansStandStillError
from .restore import give_back, load_session, run_at_full_speed
from .rpc import Rpc
from .startup import LONGEST_COMMAND, RunKey, Startup

_SIGN_IN_S = 30.0
"""Changing the list while Windows goes through it can skip somebody's program."""
_KEEP_TRYING_S = 600.0

_logger = logging.getLogger(__name__)


def prepare(state_file: Path, startup: Startup) -> bool:
    """Have the next sign-in run main(). False if that is not possible."""
    command = _command(state_file)
    if len(command) > LONGEST_COMMAND:
        _logger.warning("no restore after a restart: the folder's path is too long")
        return False
    try:
        startup.add(command)
    except OSError:
        _logger.warning("no restore after a restart", exc_info=True)
        return False
    return True


def main(argv: Sequence[str]) -> int:
    """The process that Windows starts. The only argument is the state file."""
    state_file = _home() / argv[0]
    with log_to(watchdog.helper_log(state_file)):
        return restore(state_file, connect_rpc, RunKey())


def restore(state_file: Path, connect: Callable[[], Rpc], startup: Startup) -> int:
    """Wait for FanControl, and load the user's config if it still has the test's."""
    try:
        session = load_session(state_file)
        if session is not None:
            # FanControl may be running with the test's config already.
            run_at_full_speed(state_file, session)
        sleep(_SIGN_IN_S)
        if session is None:
            if load_session(state_file) is None:
                _logger.info("After sign-in: no test was interrupted")
                startup.remove()
            return 0
    except (FanControlError, OSError) as error:
        _logger.warning("After sign-in: %s", error)
        return 1
    _logger.info("After sign-in: a test was interrupted")
    until = monotonic() + _KEEP_TRYING_S
    failure: FanControlError | None = None
    while monotonic() < until:
        try:
            rpc = connect()
            if load_session(state_file) != session:
                return 0  # the app was opened meanwhile and has seen to it
            # While FanControl starts it may not know its config yet.
            if rpc.current_config().is_file():
                give_back(rpc, state_file, session, startup, nobody_looks=True)
                return 0
        except FansStandStillError:
            return 1  # the next start of the app looks again, and tells
        except FanControlError as error:
            failure = error
        sleep(5)
    _logger.warning("%s Trying again at the next sign-in", failure or "No config yet.")
    return 1


def _command(state_file: Path) -> str:
    home = _home()
    # In the package this saves half the length.
    short = (
        state_file.relative_to(home) if state_file.is_relative_to(home) else state_file
    )
    return subprocess.list2cmdline([*watchdog.program(), "--restore", str(short)])


def _home() -> Path:
    return Path(sys.executable).parent
