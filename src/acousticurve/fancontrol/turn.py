"""One process at a time gives the fans back.

The app, its helper and the restore at sign-in can all do it. If one removed the files
of the test's config while another had it loaded, the fans would have no speed at all.
"""

import logging
import os
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

_LOOK_S = 0.25
_SILENT_S = 60.0
"""Whoever has the turn gives a sign of life every few seconds, so one that has not for
this long hangs."""
_LONGEST_LOOK_S = 1.0
"""A longer gap is this PC's sleep, in which nobody could give a sign."""

_logger = logging.getLogger(__name__)


def lock_path(state_file: Path) -> Path:
    """Beside the work folder. It stays there: a lock on a file that somebody removes
    and makes anew keeps nobody out."""
    return state_file.parent.with_suffix(".lock")


@contextmanager
def our_turn(
    path: Path, sign_of_life: Callable[[], object], on_wait: Callable[[], None]
) -> Generator[None]:
    """Wait until no other process has the turn. It is free again when this ends, and
    also when the process does, however it ends: the system sees to that.

    sign_of_life: something that changes while the other one is at work.
    on_wait: called whenever the turn is still taken.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        file = os.open(path, os.O_RDWR | os.O_CREAT)
    except OSError:  # better two at a time than none
        _logger.warning("No lock on %s", path, exc_info=True)
        yield
        return
    ours = False
    try:
        ours = _wait_for(file, sign_of_life, on_wait)
        yield
    finally:
        if ours:
            release(file)
        os.close(file)


def _wait_for(
    file: int, sign_of_life: Callable[[], object], on_wait: Callable[[], None]
) -> bool:
    """False if the one that has it hangs. This one then goes on without it."""
    seen, looked, silent_s = sign_of_life(), monotonic(), 0.0
    while not take(file):
        on_wait()
        sleep(_LOOK_S)
        sign, now = sign_of_life(), monotonic()
        passed_s = min(now - looked, _LONGEST_LOOK_S)
        silent_s = silent_s + passed_s if sign == seen else 0.0
        if silent_s >= _SILENT_S:
            _logger.warning("Another process is stuck while restoring the fan settings")
            return False
        seen, looked = sign, now
    return True


def take(file: int) -> bool:
    """Lock an open file, until release() or the end of this process. False if another
    one has it."""
    try:
        if sys.platform == "win32":
            os.lseek(file, 0, os.SEEK_SET)
            msvcrt.locking(file, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def release(file: int) -> None:
    if sys.platform == "win32":
        os.lseek(file, 0, os.SEEK_SET)
        msvcrt.locking(file, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(file, fcntl.LOCK_UN)
