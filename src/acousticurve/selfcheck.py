"""Does this copy of the app work? Run on the packaged program, which can lack files."""

import json
import logging
import subprocess
import sys
import threading
from collections.abc import Callable
from importlib import import_module

import numpy as np

from .analysis import Recording, Step, analyse_fan, record
from .audio.devices import list_inputs
from .audio.hotplug import DeviceWatch
from .dsp.arrays import Floats

_logger = logging.getLogger(__name__)

_LIBRARIES = ("numpy", "scipy")
_WINDOWS_LIBRARIES = ("sounddevice", "wgpu", "clr")
"""Importing clr starts .NET, so nothing else in this process can choose which .NET."""

_SERVER_S = 60
"""The first start of a new package is slow, as Windows checks every file."""

_RATE = 48000
_SECONDS = 3
_PERCENTS = range(20, 101, 10)
_HUM_PERCENT = 60
_HUM_DB = 15.0


def self_check() -> int:
    """Print a line for each check, then OK. 0 if all is well, otherwise 1."""
    on_windows = sys.platform == "win32"
    names = _LIBRARIES + (_WINDOWS_LIBRARIES if on_windows else ())
    passed = [_check(name, lambda name=name: _import(name)) for name in names]
    if on_windows:
        passed.append(_check("window", _window))
        passed.append(_check("microphones", _microphones))
        passed.append(_check("new microphones", _new_microphones))
    passed.append(_check("analysis", _analysis))
    passed.append(_check("maximum temperatures", _maximums))
    passed.append(_check(".NET of FanControl", _dotnet))
    passed.append(_check("MCP server", _mcp_server))
    if not all(passed):
        return 1
    print("OK")
    return 0


def _check(name: str, check: Callable[[], str]) -> bool:
    try:
        print(f"{name}: {check()}")
    except Exception as error:  # whatever it is, the other checks still tell more
        print(f"Failed: {name}: {type(error).__name__}: {error}")
        _logger.exception("%s failed", name)
        return False
    return True


def _import(name: str) -> str:
    import_module(name)
    return "loaded"


def _window() -> str:
    from .ui.window import check_qml

    return check_qml()


def _microphones() -> str:
    return ", ".join(device.name for device in list_inputs()) or "none found"


def _new_microphones() -> str:
    watch = DeviceWatch(lambda changed: None)
    works = watch.works()
    watch.end()
    if not works:
        raise OSError("Windows does not tell when one is plugged in")
    return "noticed"


def _maximums() -> str:
    from .fancontrol.maximum import count_listed

    return f"{count_listed()} CPUs and GPUs"


def _dotnet() -> str:
    from .fancontrol.dotnet import DOTNET

    frameworks = json.loads(DOTNET.read_bytes())["runtimeOptions"]["frameworks"]
    return ", ".join(f"{one['name']} {one['version']}" for one in frameworks)


def _mcp_server() -> str:
    """As an assistant starts it, with the first message of one."""
    from .assistant.setup_text import server_command
    from .paths import where_data_is

    hello = (
        '{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {'
        '"protocolVersion": "2025-06-18", "capabilities": {}, '
        '"clientInfo": {"name": "self-check", "version": "1"}}}\n'
    )
    with subprocess.Popen(
        server_command(where_data_is()),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        # Windows cannot hand on what some terminals give a program for errors.
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as server:
        assert server.stdin is not None and server.stdout is not None
        # It ends by itself when nobody talks to it any more.
        overdue = threading.Timer(_SERVER_S, server.kill)
        overdue.start()
        try:
            server.stdin.write(hello.encode())
            server.stdin.flush()
            answer = server.stdout.readline()
            server.stdin.close()
            server.wait()
        finally:
            overdue.cancel()
    if not answer:
        raise ValueError("it did not answer")
    said = json.loads(answer)["result"]
    return f"{said['serverInfo']['name']} answers"


def _analysis() -> str:
    rng = np.random.default_rng(1)
    room = record(1e-3 * _noise(rng), _RATE)
    steps = [Step(p, p * 15.0, _fan(p, rng)) for p in _PERCENTS]
    bad = analyse_fan("Test fan", None, steps, room, room).bad
    found = [(b.low_percent, b.high_percent) for b in bad]
    if found != [(_HUM_PERCENT, _HUM_PERCENT)]:
        raise ValueError(f"expected a hum at {_HUM_PERCENT}%, found {found}")
    return f"hum found at {_HUM_PERCENT}%"


def _fan(percent: int, rng: np.random.Generator) -> Recording:
    """A nine-bladed fan with 1500 rpm at 100%, louder than its trend at one speed."""
    loudness = (percent / 100) ** 2.5
    blade_hz = percent * 15 / 60 * 9
    tone = 3e-3 * 10 ** (_HUM_DB * (percent == _HUM_PERCENT) / 20)
    t: Floats = np.arange(_SECONDS * _RATE) / _RATE
    fan: Floats = 2e-2 * _noise(rng) + tone * np.sin(2 * np.pi * blade_hz * t)
    return record(1e-3 * _noise(rng) + loudness * fan, _RATE)


def _noise(rng: np.random.Generator) -> Floats:
    """Noise that falls off towards high notes, like moving air."""
    spectrum = np.fft.rfft(rng.normal(size=_SECONDS * _RATE))
    freqs = np.fft.rfftfreq(_SECONDS * _RATE, 1 / _RATE)
    return np.fft.irfft(spectrum / np.sqrt(1 + freqs / 300), _SECONDS * _RATE)
