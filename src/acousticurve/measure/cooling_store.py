"""A cooling test's result on disk: one JSON file."""

import json
import os
from collections.abc import Mapping
from pathlib import Path

import numpy as np

from ..profile.store import _Fields
from .cooling_model import CoolingResult, CoolingStep, Load, TemperatureLog

FORMAT_VERSION = 1


def save_cooling(result: CoolingResult, path: Path) -> None:
    data = {
        "format_version": FORMAT_VERSION,
        "temperatures": [
            {"identifier": sensor, "name": name, "limit_c": result.limits[sensor]}
            for sensor, name in result.names.items()
        ],
        "steps": [
            {
                "loads": step.loads,
                "percents": _pairs(step.percents),
                "temperatures": _pairs(step.temperatures),
                "settled": step.settled,
            }
            for step in result.steps
        ],
        "everyday": [_log_data(result.everyday)],
        "load_rises": [_log_data(rise) for rise in result.load_rises],
    }
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(json.dumps(data) + "\n", encoding="utf-8")
    os.replace(partial, path)


def load_cooling(path: Path) -> CoolingResult:
    try:
        data = _Fields(json.loads(path.read_text(encoding="utf-8")))
        version = data.integer("format_version")
        if version != FORMAT_VERSION:
            raise ValueError(f"it has format version {version}, not {FORMAT_VERSION}")
        sensors = data.many(
            "temperatures",
            lambda item: (
                item.text("identifier"),
                item.text("name"),
                item.number("limit_c"),
            ),
        )
        (everyday,) = data.many("everyday", _log)
        return CoolingResult(
            {sensor: name for sensor, name, _ in sensors},
            {sensor: limit for sensor, _, limit in sensors},
            data.many("steps", _step),
            everyday,
            data.many("load_rises", _log),
        )
    except (TypeError, ValueError) as error:
        raise ValueError(f"cannot read {path.name}: {error}") from error


def _pairs(values: Mapping[str, float]) -> list[dict[str, object]]:
    return [{"identifier": key, "value": value} for key, value in values.items()]


def _log_data(log: TemperatureLog) -> dict[str, object]:
    return {
        "interval_s": log.interval_s,
        "sensors": [
            {"identifier": sensor, "celsius": values.tolist()}
            for sensor, values in log.values.items()
        ],
    }


def _read_pairs(data: _Fields, key: str) -> dict[str, float]:
    return dict(
        data.many(key, lambda item: (item.text("identifier"), item.number("value")))
    )


def _step(data: _Fields) -> CoolingStep:
    return CoolingStep(
        tuple(_load(item) for item in data.items("loads")),
        _read_pairs(data, "percents"),
        _read_pairs(data, "temperatures"),
        data.flag("settled"),
    )


def _load(value: object) -> Load:
    match value:
        case "cpu" | "gpu" | "ram":
            return value
        case _:
            raise ValueError(f"{value} is not a load")


def _log(data: _Fields) -> TemperatureLog:
    return TemperatureLog(
        data.number("interval_s"),
        dict(
            data.many(
                "sensors",
                lambda item: (
                    item.text("identifier"),
                    np.array([_celsius(v) for v in item.items("celsius")], float),
                ),
            )
        ),
    )


def _celsius(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError("a temperature is not a number")
    return value
