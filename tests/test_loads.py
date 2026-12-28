import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator

import pytest
from fake_wgpu import FakeGraphics, FakeWgpu

from acousticurve.measure import graphics_load, loads, system
from acousticurve.measure.cooling_model import Load
from acousticurve.measure.loads import ProcessLoads, load_main

ENTRY = """
import sys
from acousticurve.measure.loads import load_main
sys.exit(load_main(sys.argv[1:]))
"""


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch) -> None:
    """Loads that this computer hardly notices."""
    monkeypatch.setenv("PYTHON_CPU_COUNT", "1")
    monkeypatch.setattr(system, "free_memory", lambda: 64 * 2**20)
    monkeypatch.setattr(os, "process_cpu_count", lambda: 1)


@pytest.fixture
def runner(small: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[ProcessLoads]:
    def command(load: Load, seconds: float) -> list[str]:
        return [sys.executable, "-c", ENTRY, load, str(seconds), str(os.getpid())]

    monkeypatch.setattr(loads, "_command", command)
    runner = ProcessLoads()
    yield runner
    runner.stop()


def wait_until_over(runner: ProcessLoads, seconds: float) -> float:
    start = time.monotonic()
    while runner.running() and time.monotonic() - start < seconds:
        time.sleep(0.05)
    return time.monotonic() - start


def test_a_load_ends_at_its_deadline(runner: ProcessLoads) -> None:
    runner.start(["cpu"], 0.5)
    assert runner.running()
    assert wait_until_over(runner, 20) < 20


def test_a_load_can_be_stopped(runner: ProcessLoads) -> None:
    runner.start(["cpu"], 3)
    assert runner.running()
    runner.stop()
    assert not runner.running()
    runner.stop()


def test_nothing_runs_before_the_start() -> None:
    runner = ProcessLoads()
    assert not runner.running()
    runner.stop()


def test_one_dead_load_is_noticed(
    runner: ProcessLoads, monkeypatch: pytest.MonkeyPatch
) -> None:
    def command(load: Load, seconds: float) -> list[str]:
        nap = 30 if load == "cpu" else 0
        return [sys.executable, "-c", f"import time; time.sleep({nap})"]

    monkeypatch.setattr(loads, "_command", command)
    runner.start(["cpu", "ram"], 30)
    assert wait_until_over(runner, 20) < 20


def test_the_first_load_does_not_stay_when_the_second_fails(
    runner: ProcessLoads, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[subprocess.Popen[bytes]] = []
    popen = subprocess.Popen

    def start(command: list[str], **options: object) -> subprocess.Popen[bytes]:
        if started:
            raise OSError("no more processes")
        started.append(popen([sys.executable, "-c", "import time; time.sleep(30)"]))
        return started[0]

    monkeypatch.setattr(subprocess, "Popen", start)
    with pytest.raises(OSError, match="no more"):
        runner.start(["cpu", "ram"], 30)
    assert started[0].poll() is not None


def test_a_process_that_does_not_end_is_not_waited_for(
    runner: ProcessLoads, monkeypatch: pytest.MonkeyPatch
) -> None:
    def ignored(process: subprocess.Popen[bytes]) -> None: ...

    monkeypatch.setattr(loads, "_LONGEST_END_S", 0.1)
    runner.start(["cpu"], 2)
    stuck = runner._processes[0]
    with monkeypatch.context() as patch:
        patch.setattr(subprocess.Popen, "kill", ignored)
        start = time.monotonic()
        runner.stop()
        assert time.monotonic() - start < 1
        assert not runner.running()
    stuck.kill()
    stuck.wait()


def test_command_of_the_packaged_app(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "executable", "app.exe")
    tail = ["--load", "gpu", "90.0", str(os.getpid())]
    assert loads._command("gpu", 90.0) == ["app.exe", "-m", "acousticurve", *tail]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert loads._command("gpu", 90.0) == ["app.exe", *tail]


@pytest.mark.parametrize("load", ["cpu", "ram"])
def test_a_load_ends_when_the_app_is_gone(small: None, load: str) -> None:
    app = subprocess.Popen([sys.executable, "-c", ""])
    app.wait()
    start = time.monotonic()
    assert load_main([load, "3", str(app.pid)]) == 0
    assert time.monotonic() - start < 2


@pytest.mark.parametrize(
    "argv", [[], ["cpu"], ["disk", "1", "1"], ["cpu", "long", "1"], ["cpu", "1", "me"]]
)
def test_wrong_arguments_are_refused(argv: list[str]) -> None:
    assert load_main(argv) == 2


def test_most_threads_are_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "process_cpu_count", lambda: 24)
    assert (loads.cpu_threads(), loads.ram_threads()) == (22, 8)
    monkeypatch.setattr(os, "process_cpu_count", lambda: 2)
    assert (loads.cpu_threads(), loads.ram_threads()) == (1, 1)


@pytest.mark.parametrize(("free_gb", "used_gb"), [(64, 4), (8, 4), (3, 1.5)])
def test_memory_load_leaves_half_of_what_is_free(
    monkeypatch: pytest.MonkeyPatch, free_gb: float, used_gb: float
) -> None:
    monkeypatch.setattr(system, "free_memory", lambda: int(free_gb * 2**30))
    assert loads.ram_bytes() == used_gb * 2**30


def test_free_memory_and_processes_are_seen() -> None:
    assert 2**20 < system.free_memory() < 2**50
    assert not system.process_watch(os.getpid())()


@pytest.mark.parametrize(
    ("module", "found"),
    [
        (FakeWgpu(FakeGraphics()), True),
        (FakeWgpu(FakeGraphics(software=True)), False),
        (FakeWgpu(None), False),
        (None, False),
    ],
)
def test_graphics_load_needs_a_graphics_card(
    monkeypatch: pytest.MonkeyPatch, module: FakeWgpu | None, found: bool
) -> None:
    monkeypatch.setitem(sys.modules, "wgpu", module)
    assert ("gpu" in ProcessLoads().available()) is found


def test_graphics_work_grows_until_each_piece_takes_long_enough(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    card = FakeGraphics(row_s=0.001)
    monkeypatch.setitem(sys.modules, "wgpu", FakeWgpu(card))
    over = threading.Event()
    timer = threading.Timer(2.5, over.set)
    timer.start()
    graphics_load.run(over)
    timer.join()
    assert card.rows[0] == 1
    # Long enough to keep the card busy, short enough for the desktop to stay smooth.
    assert card.rows[-1] in (8, 16)


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_broken_graphics_load_ends_the_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "wgpu", FakeWgpu(FakeGraphics(breaks_after=3)))
    start = time.monotonic()
    assert load_main(["gpu", "3", str(os.getpid())]) == 1
    assert time.monotonic() - start < 2
