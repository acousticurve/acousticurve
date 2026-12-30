"""A stand-in for wgpu, which needs a graphics card."""

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from threading import Event


@dataclass
class FakeClock:
    """Takes the place of the module time, so that a busy PC cannot spoil a test."""

    ends_at: float
    over: Event = field(default_factory=Event)
    """Set once the time is up."""
    now: float = 0.0

    def perf_counter(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        if self.now >= self.ends_at:
            self.over.set()


@dataclass
class FakeInfo:
    is_fallback_adapter: bool = False
    kind: str = "DiscreteGPU"
    backend: str = "Vulkan"
    vendor: int = 0x10DE
    model: int = 0x2208

    def __getitem__(self, key: str) -> str | int:
        return {
            "adapter_type": self.kind,
            "backend_type": self.backend,
            "vendor_id": self.vendor,
            "device_id": self.model,
        }[key]


@dataclass
class FakePromise:
    ready_at: float

    def sync_wait(self) -> None:
        time.sleep(max(self.ready_at - time.perf_counter(), 0))


@dataclass
class FakeGraphics:
    """Adapter, device, queue, encoder and pass in one."""

    software: bool = False
    kind: str = "DiscreteGPU"
    row_s: float = 0.0
    """How long the card takes for one row of the shader's work."""
    breaks_after: int | None = None
    rows: list[int] = field(default_factory=list)
    busy_until: float = 0.0
    longest_s: float = 0.0
    """That it worked without a rest."""
    told: FakeInfo | None = None
    _since: float = 0.0

    @property
    def info(self) -> FakeInfo:
        return self.told or FakeInfo(self.software, self.kind)

    @property
    def queue(self) -> FakeGraphics:
        return self

    def request_device_sync(self) -> FakeGraphics:
        return self

    def create_buffer(self, *, size: int, usage: int) -> object:
        return object()

    def create_shader_module(self, *, code: str) -> object:
        return object()

    def create_compute_pipeline(
        self, *, layout: str, compute: dict[str, object]
    ) -> FakeGraphics:
        return self

    def get_bind_group_layout(self, index: int) -> object:
        return object()

    def create_bind_group(
        self, *, layout: object, entries: Sequence[dict[str, object]]
    ) -> object:
        return object()

    def create_command_encoder(self) -> FakeGraphics:
        return self

    def begin_compute_pass(self) -> FakeGraphics:
        return self

    def set_pipeline(self, pipeline: object) -> None: ...

    def set_bind_group(self, index: int, group: object) -> None: ...

    def dispatch_workgroups(self, x: int, y: int) -> None:
        self.rows.append(y)

    def end(self) -> None: ...

    def finish(self) -> object:
        return object()

    def submit(self, buffers: Sequence[object]) -> None:
        if self.breaks_after is not None and len(self.rows) > self.breaks_after:
            raise RuntimeError("the device was lost")
        start = max(self.busy_until, time.perf_counter())
        if start > self.busy_until:
            self._since = start
        self.busy_until = start + self.rows[-1] * self.row_s
        self.longest_s = max(self.longest_s, self.busy_until - self._since)

    def on_submitted_work_done_async(self) -> FakePromise:
        return FakePromise(self.busy_until)


class FakeUsage:
    STORAGE = 128


@dataclass
class FakeWgpu:
    """Takes the place of the module: monkeypatch.setitem(sys.modules, ...)."""

    card: FakeGraphics | None
    BufferUsage: type[FakeUsage] = FakeUsage
    kinds: Sequence[str] | None = ()
    """Of the adapters that it lists. None: it cannot list them."""
    listed: Sequence[FakeInfo] = ()
    """The same with all that is told of them."""

    @property
    def gpu(self) -> FakeWgpu:
        return self

    def enumerate_adapters_sync(self) -> list[FakeGraphics]:
        if self.kinds is None:
            raise RuntimeError("Error calling wgpuAdapterGetInfo")
        whole = [FakeGraphics(told=info) for info in self.listed]
        return whole or [FakeGraphics(kind=kind) for kind in self.kinds]

    def request_adapter_sync(self, *, power_preference: str) -> FakeGraphics:
        assert power_preference == "high-performance"
        if self.card is None:
            raise RuntimeError("Request adapter failed")
        return self.card
