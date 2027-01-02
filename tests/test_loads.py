import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from typing import override

import fake_wgpu
import pytest
from fake_wgpu import FakeClock, FakeGraphics, FakeInfo, FakeWgpu

from acousticurve.fancontrol.restore import beat, state_path
from acousticurve.measure import graphics_load, load_pace, loads, system
from acousticurve.measure.cooling_model import Load
from acousticurve.measure.load_pace import Pace
from acousticurve.measure.loads import LoadStuckError, ProcessLoads, load_main


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch) -> None:
    """Loads that this computer hardly notices."""
    monkeypatch.setenv("PYTHON_CPU_COUNT", "1")
    monkeypatch.setattr(system, "free_memory", lambda: 64 * 2**20)
    monkeypatch.setattr(os, "process_cpu_count", lambda: 1)


@pytest.fixture
def runner(small: None, tmp_path: Path) -> Iterator[ProcessLoads]:
    runner = ProcessLoads(tmp_path)
    yield runner
    runner.stop()


def wait_until_over(runner: ProcessLoads, seconds: float) -> float:
    start = time.monotonic()
    while runner.running() and time.monotonic() - start < seconds:
        time.sleep(0.05)
    return time.monotonic() - start


def test_a_load_ends_at_its_deadline(runner: ProcessLoads) -> None:
    runner.start({"cpu": 1}, 0.5)
    assert runner.running()
    assert wait_until_over(runner, 20) < 20


def test_a_load_can_be_stopped(runner: ProcessLoads) -> None:
    runner.start({"cpu": 1}, 3)
    assert runner.running()
    runner.stop()
    assert not runner.running()
    runner.stop()


def test_nothing_runs_before_the_start(tmp_path: Path) -> None:
    runner = ProcessLoads(tmp_path)
    assert not runner.running()
    runner.stop()


def test_one_dead_load_is_noticed(
    runner: ProcessLoads, monkeypatch: pytest.MonkeyPatch
) -> None:
    def command(
        load: Load, seconds: float, share: float, state_file: Path | None
    ) -> list[str]:
        nap = 120 if load == "cpu" else 0
        return [sys.executable, "-c", f"import time; time.sleep({nap})"]

    monkeypatch.setattr(loads, "_command", command)
    runner.start({"cpu": 1, "ram": 1}, 120)
    # Its low priority makes even an empty process slow to start on a busy PC.
    assert wait_until_over(runner, 60) < 60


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
        runner.start({"cpu": 1, "ram": 1}, 30)
    assert started[0].poll() is not None


