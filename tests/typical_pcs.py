"""Typical PCs as FanControl shows them, shared by the tests.

Identifiers and names are those of LibreHardwareMonitor, with which FanControl reads
most hardware. A config lists every fan FanControl knows, also those nobody set up.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from fake_fancontrol import graph

from acousticurve.fancontrol.rpc import Sensor
from acousticurve.measure.cooling_model import HeatSource, Load

type Shown = tuple[int, str, float | None]
"""Number, name and value."""


@dataclass(frozen=True)
class TypicalPC:
    name: str
    sensors: Sequence[Sensor]
    config: Mapping[str, object]
    fans: Sequence[str] = ()
    """In use, as the app should list them."""
    signals: Sequence[str] = ()
    """Those whose speed the app can read."""
    pumps: Sequence[str] = ()
    unused: Sequence[str] = ()
    guards: Mapping[str, float] = field(default_factory=dict)
    """With their limits."""
    power_w: Mapping[HeatSource, float] = field(default_factory=dict)
    usage: Mapping[HeatSource, float] = field(default_factory=dict)
    heats: Mapping[Load, str] = field(default_factory=dict)
    """The device that each load runs on."""
    has_gpu: bool = True
    """A separate one, as Windows shows it."""
    awake: Mapping[str, float] = field(default_factory=dict)
    """What a sleeping card shows once it has something to do."""
    fahrenheit: bool = False


def device(
    identifier: str,
    origin: str,
    *,
    temperatures: Sequence[Shown] = (),
    power: Sequence[Shown] = (),
    usage: Sequence[Shown] = (),
    fans: Sequence[Shown] = (),
    controls: Sequence[Shown] = (),
) -> list[Sensor]:
    kinds = (
        ("temperature", "Temperature", temperatures),
        ("power", "Power", power),
        ("load", "UsagePercent", usage),
        ("fan", "Rpm", fans),
        ("control", "Control", controls),
    )
    return [
        Sensor(f"{identifier}/{folder}/{number}", kind, name, origin, value)
        for folder, kind, shown in kinds
        for number, name, value in shown
    ]


def board(identifier: str, origin: str, *fans: Shown) -> list[Sensor]:
    """Its fans with their rpm. Boards also list inputs with nothing on them."""
    return device(
        identifier,
        origin,
        temperatures=[
            (0, "Temperature #1", 38.0),
            (1, "Temperature #2", 34.0),
            (4, "Temperature #5", 127.0),
            (5, "Temperature #6", -55.0),
        ],
        fans=fans,
        controls=[(number, name, 40.0) for number, name, _ in fans],
    )


def entry(
    fan: str, name: str = "", curve: str | None = None, speed: str | None = None
) -> dict[str, object]:
    """How FanControl saves a fan. Without a curve it is as nobody touched it."""
    return {
        "NickName": name,
        "Identifier": fan,
        "IsHidden": False,
        "Enable": curve is not None,
        "SelectedFanCurve": None if curve is None else {"Name": curve},
        "SelectedOffset": 0,
        "PairedFanSensor": {"Mode": 0 if speed is None else 1, "Identifier": speed},
        "SelectedStart": 0,
        "SelectedStop": 0,
        "MinimumPercent": 0,
        "MaximumPercent": 100,
        "SelectedCommandStepUp": 8,
        "SelectedCommandStepDown": 8,
        "ManualControlValue": 50,
        "ManualControl": False,
        "ForceApply": False,
        "Calibration": [],
    }


def paired(fan: str, name: str, curve: str) -> dict[str, object]:
    return entry(fan, name, curve, fan.replace("/control/", "/fan/"))


def saved(
    controls: Sequence[Mapping[str, object]],
    curves: Sequence[Mapping[str, object]] = (),
    *,
    fahrenheit: bool = False,
) -> dict[str, object]:
    return {
        "__VERSION__": "291",
        "Sensors": {
            "AdlxWrapperSettings": {"Enabled": True},
            "DisabledPlugins": [],
            "DisableStorageSensors": False,
            "LibreHardwareMonitorSettings": {
                "Controller": True,
                "CPU": True,
                "EmbeddedEC": True,
                "GPU": True,
                "Memory": True,
                "Motherboard": True,
                "Storage": True,
                "StorageUpdateInterval": "00:01:00",
                "ZeroRPMOverride": False,
            },
            "NvAPIWrapperSettings": {"Enabled": True, "ZeroRPMOverride": False},
        },
        "MainWindow": {"Fahrenheit": fahrenheit},
        "FanControl": {
            "FanCurves": list(curves),
            "Controls": list(controls),
            "FanSensors": [],
            "CustomSensors": [],
            "TemperatureSensors": [],
        },
    }


def highest(name: str, *curves: str) -> dict[str, object]:
    return {
        "Name": name,
        "IsHidden": False,
        "CommandMode": 0,
        "SelectedFanCurves": [{"Name": curve} for curve in curves],
        "SelectedMixFunction": 0,
    }


def drive(identifier: str = "/nvme/0") -> list[Sensor]:
    return device(
        identifier,
        "Some Drive",
        temperatures=[
            (0, "Temperature", 41.0),
            (1, "Temperature #1", 41.0),
            (10, "Warning Temperature", 84.0),
            (11, "Critical Temperature", 89.0),
        ],
    )


def memory() -> list[Sensor]:
    return [
        sensor
        for slot in (1, 3)
        for sensor in device(
            f"/memory/dimm/{slot}",
            "Some Memory",
            temperatures=[(0, f"DIMM #{slot}", 39.0)],
        )
    ]


def amd_processor() -> list[Sensor]:
    return device(
        "/amdcpu/0",
        "AMD Ryzen 7 7700X",
        temperatures=[
            (2, "Core (Tctl/Tdie)", 48.0),
            (3, "CCD1 (Tdie)", 42.0),
            (4, "CPU Temperature Limit", 95.0),
            (5, "SoC", 40.0),
        ],
        power=[(0, "Package", 35.0), (1, "CPU PPT", 36.0), (2, "Core #1 (SMU)", 3.0)],
        usage=[(0, "CPU Total", 4.0), (1, "CPU Core Max", 15.0)],
    )


def intel_processor(name: str = "Intel Core i5-13600K") -> list[Sensor]:
    return device(
        "/intelcpu/0",
        name,
        temperatures=[
            (0, "Core Max", 44.0),
            (1, "Core Average", 39.0),
            (2, "P-Core #1", 44.0),
            (3, "E-Core #1", 37.0),
            (4, "CPU Package", 45.0),
            (5, "P-Core #1 Distance to TjMax", 56.0),
        ],
        power=[(0, "CPU Package", 18.0), (1, "CPU Cores", 9.0)],
        usage=[(0, "CPU Total", 3.0), (1, "CPU Core Max", 12.0)],
    )


def nvidia_card(*fans: int) -> list[Sensor]:
    """Its fans stand still while it is cool. Some show a hot spot of 255 degrees."""
    names = {n: "GPU Fan" if len(fans) == 1 else f"GPU Fan {n}" for n in fans}
    return device(
        "/gpu-nvidia/0",
        "NVIDIA GeForce RTX 5070",
        temperatures=[
            (0, "GPU Core", 42.0),
            (2, "GPU Hot Spot", 255.0),
            (3, "GPU Memory Junction", 48.0),
        ],
        power=[(0, "GPU Package", 22.0)],
        usage=[(0, "GPU Core", 1.0), (3, "GPU Memory", 6.0)],
        fans=[(number, name, 0.0) for number, name in names.items()],
        controls=[(number, name, 0.0) for number, name in names.items()],
    )


MEMORY_GUARDS = {f"/memory/dimm/{slot}/temperature/0": 70.0 for slot in (1, 3)}
DRIVE_GUARD = {"/nvme/0/temperature/0": 79.0}
"""Five below the warning temperature that it reports itself."""

NVIDIA = "/gpu-nvidia/0"
TCTL = "/amdcpu/0/temperature/2"
PACKAGE = "/intelcpu/0/temperature/4"


def _ryzen_nvidia() -> TypicalPC:
    """The processor's own graphics come first, and sleep."""
    chip = "/lpc/nct6799d/0"
    own_graphics = device(
        "/gpu-amd/0",
        "AMD Radeon(TM) Graphics",
        temperatures=[(0, "GPU Core", None)],
        power=[(0, "GPU Core", 3.0), (3, "GPU Package", 5.0)],
        usage=[(0, "GPU Core", 0.0)],
    )
    cpu, front, rear = (f"{chip}/control/{number}" for number in (1, 0, 2))
    empty = f"{chip}/control/3"
    card = [f"{NVIDIA}/control/{number}" for number in (1, 2)]
    return TypicalPC(
        "AMD processor, NVIDIA card",
        [
            *board(
                chip,
                "Nuvoton NCT6799D",
                (0, "Chassis Fan #1", 640.0),
                (1, "CPU Fan", 820.0),
                (2, "Chassis Fan #2", 590.0),
                (3, "Chassis Fan #3", 0.0),
            ),
            *amd_processor(),
            *memory(),
            *own_graphics,
            *nvidia_card(1, 2),
            *drive(),
        ],
        saved(
            [
                paired(front, "Front", "Case"),
                paired(cpu, "", "Processor"),
                paired(rear, "Rear", "Case"),
                entry(empty),
                *(entry(fan) for fan in card),
            ],
            [
                graph("Processor", TCTL, "50,30", "85,100"),
                graph("Card", f"{NVIDIA}/temperature/0", "45,25", "80,100"),
                highest("Case", "Processor", "Card"),
            ],
        ),
        fans=[front, cpu, rear, *card],
        signals=[front, cpu, rear, *card],
        unused=[empty],
        guards={
            TCTL: 90.0,
            "/gpu-amd/0/temperature/0": 85.0,
            f"{NVIDIA}/temperature/0": 80.0,
            **MEMORY_GUARDS,
            **DRIVE_GUARD,
        },
        power_w={"cpu": 35.0, "gpu": 22.0},
        usage={"cpu": 4.0, "gpu": 1.0},
        heats={"cpu": "/amdcpu/0", "gpu": NVIDIA, "ram": "/memory"},
    )


