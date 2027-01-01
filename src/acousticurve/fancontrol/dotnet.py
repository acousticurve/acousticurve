"""FanControl's own connection, through the .NET libraries in its folder.

This is the only module that needs .NET.
"""

import logging
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING

from .find import fancontrol_folder
from .model import FanControlError, NoAnswerError, WrongFanControlError
from .noted import noted_config
from .rpc import Rpc, Sensor

if TYPE_CHECKING:
    from Grpc.Core import CallOptions

_LIBRARIES = (
    "Google.Protobuf.dll",
    "Grpc.Core.Api.dll",
    "GrpcDotNetNamedPipes.dll",
    "FanControl.IPC.dll",
)
_SETTINGS = "FanControl.runtimeconfig.json"
_ANSWER_S = 3.0

_logger = logging.getLogger(__name__)

_LOAD_S = 15.0


def connect_rpc() -> Rpc:
    folder = fancontrol_folder()
    check_edition(folder)
    _load_libraries(folder)
    rpc = _DotNetRpc(folder)
    rpc.check()
    return rpc


def check_edition(folder: Path) -> None:
    if not (folder / "FanControl.exe").exists():
        raise WrongFanControlError(
            "FanControl was not found. Install it if you haven't "
            "already, start it, then try again."
        )
    if not all((folder / library).exists() for library in _LIBRARIES):
        raise _too_old()
    if not (folder / _SETTINGS).exists():
        raise WrongFanControlError(
            "This is the .NET Framework edition of FanControl, which "
            "AcoustiCurve does not support. Install the .NET 10 edition "
            "and try again."
        )


def _load_libraries(folder: Path) -> None:
    try:
        import pythonnet

        pythonnet.load("coreclr", runtime_config=str(folder / _SETTINGS))
        import clr

        for library in _LIBRARIES:
            clr.AddReference(str(folder / library))
    except Exception as error:  # .NET has its own kinds, unknown until it is loaded
        _logger.exception("FanControl's libraries could not be loaded")
        raise WrongFanControlError(
            "Could not connect to FanControl. Update FanControl, restart "
            "AcoustiCurve and try again."
        ) from error


def _too_old() -> WrongFanControlError:
    return WrongFanControlError(
        "Your version of FanControl is too old for AcoustiCurve. "
        "Update it and try again."
    )


class _DotNetRpc:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        try:
            from FanControl.IPC import IPCFactory

            self._control = IPCFactory.GetFanControlClient()
            self._sensors = IPCFactory.GetSensorClient()
        except (ImportError, AttributeError) as error:
            raise _too_old() from error

    def check(self) -> None:
        """Raise unless a running FanControl answers."""
        from clr import ProcessInfoRequest

        reply = _ask(
            lambda how: self._control.GetProcessInfo(ProcessInfoRequest(), how)
        )
        # Only for the log, so a FanControl that does not say it is fine.
        version: object = getattr(reply, "Version", "of an unknown version")
        _logger.info("Connected to FanControl %s", version)

    def sensors(self) -> list[Sensor]:
        from clr import GetAllSensorsRequest

        reply = _ask(
            lambda how: self._sensors.GetAllSensors(GetAllSensorsRequest(), how)
        )
        return [
            Sensor(
                s.Identifier,
                str(s.Type),
                s.Name,
                s.Origin,
                s.Value.Value if s.Value is not None and s.Value.HasValue else None,
            )
            for s in reply.Sensors
        ]

    def values(self, identifiers: Iterable[str]) -> dict[str, float | None]:
        from clr import ReadSensorValuesRequest

        request = ReadSensorValuesRequest()
        wanted = list(identifiers)
        for identifier in wanted:
            request.Ids.Add(identifier)
        reply = _ask(lambda how: self._sensors.ReadSensorValues(request, how))
        known = {
            entry.Key: entry.Value.Value
            for entry in reply.Values
            if entry.Value.HasValue
        }
        return {i: known.get(i) for i in wanted}

    def current_config(self) -> Path:
        from clr import ListAvailableConfigsRequest

        reply = _ask(
            lambda how: self._control.ListAvailableConfigs(
                ListAvailableConfigsRequest(), how
            )
        )
        return Path(reply.ConfigFolder, reply.CurrentConfig)

    def remembered_config(self) -> Path | None:
        return noted_config(self._folder)

    def load_config(self, path: Path) -> None:
        from clr import LoadConfigRequest

        request = LoadConfigRequest()
        request.Path = str(path)
        reply = _ask(lambda how: self._control.LoadConfig(request, how), _LOAD_S)
        if str(reply.Status) != "Ok":
            raise FanControlError(f"FanControl did not accept the config {path.name}.")


def _ask[T](call: Callable[[CallOptions], T], seconds: float = _ANSWER_S) -> T:
    import System
    from Grpc.Core import CallOptions, RpcException, StatusCode

    try:
        return call(CallOptions(None, System.DateTime.UtcNow.AddSeconds(seconds)))
    except AttributeError as error:
        raise _too_old() from error
    except System.Exception as error:
        if (
            isinstance(error, RpcException)
            and error.StatusCode == StatusCode.Unimplemented
        ):
            raise _too_old() from error
        raise NoAnswerError(
            "FanControl is not responding. Start it if it is closed, then try again."
        ) from error
