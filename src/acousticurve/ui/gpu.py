"""The separate GPU: whether the PC has one, and whether the cooling test can watch it
and put it under load. Otherwise nobody can tell which fans it needs."""

from collections.abc import Callable
from queue import SimpleQueue
from typing import Literal

from ..curves.sensors import gpu_was_seen
from ..fancontrol.model import Temperature
from ..fancontrol.warmth import part_of, separate_gpus
from ..measure.cooling import GpuTrouble
from ..measure.cooling_model import CoolingResult
from ..units import format_temperature
from .cooling_results import is_whole
from .fans import Fans, Found
from .gpu_help import NOT_SEEN, STILL, GpuHelp, help_with
from .pages import GpuAnswer, Message, Option
from .services import GpuFound
from .worker import Action, Worker

type Missing = Literal[
    "", "looking", "answer", "source", "temperature", "sensor", "load"
]
"""What keeps a cooling test from starting. looking: nobody knows yet. answer: people
have to say whether there is one. sensor: the one that people named shows something
else."""
_FILE = "File/"
"""FanControl's own kind of sensor for a file. Nobody knows who still writes it."""

_ENDS_S = 0.1


class Gpu:
    """Belongs to the window's thread."""

    def __init__(
        self,
        look: Callable[[], GpuFound],
        fans: Fans,
        inbox: SimpleQueue[Action],
    ) -> None:
        self._look = look
        self._fans = fans
        # Its own thread: a graphics driver that hangs must not hold up the fans.
        self._worker = Worker("gpu", inbox)
        self._seen: GpuFound | None = None
        self._looking = False
        self.answer: bool | None = None
        """What people said. It only counts where Windows cannot tell."""
        self._last: Missing = ""
        """While FanControl is closed, as the steps have people restart it."""
        self._again = False
        """They have pressed "Check again"."""
        self._refused: Missing = ""
        """What a cooling test has found that could not be seen before it."""
        self._options: tuple[Option, ...] = ()
        """While FanControl is closed."""

    def look_once(self) -> None:
        if self._seen is None:
            self.look()

    def look_again(self) -> None:
        self._again = True
        self.look()

    def look(self) -> None:
        if self._looking:
            return
        self._looking = True
        self._refused = ""

        def looked(seen: GpuFound) -> None:
            self._looking = False
            self._seen = seen

        self._worker.submit(
            self._look, looked, lambda _: looked(GpuFound(None, runs_load=False))
        )

    def refused(self, trouble: GpuTrouble | None) -> None:
        """Why the test ended, if that was a separate GPU."""
        match trouble:
            case "not-listed" | "no-value":
                self._refused = "temperature"
            case "no-load":
                self._refused = "load"
            case "wrong-sensor":
                self._refused = "sensor"
            case _:
                # The test can go on, or its result says that it cannot.
                self._refused = ""

    def left(self) -> None:
        """People went to another page."""
        self._again = False

    def close(self) -> None:
        self._worker.finish(_ENDS_S)

    @property
    def separate(self) -> bool | None:
        """Whether the PC has one. None if nobody can tell."""
        if self._seen is not None and self._seen.separate is not None:
            return self._seen.separate
        return self.answer

    @property
    def is_known(self) -> bool:
        """The first look has ended, also if Windows could not tell."""
        return self._seen is not None

    @property
    def is_checking(self) -> bool:
        return self._looking or self._fans.is_connecting

    def missing(self) -> Missing:
        found = self._fans.found
        if found is not None:
            self._last = self._judge(found)
        return self._last

    def _judge(self, found: Found) -> Missing:
        if self._seen is None:
            return "looking"
        if self.separate is None:
            return "answer"
        if not self.separate:
            return ""
        if not separate_gpus(found.temperatures):
            off = any(f.about == "card-temperature" for f in found.findings)
            return "source" if off else "temperature"
        return self._refused if self._seen.runs_load else "load"

    def sensors(self) -> tuple[Option, ...]:
        """To say which one shows the GPU, where no source of FanControl does."""
        found = self._fans.found
        if found is not None:
            self._options = self._options_in(found)
        return self._options

    def _options_in(self, found: Found) -> tuple[Option, ...]:
        chosen = self._fans.gpu_sensor
        if not chosen and self.missing() not in ("source", "temperature"):
            return ()
        options = [
            self._option(t)
            for t in (*found.temperatures, *found.others)
            if t.identifier == chosen
            or not (part_of(t).known or t.identifier.startswith(_FILE))
        ]
        if chosen:
            options.append(Option("", "None of these", "", (), chosen=False))
        return tuple(options)

    def _option(self, temperature: Temperature) -> Option:
        now = self._fans.readings
        sensor = temperature.identifier
        celsius = None if now is None else now.temperatures.get(sensor)
        shown = format_temperature(celsius, fahrenheit=self._fans.fahrenheit)
        return Option(
            sensor,
            temperature.name,
            "",
            () if celsius is None else (f"Now {shown}",),
            chosen=sensor == self._fans.gpu_sensor,
        )

    def choose_sensor(self, sensor: str) -> bool:
        """False if there is nothing to change."""
        if sensor == self._fans.gpu_sensor or all(
            option.key != sensor for option in self.sensors()
        ):
            return False
        self._refused = ""
        self._fans.gpu_sensor = sensor
        self._fans.connect()
        return True

    def help(self) -> GpuHelp | None:
        """If there is something to put right outside the app."""
        return help_with(self.missing())

    def still_missing(self) -> Message | None:
        """After "Check again" has changed nothing."""
        if not self._again or self.is_checking:
            return None
        fact = STILL.get(self.missing())
        return None if fact is None else Message("problem", fact)

    def not_shown(self) -> str:
        """Why curves that need its temperature cannot be used now, or nothing."""
        missing = self.missing()
        return NOT_SEEN[missing] if missing in ("source", "temperature") else ""

    def gives_curves(self, result: CoolingResult) -> bool:
        """Whether curves can come from this test, perhaps once it is finished."""
        if result.has_gpu is False:
            # A GPU may have come later.
            return self.separate is not True
        if is_whole(result):
            return gpu_was_seen(result)
        return any("gpu" in loads for loads in result.plan.loads)

    def question(self) -> tuple[Message | None, GpuAnswer | Literal[""]]:
        """Only where Windows cannot tell."""
        if self._seen is None or self._seen.separate is not None:
            return None, ""
        if self.answer is None:
            text = (
                "Windows did not say. A separate GPU is a graphics card, or an NVIDIA "
                "or AMD chip of its own in a laptop. An integrated GPU is a part of "
                "the CPU."
            )
            fact = "Does your PC have a separate GPU?"
            return Message("unknown", fact, text), "ask"
        if self.answer:
            return Message("none", "Your PC has a separate GPU."), "yes"
        return Message("none", "Your PC has no separate GPU."), "no"