def _water_cooled(*, fahrenheit: bool) -> TypicalPC:
    chip, card = "/lpc/nct6687d/0", "/gpu-amd/0"
    cpu, pump, case = (f"{chip}/control/{number}" for number in (0, 1, 2))
    return TypicalPC(
        "Intel processor under water, AMD card" + (", °F" if fahrenheit else ""),
        [
            *board(
                chip,
                "Nuvoton NCT6687D",
                (0, "CPU Fan", 900.0),
                (1, "Pump Fan", 2800.0),
                (2, "System Fan #1", 700.0),
            ),
            *intel_processor(),
            *memory(),
            *device(
                card,
                "AMD Radeon RX 7800 XT",
                temperatures=[
                    (0, "GPU Core", 44.0),
                    (1, "GPU Memory", 52.0),
                    (7, "GPU Hot Spot", 49.0),
                ],
                power=[(0, "GPU Core", 9.0), (3, "GPU Package", 24.0)],
                usage=[(0, "GPU Core", 2.0)],
                fans=[(0, "GPU Fan", 0.0)],
                controls=[(0, "GPU Fan", 0.0)],
            ),
            *drive(),
        ],
        saved(
            [
                paired(cpu, "Radiator", "Processor"),
                paired(pump, "", "Processor"),
                paired(case, "", "Card"),
                paired(f"{card}/control/0", "", "Card"),
            ],
            [
                graph("Processor", PACKAGE, "50,40", "85,100"),
                graph("Card", f"{card}/temperature/7", "50,30", "95,100"),
            ],
            fahrenheit=fahrenheit,
        ),
        fans=[cpu, pump, case, f"{card}/control/0"],
        signals=[cpu, pump, case, f"{card}/control/0"],
        pumps=[pump],
        guards={
            PACKAGE: 90.0,
            f"{card}/temperature/0": 85.0,
            f"{card}/temperature/7": 100.0,
            **MEMORY_GUARDS,
            **DRIVE_GUARD,
        },
        power_w={"cpu": 18.0, "gpu": 24.0},
        usage={"cpu": 3.0, "gpu": 2.0},
        heats={"cpu": "/intelcpu/0", "gpu": card, "ram": "/memory"},
        fahrenheit=fahrenheit,
    )