def test_a_load_that_was_lowered_to_nothing_does_not_start(
    runner: ProcessLoads, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: list[tuple[Load, float]] = []

    def command(
        load: Load, seconds: float, share: float, state_file: Path | None
    ) -> list[str]:
        given.append((load, share))
        return [sys.executable, "-c", ""]

    monkeypatch.setattr(loads, "_command", command)
    runner.start({"cpu": 0.7, "ram": 0.0}, 1)
    assert given == [("cpu", 0.7)]


def test_only_the_gpu_load_need_not_wait_for_the_others(
    runner: ProcessLoads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It hands over work for the GPU. Behind the CPU load it would come too late."""
    low, no_window = 0x4000, 0x08000000
    given: dict[str, int] = {}

    def start(
        command: Sequence[str], *, creationflags: int, env: object
    ) -> subprocess.Popen[bytes]:
        given[command[-1]] = creationflags
        return popen([sys.executable, "-c", ""])

    popen = subprocess.Popen

    def command(
        load: Load, seconds: float, share: float, state_file: Path | None
    ) -> list[str]:
        return [load]

    monkeypatch.setattr(loads, "_command", command)
    monkeypatch.setattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", low, raising=False)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", no_window, raising=False)
    monkeypatch.setattr(subprocess, "Popen", start)
    monkeypatch.setattr(loads.sys, "platform", "win32")
    runner.start({"cpu": 1, "gpu": 0.35, "ram": 1}, 1)
    monkeypatch.undo()
    assert given == {"cpu": low | no_window, "gpu": no_window, "ram": low | no_window}


def test_a_process_that_does_not_end_is_not_waited_for(
    runner: ProcessLoads, monkeypatch: pytest.MonkeyPatch
) -> None:
    def ignored(process: subprocess.Popen[bytes]) -> None: ...

    monkeypatch.setattr(loads, "_LONGEST_END_S", 0.1)
    runner.start({"cpu": 1}, 2)
    _, stuck = runner._processes[0]
    with monkeypatch.context() as patch:
        patch.setattr(subprocess.Popen, "kill", ignored)
        for _ in range(2):  # nobody forgets it
            start = time.monotonic()
            with pytest.raises(LoadStuckError, match="CPU load is still running"):
                runner.stop()
            assert time.monotonic() - start < 1
    stuck.kill()
    stuck.wait()
    runner.stop()
    assert not runner.running()


def test_command_of_the_packaged_app(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "executable", "app.exe")
    tail = ["--load", "gpu", "90.0", str(os.getpid()), "0.7"]
    python = ["app.exe", "-m", "acousticurve"]
    assert loads._command("gpu", 90.0, 0.7, None) == [*python, *tail]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    state = Path("restore.json")
    assert loads._command("gpu", 90.0, 0.7, state) == ["app.exe", *tail, str(state)]


def test_a_load_without_a_test_lasts_a_minute_at_most(
    runner: ProcessLoads, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Only a test has a state file, and so somebody who looks after its loads."""
    asked: list[tuple[float, float, Path | None]] = []

    def command(
        load: Load, seconds: float, share: float, state_file: Path | None
    ) -> list[str]:
        asked.append((seconds, share, state_file))
        return [sys.executable, "-c", ""]

    monkeypatch.setattr(loads, "_command", command)
    runner.start({"cpu": 0.5}, 9000)
    state_path(tmp_path).touch()
    runner.start({"cpu": 1}, 9000)
    assert asked == [(60, 0.5, None), (9000, 1.0, state_path(tmp_path))]


def test_a_load_ends_when_the_fans_were_given_back(small: None, tmp_path: Path) -> None:
    """By the safety helper, while the app hangs."""
    state = state_path(tmp_path)
    state.touch()
    threading.Timer(0.5, state.unlink).start()
    start = time.monotonic()
    assert load_main(["cpu", "3", str(os.getpid()), "1.0", str(state)]) == 0
    assert 0.4 < time.monotonic() - start < 2.5


def test_a_load_ends_when_the_app_hangs(
    small: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(loads, "HEARTBEAT_LIMIT_S", 1.0)
    state = state_path(tmp_path)
    state.touch()
    argv = ["cpu", "3", str(os.getpid()), "1.0", str(state)]
    start = time.monotonic()
    assert load_main(argv) == 0
    assert time.monotonic() - start < 2.5

    over = threading.Event()

    def live() -> None:
        while not over.wait(0.1):
            beat(state)

    alive = threading.Thread(target=live)
    alive.start()
    start = time.monotonic()
    try:
        assert load_main(argv) == 0
    finally:
        over.set()
        alive.join()
    assert time.monotonic() - start >= 3


@pytest.mark.parametrize("load", ["cpu", "ram"])
def test_a_load_ends_when_the_app_is_gone(small: None, load: str) -> None:
    app = subprocess.Popen([sys.executable, "-c", ""])
    app.wait()
    start = time.monotonic()
    assert load_main([load, "3", str(app.pid), "1.0"]) == 0
    assert time.monotonic() - start < 2


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["cpu"],
        ["disk", "1", "1", "1"],
        ["cpu", "long", "1", "1"],
        ["cpu", "1", "me", "1"],
        ["cpu", "1", "1", "half"],
        ["cpu", "1", "1", "0"],
        ["cpu", "1", "1", "1", "state", "more"],
    ],
)
def test_wrong_arguments_are_refused(argv: list[str]) -> None:
    assert load_main(argv) == 2


def test_most_threads_are_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "process_cpu_count", lambda: 24)
    assert (loads.cpu_threads(), loads.ram_threads()) == (22, 8)
    monkeypatch.setattr(os, "process_cpu_count", lambda: 2)
    assert (loads.cpu_threads(), loads.ram_threads()) == (1, 1)


