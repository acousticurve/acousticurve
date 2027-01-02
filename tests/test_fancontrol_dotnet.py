import logging
import sys
from pathlib import Path
from types import SimpleNamespace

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


def test_the_log_has_each_version_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """While the window waits for the user's config, it connects every few seconds."""
    ipc = SimpleNamespace(
        IPCFactory=SimpleNamespace(
            GetFanControlClient=lambda: None, GetSensorClient=lambda: None
        )
    )
    monkeypatch.setitem(sys.modules, "FanControl", SimpleNamespace(IPC=ipc))
    monkeypatch.setitem(sys.modules, "FanControl.IPC", ipc)
    clr = SimpleNamespace(ProcessInfoRequest=lambda: None)
    monkeypatch.setitem(sys.modules, "clr", clr)
    monkeypatch.setattr(dotnet._DotNetRpc, "_logged", None)
    caplog.set_level(logging.INFO)
    for version in ("290", "290", "291", "291"):
        reply = SimpleNamespace(Version=version)

        def answer(_: object, reply: object = reply) -> object:
            return reply

        monkeypatch.setattr(dotnet, "_ask", answer)
        dotnet._DotNetRpc(tmp_path).check()
    connected = [m for m in caplog.messages if m.startswith("Connected")]
    assert connected == [f"Connected to FanControl {v}" for v in ("290", "291")]
