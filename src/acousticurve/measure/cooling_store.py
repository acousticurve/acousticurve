"""A cooling test's result on disk: one JSON file."""

import json
import math
import os
from collections.abc import Mapping
from pathlib import Path

import numpy as np

from ..profile.json_object import JsonObject
from .cooling_model import (
    CoolingResult,
    CoolingStep,
    HeatSource,
    Load,
    TemperatureLog,
)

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
                "power_w": _pairs(step.power_w),
                "steady": step.steady,
            }
            for step in result.steps
        ],
        "everyday": [_log_data(result.everyday)],
        "load_rises": [_log_data(rise) for rise in result.load_rises],
        "notes": list(result.notes),
    }
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(json.dumps(data) + "\n", encoding="utf-8")
    os.replace(partial, path)


def load_cooling(path: Path) -> CoolingResult:
    try:
        data = JsonObject(json.loads(path.read_text(encoding="utf-8")))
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
            [str(note) for note in data.items("notes")],
        )
    except (TypeError, ValueError) as error:
        raise ValueError(f"cannot read {path.name}: {error}") from error


def _pairs[K: str](values: Mapping[K, float]) -> list[dict[str, object]]:
    return [{"identifier": key, "value": value} for key, value in values.items()]


def _log_data(log: TemperatureLog) -> dict[str, object]:
    return {
        "interval_s": log.interval_s,
        "sensors": [
            {"identifier": sensor, "celsius": values.tolist()}
            for sensor, values in log.values.items()
        ],
        "power": [
            {
                "identifier": source,
                "watts": [None if math.isnan(w) else w for w in watts.tolist()],
            }
            for source, watts in log.power_w.items()
        ],
    }


def _read_pairs(data: JsonObject, key: str) -> dict[str, float]:
    return dict(
        data.many(key, lambda item: (item.text("identifier"), item.number("value")))
    )


def _step(data: JsonObject) -> CoolingStep:
    return CoolingStep(
        tuple(_load(item) for item in data.items("loads")),
        _read_pairs(data, "percents"),
        _read_pairs(data, "temperatures"),
        data.flag("settled"),
        {_source(k): watts for k, watts in _read_pairs(data, "power_w").items()},
        data.flag("steady"),
    )


def _load(value: object) -> Load:
    match value:
        case "cpu" | "gpu" | "ram":
            return value
        case _:
            raise ValueError(f"{value} is not a load")


def _source(value: str) -> HeatSource:
    match value:
        case "cpu" | "gpu":
            return value
        case _:
            raise ValueError(f"{value} does not report power")


def _log(data: JsonObject) -> TemperatureLog:
    return TemperatureLog(
        data.number("interval_s"),
        dict(
            data.many(
                "sensors",
                lambda item: (
                    item.text("identifier"),
                    np.array([_number(v) for v in item.items("celsius")], float),
                ),
            )
        ),
        dict(
            data.many(
                "power",
                lambda item: (
                    _source(item.text("identifier")),
                    np.array(
                        [
                            math.nan if watts is None else _number(watts)
                            for watts in item.items("watts")
                        ],
                        float,
                    ),
                ),
            )
        ),
    )


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError("a reading is not a number")
    return value
