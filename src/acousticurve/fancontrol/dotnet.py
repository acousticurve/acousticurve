"""FanControl's own connection, through the .NET libraries in its folder.

This is the only module that needs .NET.
"""

import json
import logging
from collections.abc import Callable, Iterable
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from .config import objects, section, text
from .find import fancontrol_folder
from .genuine import FANCONTROL, GOOGLE, NotGenuineError, read_known, read_signed
from .model import FanControlError, NoAnswerError, WrongFanControlError
from .noted import noted_config
from .rpc import Rpc, Sensor

if TYPE_CHECKING:
    from Grpc.Core import CallOptions

_PROGRAM = "FanControl.exe"
_LIBRARIES: dict[str, Callable[[Path], bytes]] = {
    "Google.Protobuf.dll": partial(read_signed, signer=GOOGLE),
    "Grpc.Core.Api.dll": partial(read_signed, signer=GOOGLE),
    # Nobody signs this one. It is lib/net8.0 of version 3.1.0 on nuget.org, and the
    # same in every .NET 10 edition from V248 to V291.
    "GrpcDotNetNamedPipes.dll": partial(
        read_known,
        sha256="6e52773a19c16dc5860ce9600ead3f869b7ca9b841d706c7ffe64b0b7857d90e",
    ),
    "FanControl.IPC.dll": partial(read_signed, signer=FANCONTROL),
}
"""How each is read and checked. Each comes after those that it needs."""
_SETTINGS = "FanControl.runtimeconfig.json"
_FRAMEWORKS = ("Microsoft.NETCore.App", "Microsoft.WindowsDesktop.App")
_loaded: set[str] = set()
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
    """Only what was checked, and not by its path: .NET would look beside it for more,
    and the file could be another one by then."""
    try:
        read_signed(folder / _PROGRAM, FANCONTROL)
        checked = {
            library: read(folder / library)
            for library, read in _LIBRARIES.items()
            if library not in _loaded
        }
    except (NotGenuineError, OSError) as error:
        _logger.warning("FanControl in %s was not used: %s", folder, error)
        raise WrongFanControlError(
            "AcoustiCurve could not verify that this is the original FanControl, so it "
            "did not connect to it. Get the newest versions of FanControl and "
            "AcoustiCurve from their official pages, then try again."
        ) from error
    try:
        _start_dotnet(folder / _SETTINGS)
        import clr
        from System import Array, Byte
        from System.IO import MemoryStream
        from System.Runtime.Loader import AssemblyLoadContext

        for library, content in checked.items():
            stream = MemoryStream(Array[Byte](content))
            AssemblyLoadContext.Default.LoadFromStream(stream)
            clr.AddReference(Path(library).stem)  # it is there, so no file is read
            _loaded.add(library)
    except Exception as error:  # .NET has its own kinds, unknown until it is loaded
        _logger.exception("FanControl's libraries could not be loaded")
        raise WrongFanControlError(
            "Could not connect to FanControl. Update FanControl, restart "
            "AcoustiCurve and try again."
        ) from error


def _start_dotnet(settings: Path) -> None:
    import pythonnet

    with TemporaryDirectory() as folder:
        ours = Path(folder, "acousticurve.runtimeconfig.json")
        ours.write_text(json.dumps(runtime_settings(settings)), encoding="utf-8")
        pythonnet.load("coreclr", runtime_config=str(ours))


def runtime_settings(settings: Path) -> dict[str, object]:
    """Only which .NET FanControl needs. Nobody signs this file, and it could also name
    code that .NET runs at its start."""
    options = section(json.loads(settings.read_bytes()), "runtimeOptions")
    frameworks = [
        {"name": text(one, "name"), "version": text(one, "version")}
        for one in objects(options.get("frameworks"))
        if text(one, "name") in _FRAMEWORKS
    ]
    return {"runtimeOptions": {"rollForward": "LatestMinor", "frameworks": frameworks}}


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