def _one_fan() -> TypicalPC:
    chip, card = "/lpc/it8689e/0", "/gpu-intel/0"
    fan = f"{chip}/control/0"
    return TypicalPC(
        "Intel processor and card, one fan",
        [
            *board(chip, "ITE IT8689E", (0, "CPU Fan", 1100.0)),
            *intel_processor("Intel Core i3-12100F"),
            *device(
                card,
                "Intel(R) Arc(TM) B580 Graphics",
                temperatures=[(0, "GPU Core", 43.0), (1, "GPU Memory", 46.0)],
                power=[(0, "GPU Package", 15.0), (1, "GPU Total", 30.0)],
                usage=[(0, "GPU Core", 1.0)],
                fans=[(0, "GPU Fan 1", 0.0), (1, "GPU Fan 2", 0.0)],
            ),
            *drive("/ata/0"),
        ],
        saved(
            [paired(fan, "", "Processor")],
            [graph("Processor", PACKAGE, "40,30", "85,100")],
        ),
        fans=[fan],
        signals=[fan],
        guards={
            PACKAGE: 90.0,
            f"{card}/temperature/0": 85.0,
            "/ata/0/temperature/0": 55.0,
        },
        power_w={"cpu": 18.0, "gpu": 15.0},
        usage={"cpu": 3.0, "gpu": 1.0},
        heats={"cpu": "/intelcpu/0", "gpu": card, "ram": "/memory"},
    )


