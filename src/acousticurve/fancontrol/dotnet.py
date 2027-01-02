"""FanControl's own connection, through the .NET libraries in its folder.

This is the only module that needs .NET.
"""

import logging
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from .find import fancontrol_folder
from .genuine import (
    FANCONTROL,
    GOOGLE,
    NotGenuineError,
    UnknownFileError,
    file_version,
    read_known,
    read_signed,
)
from .model import (
    FanControlError,
    NewerFanControlError,
    NoAnswerError,
    WrongFanControlError,
)
from .noted import noted_config, own_folder
from .rpc import Rpc, Sensor

if TYPE_CHECKING:
    from Grpc.Core import CallOptions

OLDEST = 273
"""The first version whose library is signed."""
NAMED_PIPES_SHA256 = "6e52773a19c16dc5860ce9600ead3f869b7ca9b841d706c7ffe64b0b7857d90e"
"""Of lib/net8.0 in version 3.1.0 on nuget.org. Nobody signs this library, and it is the
same file in every .NET 10 edition from V248 to V291."""
DOTNET = Path(__file__).with_name("dotnet.runtimeconfig.json")
"""Which .NET FanControl needs. It has such a file too, but nobody signs that one, and
it could also name code that .NET runs at its start."""
_PROGRAM = "FanControl.exe"
_NAMED_PIPES = "GrpcDotNetNamedPipes.dll"
_LIBRARIES = {
    "Google.Protobuf.dll": GOOGLE,
    "Grpc.Core.Api.dll": GOOGLE,
    _NAMED_PIPES: None,
    "FanControl.IPC.dll": FANCONTROL,
}
"""Who signs each. Each comes after those that it needs."""
_SETTINGS = "FanControl.runtimeconfig.json"
_loaded: set[str] = set()
_ANSWER_S = 3.0

_logger = logging.getLogger(__name__)

_LOAD_S = 15.0


def connect_rpc() -> Rpc:
    folder = fancontrol_folder()
    # Once they are loaded, nothing of a FanControl that was updated since runs here.
    if not _loaded.issuperset(_LIBRARIES):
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
    version = file_version(folder / _PROGRAM)
    is_whole = all((folder / library).exists() for library in _LIBRARIES)
    if not is_whole and version is None:
        raise _too_old()
    if not (folder / _SETTINGS).exists():
        raise WrongFanControlError(
            "This is the .NET Framework edition of FanControl, which "
            "AcoustiCurve does not support. Install the .NET 10 edition "
            "and try again."
        )
    if version is not None and version < OLDEST:
        raise WrongFanControlError(
            f"Your version of FanControl is too old for AcoustiCurve. You have "
            f"V{version}. Update to V{OLDEST} or newer and try again."
        )
    if not is_whole:
        raise _too_new()


def checked_libraries(folder: Path) -> dict[str, bytes]:
    """What is in them, if all are those of the original FanControl."""
    try:
        read_signed(folder / _PROGRAM, FANCONTROL)
        signed = {
            library: read_signed(folder / library, signer)
            for library, signer in _LIBRARIES.items()
            if signer is not None
        }
        # Last, so that only the original FanControl can be one that is too new.
        pipes = read_known(folder / _NAMED_PIPES, NAMED_PIPES_SHA256)
        return {library: signed.get(library, pipes) for library in _LIBRARIES}
    except UnknownFileError as error:
        _logger.warning("FanControl in %s was not used: %s", folder, error)
        raise _too_new() from error
    except (NotGenuineError, OSError) as error:
        _logger.warning("FanControl in %s was not used: %s", folder, error)
        raise WrongFanControlError(
            "AcoustiCurve could not verify that this is the original FanControl, so it "
            "did not connect to it. Install FanControl again from its GitHub page, "
            "then try again."
        ) from error


def _load_libraries(folder: Path) -> None:
    """Only what was checked, and not by its path: .NET would look beside it for more,
    and the file could be another one by then."""
    checked = checked_libraries(folder)
    try:
        import pythonnet

        pythonnet.load("coreclr", runtime_config=str(DOTNET))
        import clr
        from System import Array, Byte
        from System.IO import MemoryStream
        from System.Runtime.Loader import AssemblyLoadContext

        for library, content in checked.items():
            if library in _loaded:
                continue
            stream = MemoryStream(Array[Byte](content))
            AssemblyLoadContext.Default.LoadFromStream(stream)
            clr.AddReference(Path(library).stem)  # it is there, so no file is read
            _loaded.add(library)
    except Exception as error:  # .NET has its own kinds, unknown until it is loaded
        _logger.exception("FanControl's libraries could not be loaded")
        raise WrongFanControlError(
            "Could not connect to FanControl. Get the newest versions of FanControl "
            "and AcoustiCurve, restart AcoustiCurve and try again."
        ) from error


def _too_old() -> WrongFanControlError:
    return WrongFanControlError(
        "Your version of FanControl is too old for AcoustiCurve. "
        "Update it and try again."
    )


def _too_new() -> NewerFanControlError:
    return NewerFanControlError(
        "AcoustiCurve does not know this version of FanControl yet. Get the newest "
        "version of AcoustiCurve, then try again."
    )


class _DotNetRpc:
    _logged: ClassVar[object] = None
    """The version. Some connect every few seconds, and would fill the log with it."""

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
        if version != _DotNetRpc._logged:
            _DotNetRpc._logged = version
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

    def config_folder(self) -> Path:
        return own_folder(self._folder)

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
