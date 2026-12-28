"""Give the fans back to the user's own config, also after a crash.

While a test runs, a small file says which config to go back to. Whoever comes first
uses it: the app itself, the watchdog, the next sign-in, or the app's next start.
"""

import json
import logging
import os
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep, time_ns

from .config import as_object, text
from .model import FanControlError
from .rpc import Rpc
from .startup import Startup

_KEEP_TRYING_S = 120.0
"""Longer than FanControl is known to stand still when a graphics driver hangs."""
_SWITCH_CHECKS = 20
_SWITCH_CHECK_S = 0.25

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Session:
    user_config: Path
    test_config: Path
    """Its name is unique, so it cannot be mistaken for another config."""


def state_path(work_folder: Path) -> Path:
    return work_folder / "restore.json"


def save_session(state_file: Path, session: Session) -> None:
    partial = state_file.with_suffix(".tmp")
    fields = {
        "user_config": str(session.user_config),
        "test_config": str(session.test_config),
    }
    with partial.open("w", encoding="utf-8") as file:
        json.dump(fields, file, ensure_ascii=False)
        file.flush()
        os.fsync(file.fileno())
    os.replace(partial, state_file)


def load_session(state_file: Path) -> Session | None:
    """None when no test is running, or its fans have been given back."""
    fields: dict[str, object] = {}
    try:
        fields = as_object(json.loads(state_file.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except OSError, ValueError:
        pass  # reported below
    user, test = text(fields, "user_config"), text(fields, "test_config")
    if user is None or test is None:
        raise FanControlError(
            "The last test did not end properly. Choose your own config in FanControl, "
            f"then delete {state_file}."
        )
    return Session(Path(user), Path(test))


def beat(state_file: Path) -> None:
    """Tell the watchdog that the test is going on."""
    now = time_ns()
    try:
        when_free(lambda: os.utime(state_file, ns=(now, now)))
    except FileNotFoundError:
        raise FanControlError(
            "The test stopped, and the fans were given back to your own config."
        ) from None


def last_beat(state_file: Path) -> int | None:
    """Changes with every beat; None once the fans have been given back."""
    try:
        return state_file.stat().st_mtime_ns
    except FileNotFoundError:
        return None
    except OSError:
        return 0


def when_free(action: Callable[[], None]) -> None:
    """Windows refuses while another program has the file open for a moment."""
    for _ in range(20):
        try:
            return action()
        except PermissionError:
            sleep(0.05)
    return action()


def switched_to(rpc: Rpc, path: Path) -> bool:
    """Wait for FanControl to use this config."""
    for _ in range(_SWITCH_CHECKS):
        if _same(rpc.current_config(), path):
            return True
        sleep(_SWITCH_CHECK_S)
    return False


def give_back(
    rpc: Rpc,
    state_file: Path,
    session: Session,
    startup: Startup,
    *,
    reload: bool = False,
    on_trouble: Callable[[], None] | None = None,
) -> None:
    """Load the user's config, unless FanControl has left the test config already.

    reload is for a load that failed and may yet take effect. This may take two minutes
    before it raises, so on_trouble is called once, when the first attempt fails.
    """
    failure: FanControlError | None = None
    now = ""
    until = monotonic() + _KEEP_TRYING_S
    while monotonic() < until:
        try:
            if reload or _current(rpc).name == session.test_config.name:
                rpc.load_config(session.user_config)
                done = switched_to(rpc, session.user_config)
                now = (
                    f"The user's own config {session.user_config.name} is loaded again"
                )
            else:
                done = True
                now = "FanControl had left the test's config already"
        except FanControlError as error:
            failure, done = error, False
        if done:
            _logger.info(now)
            forget(state_file, session, startup)
            return
        if on_trouble is not None:
            _logger.warning("The fans are not back yet: %s", failure or "no switch")
            on_trouble()
            on_trouble = None
        sleep(1)
    _logger.warning(
        "The user's own config could not be loaded: %s", failure or "no switch"
    )
    raise FanControlError(
        "Your fans are still on the test settings and may be standing still. Start "
        f"FanControl now, or choose your config {session.user_config.name} there."
    ) from failure


def _current(rpc: Rpc) -> Path:
    """One that is still starting has none yet, and then takes up its last one, which
    is the test's."""
    current = rpc.current_config()
    if not current.name or current.is_dir():
        raise FanControlError("FanControl has not loaded a config yet.")
    return current


def forget(state_file: Path, session: Session, startup: Startup) -> None:
    """Remove what the test needed."""
    folder = session.test_config.parent
    if folder.parent == state_file.parent:
        with suppress(OSError):
            for file in [session.test_config, *folder.glob("*.sensor")]:
                file.unlink(missing_ok=True)
            folder.rmdir()
    try:
        startup.remove()
    except OSError:  # at the next sign-in it finds nothing to do and goes
        _logger.warning("the restore at sign-in could not be removed", exc_info=True)
    try:
        when_free(lambda: state_file.unlink(missing_ok=True))
    except OSError:  # whoever finds it sees that the fans are back, and tries again
        _logger.warning("%s could not be removed", state_file, exc_info=True)


def _same(one: Path, other: Path) -> bool:
    return os.path.normcase(one) == os.path.normcase(other)
