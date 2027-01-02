"""The few calls FanControl's own connection has to offer."""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Sensor:
    identifier: str
    kind: str
    """FanControl's word for it, such as "Control", "Rpm" or "Temperature"."""
    name: str
    """The hardware's own name, not the one the user gave it."""
    origin: str
    value: float | None


class Rpc(Protocol):
    """Every method raises FanControlError when FanControl does not answer."""

    def sensors(self) -> list[Sensor]:
        """Everything FanControl knows, also what is hidden in its window."""
        ...

    def values(self, identifiers: Iterable[str]) -> dict[str, float | None]: ...

    def current_config(self) -> Path: ...

    def remembered_config(self) -> Path | None:
        """The one that FanControl starts with next time. It can differ from the current
        one. None if nobody can tell. Raises FanControlError also if nobody can now."""
        ...

    def config_folder(self) -> Path:
        """FanControl's own folder for configs. People can choose another one."""
        ...

    def load_config(self, path: Path) -> None: ...
