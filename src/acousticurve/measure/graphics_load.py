"""Steady work for the graphics card."""

import subprocess
import sys
import time
from collections import Counter, deque
from collections.abc import Collection, Sequence
from contextlib import suppress
from threading import Event
from typing import NamedTuple

from . import system
from .load_pace import Pace

_SHADER = """
@group(0) @binding(0) var<storage, read_write> data: array<vec4f>;

@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) id: vec3u) {
    let size = arrayLength(&data);
    var at = (id.x + id.y * 65536u) % size;
    let start = at;
    // This map never settles, so the card cannot save power on equal values.
    var v = fract(data[at] + vec4f(f32(id.x)) * 0.0137 + 0.1);
    for (var i = 0u; i < 32u; i++) {
        for (var j = 0u; j < 32u; j++) {
            v = fma(v * -3.9, v, v * 3.9);
        }
        at = (at * 1664525u + 1013904223u) % size;
        v = fract(v + data[at]);
    }
    data[start] = v;
}
"""
_BUFFER_BYTES = 128 * 2**20
"""What every card must allow; most of it does not fit in a card's cache."""
_GROUPS = 1024
_MOST_ROWS = 65535
_LONG_ENOUGH_S = 0.01
_WAITING = 4
"""Pieces of work handed over in advance, as a busy CPU may be late with the next."""
_MEASURED = 20

LOOK = "look-for-gpu"
_SEPARATE, _NONE_SEPARATE, _UNKNOWN, _ONLY_AN_NVIDIA = 10, 11, 12, 13
"""Exit codes. A window has no output, and Python itself uses the low numbers."""
_LONGEST_LOOK_S = 20.0
_LONGEST_END_S = 1.0
_NVIDIA, _AMD = 0x10DE, 0x1002


class _Adapter(NamedTuple):
    kind: str
    backend: str
    """The way to use it, such as Vulkan."""
    vendor: int
    model: int


def has_separate_gpu() -> bool | None:
    """One that is not a part of the CPU, whether FanControl shows it or not. None if
    Windows does not tell.

    Takes a second or two, and never much longer than _LONGEST_LOOK_S.
    """
    seen = {_SEPARATE: True, _ONLY_AN_NVIDIA: True, _NONE_SEPARATE: False}
    return seen.get(_look())


def has_only_an_nvidia_card() -> bool:
    """Whether Windows shows exactly one separate GPU, and that is an NVIDIA card. Takes
    as long as has_separate_gpu."""
    return _look() == _ONLY_AN_NVIDIA


def _look() -> int:
    """This asks every graphics driver, and a broken one can hang or crash, so a process
    of its own does."""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        process = subprocess.Popen(
            system.own_command("--load", LOOK), creationflags=flags
        )
    except OSError:
        return _UNKNOWN
    try:
        return process.wait(_LONGEST_LOOK_S)
    except subprocess.TimeoutExpired:
        process.kill()
        with suppress(subprocess.TimeoutExpired):
            process.wait(_LONGEST_END_S)
        return _UNKNOWN


def look_for_separate_gpu() -> int:
    """The other side of _look: its process ends with this code."""
    try:
        import wgpu

        adapters = [
            _Adapter(
                info["adapter_type"],
                info["backend_type"],
                info["vendor_id"],
                info["device_id"],
            )
            for info in (card.info for card in wgpu.gpu.enumerate_adapters_sync())
        ]
    except ImportError, OSError, RuntimeError:
        return _UNKNOWN
    if _is_only_an_nvidia(adapters):
        return _ONLY_AN_NVIDIA
    return _judge({adapter.kind for adapter in adapters})


def _judge(kinds: Collection[str]) -> int:
    """A card is listed once for each way to use it, and OpenGL does not tell its kind.

    If nothing but Windows' own software has a known kind, a card may lack its driver.
    """
    if "DiscreteGPU" in kinds:
        return _SEPARATE
    if "IntegratedGPU" in kinds or "VirtualGPU" in kinds:
        return _NONE_SEPARATE
    return _UNKNOWN


def _is_only_an_nvidia(adapters: Sequence[_Adapter]) -> bool:
    separate = [a for a in adapters if a.kind == "DiscreteGPU"]
    if {a.vendor for a in separate} != {_NVIDIA}:
        return False
    models = {a.model for a in separate}
    each_once = max(Counter(a.backend for a in separate).values()) == 1
    # OpenGL can list a card that is too old for the others. It has 0 for a maker that
    # wgpu does not know by that name, which can be AMD.
    makers = {a.vendor for a in adapters if a.kind != "Unknown"}
    if _AMD in makers:
        makers.add(0)
    strangers = {a.vendor for a in adapters} - makers
    return len(models) == 1 and each_once and not strangers


def has_graphics_card() -> bool:
    """One that wgpu can use. Software that only acts as a card does not count."""
    try:
        import wgpu

        card = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
    except ImportError, OSError, RuntimeError:
        return False
    return not card.info.is_fallback_adapter


def run(over: Event, pace: Pace) -> None:
    """Many short pieces of work: Windows' own drawing has to fit in between."""
    import wgpu

    card = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
    device = card.request_device_sync()
    data = device.create_buffer(size=_BUFFER_BYTES, usage=wgpu.BufferUsage.STORAGE)
    pipeline = device.create_compute_pipeline(
        layout="auto",
        compute={
            "module": device.create_shader_module(code=_SHADER),
            "entry_point": "main",
        },
    )
    group = device.create_bind_group(
        layout=pipeline.get_bind_group_layout(0),
        entries=[{"binding": 0, "resource": {"buffer": data}}],
    )

    rows = 1
    waiting: deque[wgpu.GPUPromise] = deque()
    while not over.is_set():
        took = 0.0
        start = time.perf_counter()
        for _ in range(_MEASURED):
            if over.is_set():
                break
            encoder = device.create_command_encoder()
            work = encoder.begin_compute_pass()
            work.set_pipeline(pipeline)
            work.set_bind_group(0, group)
            work.dispatch_workgroups(_GROUPS, rows)
            work.end()
            device.queue.submit([encoder.finish()])
            waiting.append(device.queue.on_submitted_work_done_async())
            if len(waiting) < _WAITING:
                continue
            waiting.popleft().sync_wait()
            if pace.rests:
                # Only once it has nothing left to do does the card rest too.
                while waiting:
                    waiting.popleft().sync_wait()
                worked = time.perf_counter() - start
                pace.worked(worked)
                took += worked
                start = time.perf_counter()
        took += time.perf_counter() - start
        if took < _MEASURED * _LONG_ENOUGH_S:
            rows *= 2
            if rows > _MOST_ROWS:
                raise RuntimeError("The GPU load did not run.")
    for promise in waiting:
        promise.sync_wait()