@pytest.mark.parametrize("processors", [24, 4, 2])
@pytest.mark.parametrize("share", [1.0, 0.5])
def test_the_cpu_load_works_on_all_its_threads_and_rests(
    monkeypatch: pytest.MonkeyPatch, processors: int, share: float
) -> None:
    """On a real processor, half of the threads drew the same power as all of them and
    made it 11 °C hotter."""
    monkeypatch.setattr(os, "process_cpu_count", lambda: processors)
    assert loads.divide("cpu", share) == (loads.cpu_threads(), share)


@pytest.mark.parametrize(
    ("processors", "share", "threads"),
    [(24, 1.0, 8), (24, 0.7, 6), (24, 0.35, 3), (4, 0.5, 1)],
)
def test_a_smaller_share_of_the_ram_load_takes_fewer_threads(
    monkeypatch: pytest.MonkeyPatch, processors: int, share: float, threads: int
) -> None:
    monkeypatch.setattr(os, "process_cpu_count", lambda: processors)
    found, each = loads.divide("ram", share)
    assert found == threads
    # What fewer whole threads cannot give, each one gives by resting.
    assert found * each == pytest.approx(share * loads.ram_threads())


@pytest.mark.parametrize(
    ("cores", "threads", "few"),
    [
        (12, 22, [6, 3]),
        (8, 14, [4, 2]),
        (6, 10, [3, 2]),
        # Six fast ones and eight slow ones.
        (14, 18, [7, 4]),
        (64, 126, [32, 16]),
        (4, 6, [2, 1]),
        # Without a second thread for each core, the full load leaves two of them free.
        (4, 2, [1]),
        (3, 1, []),
        (2, 2, [1]),
        (2, 1, []),
        (1, 1, []),
    ],
)
def test_few_cores_are_half_and_a_quarter_of_them(
    cores: int, threads: int, few: list[int]
) -> None:
    assert loads.few_of(cores, threads) == few


def test_a_load_on_a_few_cores_never_rests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "process_cpu_count", lambda: 24)
    assert loads.divide(loads.FEW_CORES, 6) == (6, 1.0)
    for wrong in (0, 0.5, 23):
        with pytest.raises(ValueError, match="number of cores"):
            loads.divide(loads.FEW_CORES, wrong)


