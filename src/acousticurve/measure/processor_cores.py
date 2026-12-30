"""What Windows says of each core: its watts, and how busy its threads are.

FanControl has neither for every processor. Nobody needs to be an administrator.
"""

import re
from collections.abc import Callable, Mapping

from ..fancontrol.rpc import Sensor
from .processor_power import POWER, ReadCounters, connect

USE = r"\Processor Information(*)\% Processor Utility"
"""As Task Manager shows it: above 100 when a core runs faster than its base clock."""
_CORE = re.compile(r"RAPL_Package(\d+)_Core(\d+)_CORE", re.IGNORECASE)
_WHOLE = re.compile(r"RAPL_Package(\d+)_PKG", re.IGNORECASE)
_THREAD = re.compile(r"(\d+),(\d+)")
_MOST_W = 2000.0
_MOST_PERCENT = 1000.0


def power_sensors(milliwatts: Mapping[str, float]) -> list[Sensor]:
    """Without the RAM and other parts, as few PCs have them."""
    found: list[Sensor] = []
    for counter, value in milliwatts.items():
        watts = value / 1000 if 0 <= value / 1000 <= _MOST_W else None
        if match := _CORE.fullmatch(counter):
            package, core = match.groups()
            identifier = f"windows/cpu/{package}/core/{core}/power"
            found.append(
                Sensor(identifier, "Power", f"CPU core {core}", "Windows", watts)
            )
        elif match := _WHOLE.fullmatch(counter):
            identifier = f"windows/cpu/{match[1]}/power"
            found.append(Sensor(identifier, "Power", "CPU", "Windows", watts))
    return found


def use_sensors(percent: Mapping[str, float]) -> list[Sensor]:
    """One for each thread. Windows counts them in groups of up to 64."""
    found: list[Sensor] = []
    for counter, value in percent.items():
        if match := _THREAD.fullmatch(counter):
            group, thread = match.groups()
            identifier = f"windows/cpu/{group}/thread/{thread}/load"
            known = value if 0 <= value <= _MOST_PERCENT else None
            found.append(
                Sensor(
                    identifier, "UsagePercent", f"CPU thread {thread}", "Windows", known
                )
            )
    return found


type _Make = Callable[[Mapping[str, float]], list[Sensor]]


class ProcessorCores:
    """Asks Windows only when somebody looks. From one thread."""

    def __init__(self, connect: Callable[[str], ReadCounters] = connect) -> None:
        self._counters: list[tuple[ReadCounters, _Make]] = []
        for counter, make in ((POWER, power_sensors), (USE, use_sensors)):
            try:
                self._counters.append((connect(counter), make))
            except OSError:  # an older Windows, or a processor without them
                continue

    def sensors(self) -> list[Sensor]:
        """Averages since the last look, without those that Windows does not have."""
        found: list[Sensor] = []
        for read, make in self._counters:
            try:
                found += make(read())
            except OSError:  # the first look has nothing to compare with
                continue
        return found
