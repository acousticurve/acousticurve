"""Lets somebody else have what the app reads from FanControl, without asking twice."""

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Protocol

from .config import objects, section, text
from .rpc import Rpc, Sensor

_NAMED = ("Controls", "FanSensors", "TemperatureSensors")


class Listener(Protocol):
    """Called on any thread. It neither waits nor raises."""

    @property
    def on(self) -> bool:
        """Whether it wants all sensors about once a second."""
        ...

    def hear(self, sensors: Sequence[Sensor]) -> None: ...

    def name(self, names: Mapping[str, str]) -> None:
        """What people call their sensors, by identifier."""
        ...


class ListenedRpc:
    """An Rpc whose sensors a listener gets too."""

    def __init__(self, rpc: Rpc, listener: Listener) -> None:
        self._rpc = rpc
        self._listener = listener

    def sensors(self) -> list[Sensor]:
        found = self._rpc.sensors()
        self._listener.hear(found)
        return found

    def values(self, identifiers: Iterable[str]) -> dict[str, float | None]:
        return self._rpc.values(identifiers)

    def current_config(self) -> Path:
        return self._rpc.current_config()

    def remembered_config(self) -> Path | None:
        return self._rpc.remembered_config()

    def config_folder(self) -> Path:
        return self._rpc.config_folder()

    def load_config(self, path: Path) -> None:
        self._rpc.load_config(path)


def own_names(config: Mapping[str, object]) -> dict[str, str]:
    """Of the sensors that people have named in FanControl."""
    inner = section(config, "FanControl")
    return {
        identifier: name
        for kind in _NAMED
        for entry in objects(inner.get(kind))
        if (identifier := text(entry, "Identifier"))
        and (name := text(entry, "NickName"))
    }
