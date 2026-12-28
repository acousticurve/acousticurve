from pathlib import Path

import pytest

from acousticurve.fancontrol import dotnet
from acousticurve.fancontrol.link import connect
from acousticurve.fancontrol.model import WrongFanControlError

LIBRARIES = (
    "Google.Protobuf.dll",
    "Grpc.Core.Api.dll",
    "GrpcDotNetNamedPipes.dll",
    "FanControl.IPC.dll",
)


def install(folder: Path, *names: str) -> None:
    for name in names:
        (folder / name).touch()


def test_no_fancontrol(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dotnet, "fancontrol_folder", lambda: tmp_path)
    with pytest.raises(WrongFanControlError, match="not found"):
        connect(tmp_path)


def test_old_version(tmp_path: Path) -> None:
    install(tmp_path, "FanControl.exe", "FanControl.runtimeconfig.json")
    with pytest.raises(WrongFanControlError, match="too old"):
        dotnet.check_edition(tmp_path)


def test_other_edition(tmp_path: Path) -> None:
    install(tmp_path, "FanControl.exe", *LIBRARIES)
    with pytest.raises(WrongFanControlError, match=r"\.NET 10 edition"):
        dotnet.check_edition(tmp_path)
    install(tmp_path, "FanControl.runtimeconfig.json")
    dotnet.check_edition(tmp_path)
