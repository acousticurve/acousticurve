"""What the window needs from outside. The demo gives it stand-ins."""

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..audio.devices import InputDevice
from ..dsp.arrays import Floats
from ..fancontrol.model import FanLink
from ..measure.model import Microphone, Progress, SoundTestPlan, SoundTestResult

type OnBlock = Callable[[Floats, bool], None]
"""Gets each block of samples and whether it clipped, on any thread."""

type RunSoundTest = Callable[
    [
        FanLink,
        LiveMicrophone,
        SoundTestPlan,
        Callable[[Progress], None],
        threading.Event,
    ],
    SoundTestResult,
]
"""Link, microphone, plan, on_progress, cancelled. Raises SoundTestError."""


class LiveMicrophone(Microphone, Protocol):
    """A running microphone. Its blocks keep coming while it records."""

    @property
    def rate(self) -> int: ...

    @property
    def error(self) -> str | None:
        """Set once the microphone goes away by itself."""
        ...

    def stop(self) -> None: ...


@dataclass(frozen=True)
class SavedResult:
    result: SoundTestResult
    path: Path


@dataclass(frozen=True)
class Services:
    """All but settings_path may be slow, and are called on worker threads.

    FanControl and the sound test share one thread, so their calls never overlap.
    So do the calls about microphones, and those about saved results.
    """

    list_microphones: Callable[[], list[InputDevice]]
    refresh_microphones: Callable[[], list[InputDevice]]
    """Called only while no microphone is open."""
    open_microphone: Callable[[InputDevice, OnBlock], LiveMicrophone]
    """Returns it running, or raises MicrophoneError."""
    connect: Callable[[], FanLink]
    """Raises FanControlError."""
    run_sound_test: RunSoundTest
    save_profile: Callable[[SoundTestResult, Path | None], Path]
    """Where it was saved before, or None for a new file. Returns where it is now."""
    load_latest: Callable[[], SavedResult | None]
    save_report: Callable[[Path, Path | None, Sequence[str]], None]
    """Where to, the file of the result, and what Results says. Raises OSError."""
    settings_path: Path
