import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator

import pytest

from acousticurve.measure import power, system
from acousticurve.measure.power import NvidiaPower

LINES = """
import time
for line in {lines}:
    print(line, flush=True)
time.sleep(20)
"""


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def meter(clock: Clock) -> Iterator[NvidiaPower]:
    meter = NvidiaPower(clock)
    yield meter
    meter.stop()


def shows(monkeypatch: pytest.MonkeyPatch, *lines: str) -> None:
    command = [sys.executable, "-c", LINES.format(lines=lines)]
    monkeypatch.setattr(power, "_command", lambda: command)


def wait_for(condition: Callable[[], bool]) -> None:
    until = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < until
        time.sleep(0.02)


def test_latest_value_until_it_is_ten_seconds_old(
    monkeypatch: pytest.MonkeyPatch, clock: Clock, meter: NvidiaPower
) -> None:
    shows(
        monkeypatch,
        "39.17, 40, 0, 2",
        "[N/A], 41, [N/A], [Not Supported]",
        "346.07, 63.5, 48, 99",
    )
    meter.start()
    wait_for(lambda: meter.watts() == 346.07)
    clock.now += 10
    assert meter.watts() == 346.07
    assert meter.temperature_c() == 63.5
    assert meter.fan_percent() == 48
    assert meter.load_percent() == 99
    clock.now += 0.1
    assert meter.watts() is meter.temperature_c() is None
    assert meter.fan_percent() is meter.load_percent() is None


def test_a_card_that_does_not_measure_everything(
    monkeypatch: pytest.MonkeyPatch, meter: NvidiaPower
) -> None:
    shows(monkeypatch, "Unable to determine", "[N/A], 41, [N/A], 7")
    meter.start()
    wait_for(lambda: meter.temperature_c() == 41)
    assert meter.load_percent() == 7
    assert meter.watts() is meter.fan_percent() is None


def test_nothing_before_the_first_value(
    monkeypatch: pytest.MonkeyPatch, meter: NvidiaPower
) -> None:
    shows(monkeypatch)
    start = time.monotonic()
    meter.start()
    assert meter.watts() is None
    meter.stop()
    meter.stop()
    assert time.monotonic() - start < 2


def test_no_nvidia_card(monkeypatch: pytest.MonkeyPatch, meter: NvidiaPower) -> None:
    where: dict[str, str] = {}
    monkeypatch.setattr(shutil, "which", where.get)
    meter.start()
    assert meter.watts() is None

    def missing(command: list[str], **options: object) -> None:
        raise FileNotFoundError

    where["nvidia-smi"] = "nvidia-smi"
    monkeypatch.setattr(subprocess, "Popen", missing)
    meter.start()
    assert meter.watts() is None


def test_one_query_that_keeps_running(monkeypatch: pytest.MonkeyPatch) -> None:
    where = {"nvidia-smi": "C:/nvidia-smi.exe"}
    monkeypatch.setattr(shutil, "which", where.get)
    assert power._command() == [
        "C:/nvidia-smi.exe",
        "--id=0",
        "--query-gpu=power.draw,temperature.gpu,fan.speed,utilization.gpu",
        "--format=csv,noheader,nounits",
        "-lms",
        "2000",
    ]


@pytest.mark.skipif(sys.platform != "win32", reason="uses Windows' job objects")
def test_the_query_ends_with_the_app() -> None:
    app = """
import subprocess, sys
from acousticurve.measure import system
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
system.end_with_app(child.pid)
print(child.pid, flush=True)
sys.stdin.read()
"""
    process = subprocess.Popen(
        [sys.executable, "-c", app], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    assert process.stdin is not None and process.stdout is not None
    ended = system.process_watch(int(process.stdout.readline()))
    assert not ended()
    process.kill()
    process.wait()
    process.stdin.close()
    process.stdout.close()
    wait_for(ended)