def _no_speed_signal() -> TypicalPC:
    """No graphics card, a board that shows no rpm, and an older Ryzen, whose first
    temperature is ten degrees higher than the real one."""
    chip, cpu = "/lpc/f71869a/0", "/amdcpu/0"
    fans = [f"{chip}/control/{number}" for number in (0, 1)]
    return TypicalPC(
        "AMD processor, no graphics, no rpm",
        [
            *board(
                chip,
                "Fintek F71869A",
                (0, "Fan #1", 0.0),
                (1, "Fan #2", None),
            ),
            *device(
                cpu,
                "AMD Ryzen 7 2700X",
                temperatures=[(0, "Core (Tctl)", 52.0), (1, "Core (Tdie)", 42.0)],
                power=[(0, "Package", 24.0)],
                usage=[(0, "CPU Total", 2.0)],
            ),
            *drive("/ata/0"),
        ],
        saved(
            [entry(fan, name, "Flat") for fan, name in zip(fans, ("", "Case"))],
            [{"Name": "Flat", "IsHidden": False, "CommandMode": 0, "Percent": 45}],
        ),
        fans=fans,
        guards={f"{cpu}/temperature/0": 90.0, "/ata/0/temperature/0": 55.0},
        power_w={"cpu": 24.0},
        usage={"cpu": 2.0},
        heats={"cpu": cpu},
        has_gpu=False,
    )


def _eight_fans() -> TypicalPC:
    first, second = "/lpc/it8689e/0", "/lpc/it87952e/1"
    names = {
        f"{first}/control/0": "CPU Fan",
        f"{first}/control/1": "System Fan #1",
        f"{first}/control/2": "System Fan #2",
        f"{first}/control/3": "System Fan #3",
        f"{first}/control/4": "CPU Optional Fan",
        f"{second}/control/0": "System Fan #5 / Pump",
        f"{second}/control/1": "System Fan #6 / Pump",
        f"{second}/control/2": "System Fan #4",
    }
    chips = [
        board(
            chip,
            origin,
            *(
                (int(fan.rpartition("/")[2]), name, 600.0 + 10 * len(name))
                for fan, name in names.items()
                if fan.startswith(chip)
            ),
        )
        for chip, origin in ((first, "ITE IT8689E"), (second, "ITE IT87952E"))
    ]
    card = f"{NVIDIA}/control/1"
    return TypicalPC(
        "Intel processor, NVIDIA card, eight fans",
        [
            *chips[0],
            *chips[1],
            *intel_processor(),
            *memory(),
            *nvidia_card(1),
            *drive(),
            *drive("/nvme/1"),
        ],
        saved(
            [*(paired(fan, "", "Processor") for fan in names), entry(card)],
            [graph("Processor", PACKAGE, "45,30", "85,100")],
        ),
        fans=[*names, card],
        signals=[*names, card],
        pumps=[f"{second}/control/0", f"{second}/control/1"],
        guards={
            PACKAGE: 90.0,
            f"{NVIDIA}/temperature/0": 80.0,
            **MEMORY_GUARDS,
            **DRIVE_GUARD,
            "/nvme/1/temperature/0": 79.0,
        },
        power_w={"cpu": 18.0, "gpu": 22.0},
        usage={"cpu": 3.0, "gpu": 1.0},
        heats={"cpu": "/intelcpu/0", "gpu": NVIDIA, "ram": "/memory"},
    )


