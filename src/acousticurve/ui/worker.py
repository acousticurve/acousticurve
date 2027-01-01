"""A thread for slow work, whose results come back to the window's own thread."""

import logging
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from queue import SimpleQueue

from ..audio.capture import MicrophoneError
from ..curves.plan import CurveError
from ..fancontrol.model import FanControlError
from ..measure.cooling import CoolingTestError
from ..measure.model import SoundTestError
from ..sensors.store import SensorFileError
from ..updates import UpdateError

type Action = Callable[[], None]

_logger = logging.getLogger(__name__)
_FOR_THE_USER = (
    CoolingTestError,
    CurveError,
    FanControlError,
    MicrophoneError,
    SensorFileError,
    SoundTestError,
    UpdateError,
    OSError,
)
"""Their texts can be shown as they are."""


@contextmanager
def in_words() -> Generator[None]:
    """What is wrong with a file, for people."""
    try:
        yield
    except FileNotFoundError as error:
        name = Path(error.filename or "").name
        raise OSError(f"{name or 'The file'} is not there any more.") from error
    except ValueError as error:
        raise OSError(f"{error}") from error


class Worker:
    """Does one job after another. The inbox gets what is to follow each of them."""

    def __init__(self, name: str, inbox: SimpleQueue[Action]) -> None:
        self._inbox = inbox
        self._jobs: SimpleQueue[Action | None] = SimpleQueue()
        # A daemon, so that a hanging driver cannot keep the program alive.
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()

    def submit[T](
        self,
        work: Callable[[], T],
        done: Callable[[T], None],
        failed: Callable[[str], None],
    ) -> None:
        def job() -> None:
            try:
                result = work()
            except _FOR_THE_USER as error:
                self._fail(failed, str(error))
            except Exception as error:
                _logger.exception("unexpected failure")
                self._fail(failed, f"Something went wrong: {error}")
            else:
                self._inbox.put(lambda: done(result))

        self._jobs.put(job)

    def finish(self, timeout: float | None) -> None:
        """Wait for the jobs given so far; None waits as long as it takes."""
        self._jobs.put(None)
        self._thread.join(timeout)

    def _fail(self, failed: Callable[[str], None], text: str) -> None:
        self._inbox.put(lambda: failed(text))

    def _run(self) -> None:
        while (job := self._jobs.get()) is not None:
            job()
