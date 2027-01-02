"""Where FanControl's settings keep a test from finding something."""

from collections.abc import Mapping, Sequence

from .config import objects, section, text
from .model import Fan, Finding, Temperature
from .options import (
    can_be_zero,
    drives_read_every_s,
    is_drive,
    is_graphics,
    monitor,
    sources,
)
from .pairing import speed_sensor_of
from .rpc import Sensor
from .warmth import part_of

_OFTEN_ENOUGH_S = 60.0


def find_gaps(
    config: Mapping[str, object],
    sensors: Sequence[Sensor],
    fans: Sequence[Fan],
    temperatures: Sequence[Temperature],
) -> list[Finding]:
    """What FanControl shows anyway, from whatever source, is no gap."""
    shown = {s.identifier for s in sensors}
    temperatures = [t for t in temperatures if t.identifier in shown]
    found = [
        *_card(config, sensors, temperatures),
        *_board(config),
        *_temperatures(config, temperatures),
        _speed_sensors(config, sensors, fans),
        _card_that_cannot_stop(config, fans),
    ]
    return [finding for finding in found if finding is not None]


def _card(
    config: Mapping[str, object],
    sensors: Sequence[Sensor],
    temperatures: Sequence[Temperature],
) -> list[Finding]:
    own = [
        section(sources(config), name).get("Enabled")
        for name in ("NvAPIWrapperSettings", "AdlxWrapperSettings")
    ]
    if monitor(config).get("GPU") is not False or True in own:
        return []
    names = ("GPU", "NvAPI", "ADLX")
    found: list[Finding] = []
    if not any(s.kind == "Control" and is_graphics(s.identifier) for s in sensors):
        found.append(
            Finding(
                "card-fans",
                "test",
                "Your GPU fans are not listed because FanControl does not control "
                "them. All of its GPU sources are turned off.",
                names,
            )
        )
    if not any(part_of(t).source == "gpu" for t in temperatures):
        found.append(
            Finding(
                "card-temperature",
                "protect",
                "The tests cannot monitor your GPU temperature because "
                "FanControl is not set to read your GPU.",
                names,
            )
        )
    return found


def _board(config: Mapping[str, object]) -> list[Finding]:
    off = tuple(
        name
        for name in ("Motherboard", "Controller", "EmbeddedEC")
        if monitor(config).get(name) is False
    )
    if not off:
        return []
    return [
        Finding(
            "board-fans",
            "test",
            "Missing a fan? Some fan sources are turned off in "
            f"FanControl's settings ({', '.join(off)}).",
            off,
        )
    ]


def _temperatures(
    config: Mapping[str, object], temperatures: Sequence[Temperature]
) -> list[Finding]:
    own = monitor(config)
    drives = [t for t in temperatures if is_drive(t.identifier)]
    found: list[Finding] = []
    if own.get("CPU") is False and not any(
        part_of(t).source == "cpu" for t in temperatures
    ):
        found.append(
            Finding(
                "processor",
                "test",
                "Tests cannot start because FanControl is not set to read "
                "your CPU temperature.",
                ("CPU",),
            )
        )
    if own.get("Memory") is False and not any(
        t.identifier.startswith("/memory/") for t in temperatures
    ):
        found.append(
            Finding(
                "memory",
                "protect",
                "RAM temperature is not monitored because FanControl is not "
                "set to read it.",
                ("Memory",),
            )
        )
    every_s = drives_read_every_s(config)
    if own.get("Storage") is False and not drives:
        found.append(
            Finding(
                "drives",
                "protect",
                "Drive temperatures are not monitored because FanControl is "
                "not set to read them.",
                ("Storage",),
            )
        )
    elif drives and every_s > _OFTEN_ENOUGH_S:
        found.append(
            Finding(
                "drives",
                "judge",
                f"FanControl only reads your drives every {_spoken(every_s)}. "
                "This makes the cooling test slower, and drive temperatures "
                "may be inaccurate.",
                ("StorageUpdateInterval",),
            )
        )
    return found


def _speed_sensors(
    config: Mapping[str, object], sensors: Sequence[Sensor], fans: Sequence[Fan]
) -> Finding | None:
    blind = [
        fan
        for fan in fans
        if not fan.has_speed_signal and not is_graphics(fan.identifier)
    ]
    if not blind:
        return None
    controls = objects(section(config, "FanControl").get("Controls"))
    known = {s.identifier: s for s in sensors}
    paired = {speed_sensor_of(text(c, "Identifier") or "", c, known) for c in controls}
    free = any(
        s.kind == "Rpm"
        and s.value
        and s.identifier not in paired
        and not is_graphics(s.identifier)
        for s in sensors
    )
    names = ", ".join(fan.name for fan in blind)
    advice = " FanControl has unpaired speed sensors that may belong to them."
    return Finding(
        "speed-sensor",
        "judge",
        "The tests cannot check whether these fans are spinning "
        "because they are not paired with a speed sensor in "
        f"FanControl: {names}.{advice if free else ''}",
        ("PairedFanSensor",),
        tuple(fan.identifier for fan in blind),
    )


def _card_that_cannot_stop(
    config: Mapping[str, object], fans: Sequence[Fan]
) -> Finding | None:
    held = [fan for fan in fans if not can_be_zero(config, fan.identifier)]
    if not held:
        return None
    return Finding(
        "card-stop",
        "judge",
        'FanControl cannot stop these fans while its "0% hardware '
        'curve override" setting is off: '
        f"{', '.join(fan.name for fan in held)}.",
        ("ZeroRPMOverride",),
        tuple(fan.identifier for fan in held),
    )


def _spoken(seconds: float) -> str:
    for unit, length in (("hour", 3600), ("minute", 60)):
        if seconds >= length:
            count = seconds / length
            return f"{count:g} {unit}{'' if count == 1 else 's'}"
    return f"{seconds:g} seconds"