def _laptop() -> TypicalPC:
    graphics = "/gpu-intel-integrated/pci-ven_8086-dev_a7a0"
    return TypicalPC(
        "Laptop without a fan to control",
        [
            *intel_processor("Intel Core i7-1360P"),
            *device(
                graphics,
                "Intel(R) Iris(R) Xe Graphics",
                temperatures=[(0, "GPU Core", 44.0)],
                power=[(0, "GPU Power", 1.5)],
                usage=[(0, "D3D 3D", 2.0)],
            ),
            *drive(),
        ],
        saved([]),
        guards={PACKAGE: 90.0, f"{graphics}/temperature/0": 85.0, **DRIVE_GUARD},
        power_w={"cpu": 18.0, "gpu": 1.5},
        usage={"cpu": 3.0, "gpu": 2.0},
        heats={"cpu": "/intelcpu/0", "gpu": graphics},
        has_gpu=False,
    )


def _laptop_with_fan() -> TypicalPC:
    """Its only GPU is the one in the processor."""
    pc, chip = _laptop(), "/lpc/some-ec/0"
    fan = f"{chip}/control/0"
    return replace(
        pc,
        name="Laptop with one fan",
        sensors=[*board(chip, "Some Laptop", (0, "CPU Fan", 2400.0)), *pc.sensors],
        config=saved(
            [paired(fan, "", "Processor")],
            [graph("Processor", PACKAGE, "45,30", "85,100")],
        ),
        fans=[fan],
        signals=[fan],
    )


def _sleeping_card() -> TypicalPC:
    """Windows switches the graphics card off while nothing needs it."""
    chip = "/lpc/nct6798d/0"
    fans = [f"{chip}/control/{number}" for number in (0, 1)]
    return TypicalPC(
        "Graphics card asleep",
        [
            *board(
                chip,
                "Nuvoton NCT6798D",
                (0, "Chassis Fan #1", 610.0),
                (1, "CPU Fan", 880.0),
            ),
            *intel_processor(),
            *(replace(sensor, value=None) for sensor in nvidia_card(1)),
            *drive(),
        ],
        saved(
            [
                *(paired(fan, "", "Processor") for fan in fans),
                entry(f"{NVIDIA}/control/1"),
            ],
            [graph("Processor", PACKAGE, "45,30", "85,100")],
        ),
        fans=[*fans, f"{NVIDIA}/control/1"],
        signals=fans,
        guards={PACKAGE: 90.0, f"{NVIDIA}/temperature/0": 80.0, **DRIVE_GUARD},
        power_w={"cpu": 18.0},
        usage={"cpu": 3.0},
        heats={"cpu": "/intelcpu/0", "gpu": NVIDIA},
        awake={
            sensor.identifier: sensor.value
            for sensor in nvidia_card()
            if sensor.value is not None
        },
    )


def _fresh() -> TypicalPC:
    """Right after installing FanControl: no curve, no name, and nobody has paired
    anything. FanControl pairs the card's fans by itself."""
    pc = _ryzen_nvidia()
    fans = [s.identifier for s in pc.sensors if s.kind == "Control"]
    return replace(
        pc,
        name="FanControl as it installs itself",
        config=saved([entry(fan) for fan in fans]),
        fans=[fan for fan in fans if fan not in pc.unused],
        signals=[fan for fan in fans if fan.startswith(NVIDIA)],
    )


def synced(name: str, fan: str, offset: float = 0) -> dict[str, object]:
    """A curve that gives what another fan runs at."""
    return {
        "Name": name,
        "IsHidden": False,
        "CommandMode": 0,
        "SelectedControl": {"Identifier": fan},
        "SelectedOffset": offset,
        "Proportional": False,
    }