def test_only_the_cpu_load_goes_to_a_few_cores(
    runner: ProcessLoads, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a normal priority, as Windows can run one with a low priority on slow
    cores."""
    given: dict[str, tuple[float, int]] = {}
    popen = subprocess.Popen

    def start(
        command: Sequence[str], *, creationflags: int, env: object
    ) -> subprocess.Popen[bytes]:
        given[command[0]] = float(command[1]), creationflags
        return popen([sys.executable, "-c", ""])

    def command(
        kind: str, seconds: float, share: float, state_file: Path | None
    ) -> list[str]:
        return [kind, str(share)]

    monkeypatch.setattr(loads, "_command", command)
    monkeypatch.setattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 1, raising=False)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 2, raising=False)
    monkeypatch.setattr(subprocess, "Popen", start)
    monkeypatch.setattr(loads.sys, "platform", "win32")
    runner.start({"cpu": 0.5, "gpu": 0.7, "ram": 0.0}, 1, 3)
    monkeypatch.undo()
    assert given == {loads.FEW_CORES: (3, 2), "gpu": (0.7, 2)}


def test_a_load_on_one_core_runs_and_ends(small: None) -> None:
    argv = [loads.FEW_CORES, "0.5", str(os.getpid()), "1"]
    assert load_main(argv) == 0
    assert load_main([*argv[:3], "2"]) == 2


def test_cores_are_counted_by_their_entries() -> None:
    def entry(length: int) -> bytes:
        return (
            (0).to_bytes(4, "little")
            + length.to_bytes(4, "little")
            + b"\0" * (length - 8)
        )

    assert system.count_cores(entry(48) * 6 + entry(64) * 8) == 14
    assert system.count_cores(b"") == 1
    assert system.count_cores(b"\0" * 64) == 1
    assert system.cpu_cores() >= 1


def test_a_worker_rests_for_its_share(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = FakeClock(ends_at=float("inf"))
    monkeypatch.setattr(load_pace, "time", clock)
    whole, half = Pace(1.0), Pace(0.5)
    for _ in range(1000):
        clock.now += 0.004
        whole.worked(0.004)
    assert clock.now == pytest.approx(4)
    for _ in range(1000):
        clock.now += 0.004
        half.worked(0.004)
    assert clock.now == pytest.approx(4 + 8, abs=0.05)


@pytest.mark.parametrize("kind", ["cpu", "ram"])
def test_a_load_rests_after_each_piece_of_its_work(small: None, kind: str) -> None:
    """One that was lowered as a part got too hot has to stay lower."""
    over, worked = threading.Event(), list[float]()

    class Told(Pace):
        @override
        def worked(self, seconds: float) -> None:
            worked.append(seconds)
            over.set()

    gives_up = threading.Timer(10, over.set)
    gives_up.start()
    _, work = loads._LOADS[kind]
    work(over, Told(0.5))
    gives_up.cancel()
    assert len(worked) == 1 and worked[0] > 0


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
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    module: FakeWgpu | None,
    found: bool,
) -> None:
    monkeypatch.setitem(sys.modules, "wgpu", module)
    assert ("gpu" in ProcessLoads(tmp_path).available()) is found


@pytest.mark.parametrize(
    ("kinds", "separate"),
    [
        # An NVIDIA card with Vulkan, D3D12 and OpenGL, and Windows' own software.
        (["DiscreteGPU", "DiscreteGPU", "CPU", "Unknown"], True),
        (["IntegratedGPU", "DiscreteGPU"], True),
        (["IntegratedGPU", "IntegratedGPU", "CPU", "Unknown"], False),
        (["VirtualGPU"], False),
        # Such as a card that has no driver yet.
        (["CPU"], None),
        (["CPU", "Unknown"], None),
        (["Unknown"], None),
        ([], None),
        (None, None),
    ],
)
def test_windows_tells_whether_there_is_a_separate_gpu(
    monkeypatch: pytest.MonkeyPatch, kinds: list[str] | None, separate: bool | None
) -> None:
    monkeypatch.setitem(sys.modules, "wgpu", FakeWgpu(None, kinds=kinds))
    code = load_main(["look-for-gpu"])

    def answers(*given: str) -> list[str]:
        assert given == ("--load", "look-for-gpu")
        return [sys.executable, "-c", f"import sys; sys.exit({code})"]

    monkeypatch.setattr(system, "own_command", answers)
    assert graphics_load.has_separate_gpu() is separate


AMD, OLD_NVIDIA = 0x1002, 0x1B80
VULKAN = FakeInfo(backend="Vulkan")
D3D12 = FakeInfo(backend="D3D12")
OPENGL = FakeInfo(kind="Unknown", backend="OpenGL", model=0)
SOFTWARE = FakeInfo(kind="CPU", backend="D3D12", vendor=0x1414, model=0x8C)
IN_CPU = FakeInfo(kind="IntegratedGPU", vendor=AMD, model=0x164E)
RADEON = FakeInfo(vendor=AMD, model=0x747E)


@pytest.mark.parametrize(
    ("listed", "only"),
    [
        ([VULKAN, D3D12, OPENGL, SOFTWARE], True),
        ([IN_CPU, VULKAN, D3D12, replace(OPENGL, vendor=AMD), SOFTWARE], True),
        # AMD's name in OpenGL is not always known. Here it is the one in the CPU.
        ([IN_CPU, VULKAN, replace(OPENGL, vendor=0)], True),
        ([VULKAN, replace(OPENGL, vendor=0)], False),
        ([VULKAN, D3D12, RADEON], False),
        # Without Vulkan.
        ([VULKAN, D3D12, replace(RADEON, backend="D3D12")], False),
        # One too old for anything but OpenGL.
        ([VULKAN, D3D12, replace(OPENGL, vendor=AMD)], False),
        ([VULKAN, replace(VULKAN, model=OLD_NVIDIA)], False),
        ([VULKAN, replace(D3D12, model=OLD_NVIDIA)], False),
        # Two of the same model.
        ([VULKAN, VULKAN, D3D12, D3D12], False),
        ([RADEON], False),
        ([IN_CPU, SOFTWARE], False),
        ([OPENGL], False),
    ],
)
def test_windows_tells_whether_the_only_separate_gpu_is_an_nvidia_card(
    monkeypatch: pytest.MonkeyPatch, listed: list[FakeInfo], only: bool
) -> None:
    monkeypatch.setitem(sys.modules, "wgpu", FakeWgpu(None, listed=listed))
    code = load_main(["look-for-gpu"])
    starts_instead(monkeypatch, sys.executable, "-c", f"import sys; sys.exit({code})")
    assert graphics_load.has_only_an_nvidia_card() is only
    kinds = {info.kind for info in listed}
    separate = "DiscreteGPU" in kinds or (False if IN_CPU in listed else None)
    assert graphics_load.has_separate_gpu() is separate


def starts_instead(monkeypatch: pytest.MonkeyPatch, *command: str) -> None:
    def own_command(*given: str) -> Sequence[str]:
        return command

    monkeypatch.setattr(system, "own_command", own_command)


@pytest.mark.parametrize(
    "script", ["import os; os.abort()", "import time; time.sleep(30)", "", "1 / 0"]
)
def test_a_driver_that_crashes_or_hangs_takes_nothing_with_it(
    monkeypatch: pytest.MonkeyPatch, script: str
) -> None:
    monkeypatch.setattr(graphics_load, "_LONGEST_LOOK_S", 0.5)
    starts_instead(monkeypatch, sys.executable, "-c", script)
    start = time.monotonic()
    assert graphics_load.has_separate_gpu() is None
    assert not graphics_load.has_only_an_nvidia_card()
    assert time.monotonic() - start < 10


def test_no_answer_about_the_gpu_without_a_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    starts_instead(monkeypatch, str(Path("no") / "such" / "program"))
    assert graphics_load.has_separate_gpu() is None


def test_graphics_work_grows_until_each_piece_takes_long_enough(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    card = FakeGraphics(row_s=0.001)
    clock = FakeClock(ends_at=2.5)
    monkeypatch.setitem(sys.modules, "wgpu", FakeWgpu(card))
    monkeypatch.setattr(graphics_load, "time", clock)
    monkeypatch.setattr(fake_wgpu, "time", clock)
    graphics_load.run(clock.over, Pace(1.0))
    assert card.rows[0] == 1
    # Long enough to keep the card busy, short enough for the desktop to stay smooth.
    assert card.rows[-1] in (8, 16)


@pytest.mark.parametrize("share", [0.7, 0.5, 0.35])
def test_a_graphics_card_rests_between_short_pieces_of_work(
    monkeypatch: pytest.MonkeyPatch, share: float
) -> None:
    card = FakeGraphics(row_s=0.001)
    clock = FakeClock(ends_at=30)
    monkeypatch.setitem(sys.modules, "wgpu", FakeWgpu(card))
    for module in (graphics_load, fake_wgpu, load_pace):
        monkeypatch.setattr(module, "time", clock)
    graphics_load.run(clock.over, Pace(share))
    assert card.rows[-1] in (8, 16)
    assert sum(card.rows) * card.row_s / clock.now == pytest.approx(share, abs=0.03)
    assert card.longest_s < 0.1


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_broken_graphics_load_ends_the_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "wgpu", FakeWgpu(FakeGraphics(breaks_after=3)))
    start = time.monotonic()
    assert load_main(["gpu", "3", str(os.getpid()), "1.0"]) == 1
    assert time.monotonic() - start < 2