def _followers() -> TypicalPC:
    """One curve for all: the case fans and the pump take their speed from others."""
    chip = "/lpc/nct6687d/0"
    cpu, pump, front, rear = (f"{chip}/control/{number}" for number in range(4))
    return TypicalPC(
        "Fans and a pump that follow others",
        [
            *board(
                chip,
                "Nuvoton NCT6687D",
                (0, "CPU Fan", 900.0),
                (1, "Pump Fan", 2300.0),
                (2, "System Fan #1", 700.0),
                (3, "System Fan #2", 650.0),
            ),
            *intel_processor(),
            *memory(),
            *drive(),
        ],
        saved(
            [
                paired(cpu, "Radiator", "Processor"),
                paired(pump, "", "As the radiator"),
                paired(front, "Front", "Radiator or 25"),
                paired(rear, "Rear", "As the front"),
            ],
            [
                graph("Processor", PACKAGE, "30,40", "85,100"),
                synced("As the radiator", cpu),
                {"Name": "25", "IsHidden": False, "CommandMode": 0, "Percent": 25},
                highest("Radiator or 25", "As the radiator", "25"),
                synced("As the front", front, -5),
            ],
        ),
        fans=[cpu, pump, front, rear],
        signals=[cpu, pump, front, rear],
        pumps=[pump],
        guards={PACKAGE: 90.0, **MEMORY_GUARDS, **DRIVE_GUARD},
        power_w={"cpu": 18.0},
        usage={"cpu": 3.0},
        heats={"cpu": "/intelcpu/0", "ram": "/memory"},
        has_gpu=False,
    )


def _no_memory_or_drives() -> TypicalPC:
    """The memory has no sensor, and FanControl's source for drives is off."""
    pc = _ryzen_nvidia()
    left_out = ("/memory/", "/nvme/")
    sensors = [s for s in pc.sensors if not s.identifier.startswith(left_out)]
    heats: Mapping[Load, str] = {"cpu": "/amdcpu/0", "gpu": NVIDIA}
    guards = {s: limit for s, limit in pc.guards.items() if not s.startswith(left_out)}
    name = "No memory or drive temperatures"
    return replace(pc, name=name, sensors=sensors, heats=heats, guards=guards)


def _without_processor(pc: TypicalPC, name: str) -> TypicalPC:
    """FanControl's source for the processor is off, or cannot read this one."""
    sensors = [s for s in pc.sensors if not s.identifier.startswith("/amdcpu")]
    return replace(pc, name=name, sensors=sensors)


def _processor_at_zero() -> TypicalPC:
    """FanControl lists the processor, but was not allowed to read it."""
    pc = _ryzen_nvidia()
    sensors = [
        replace(s, value=0.0)
        if s.kind == "Temperature" and s.identifier.startswith("/amdcpu")
        else s
        for s in pc.sensors
    ]
    return replace(pc, name="Processor at 0 degrees", sensors=sensors)


UNPROTECTED_PCS = (
    _without_processor(_fresh(), "No processor temperature, no curves"),
    _without_processor(_ryzen_nvidia(), "No processor temperature, but curves on it"),
    _processor_at_zero(),
)
"""No test may slow a fan here, although the graphics card shows its temperature."""


def _card_not_read() -> TypicalPC:
    """FanControl's sources for the card are off. It still shows the GPU that is in the
    processor."""
    pc = _ryzen_nvidia()
    fans = [fan for fan in pc.fans if not fan.startswith(NVIDIA)]
    config = saved(
        [paired(fan, "", "Processor") for fan in fans],
        [graph("Processor", TCTL, "50,30", "85,100")],
    )
    return replace(
        pc,
        name="Graphics card that FanControl does not read",
        sensors=[s for s in pc.sensors if not s.identifier.startswith(NVIDIA)],
        config=config,
        fans=fans,
        signals=fans,
    )


def _card_without_load() -> TypicalPC:
    """Such as one whose driver is too old for it."""
    pc = _ryzen_nvidia()
    heats: Mapping[Load, str] = {"cpu": "/amdcpu/0", "ram": "/memory"}
    return replace(pc, name="Graphics card without a load", heats=heats)


UNSEEN_CARDS: Mapping[str, TypicalPC] = {
    "not-listed": _card_not_read(),
    "no-value": replace(
        _sleeping_card(), name="Graphics card that shows nothing", awake={}
    ),
    "no-load": _card_without_load(),
}
"""By what is wrong. No cooling test may start here, but a sound test may."""

TYPICAL_PCS = (
    _ryzen_nvidia(),
    _water_cooled(fahrenheit=False),
    _water_cooled(fahrenheit=True),
    _one_fan(),
    _no_speed_signal(),
    _eight_fans(),
    _laptop(),
    _fresh(),
    _sleeping_card(),
    _followers(),
    _no_memory_or_drives(),
    _laptop_with_fan(),
)
