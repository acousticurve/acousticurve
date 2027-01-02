"""A cooling test's result on disk: one JSON file."""

import json
import math
import os
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path

import numpy as np

from ..profile.json_object import JsonObject, unreadable
from .cooling_model import (
    CoolingResult,
    CoolingStep,
    CoolingTestPlan,
    FewCores,
    HeatSource,
    LeftOutStep,
    Load,
    PowerChange,
    TemperatureLog,
    WhyLeftOut,
)
from .cooling_step import MeasuredStep

FORMAT_VERSION = 2


def save_cooling(result: CoolingResult, path: Path) -> None:
    data = {
        "format_version": FORMAT_VERSION,
        "plan": [asdict(result.plan)],
        "fans": [
            {"identifier": fan, "name": name} for fan, name in result.fans.items()
        ],
        "temperatures": [
            {"identifier": sensor, "name": name, "limit_c": result.limits.get(sensor)}
            for sensor, name in result.names.items()
        ],
        "steps": [_step_data(step) for step in result.steps],
        "everyday": [_log_data(result.everyday)],
        "load_rises": [_log_data(rise) for rise in result.load_rises],
        "left_out": [
            {**asdict(left), "percents": _pairs(left.percents)}
            for left in result.left_out
        ],
        "notes": list(result.notes),
        "checks": [_step_data(step) for step in result.checks],
        "checked": _pairs(result.checked),
        "load_shares": _pairs(result.load_shares),
        "has_gpu": result.has_gpu,
        "gpu_sensor": result.gpu_sensor,
        "maximums": {"known": _pairs(result.maximums)},
        "few_cores": None
        if result.few_cores is None
        else _few_cores_data(result.few_cores),
        "own_names": [
            {"identifier": sensor, "name": name}
            for sensor, name in result.own_names.items()
        ],
        "sound_file": result.sound_file,
        "measured": result.measured,
    }
    partial = path.with_name(path.name + ".tmp")
    with partial.open("w", encoding="utf-8") as file:
        file.write(json.dumps(data) + "\n")
        file.flush()
        os.fsync(file.fileno())  # else a power cut may leave the new file empty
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
                item.optional_number("limit_c"),
            ),
        )
        (plan,) = data.many("plan", _plan)
        (everyday,) = data.many("everyday", _log)
        return CoolingResult(
            plan,
            dict(data.many("fans", lambda f: (f.text("identifier"), f.text("name")))),
            {sensor: name for sensor, name, _ in sensors},
            {sensor: limit for sensor, _, limit in sensors if limit is not None},
            data.many("steps", _step),
            everyday,
            data.many("load_rises", _log),
            data.many("left_out", _left_out),
            [str(note) for note in data.items("notes")],
            data.many("checks", _step),
            _read_pairs(data, "checked"),
            _read_shares(data, "load_shares"),
            data.flag("has_gpu"),
            data.text("gpu_sensor"),
            data.inner("maximums", lambda known: _read_pairs(known, "known")),
            data.optional("few_cores", _few_cores),
            dict(
                data.many("own_names", lambda s: (s.text("identifier"), s.text("name")))
            ),
            data.text("sound_file"),
            data.text("measured"),
        )
    except (TypeError, ValueError) as error:
        raise unreadable(path, error) from error


def _step_data(step: CoolingStep) -> dict[str, object]:
    more: dict[str, object] = {}
    if isinstance(step, MeasuredStep):
        more["measured"] = {
            "shares": _pairs(step.shares),
            "rpm": _pairs(step.rpm),
            "others": _pairs(step.others),
        }
    return {
        "loads": step.loads,
        "percents": _pairs(step.percents),
        "temperatures": _pairs(step.temperatures),
        "settled": step.settled,
        "power_w": _pairs(step.power_w),
        "steady": step.steady,
        "fan": step.fan,
        "asked": step.asked,
        "power_change": step.power_change,
        "part": step.part,
        **more,
    }


def _few_cores_data(few: FewCores) -> dict[str, object]:
    return {
        "loads": few.loads,
        "cores": few.cores,
        "sensors": few.sensors,
        "steps": [_step_data(step) for step in few.steps],
        "too_hot": few.too_hot,
        "reached_c": few.reached_c,
        "check": [] if few.check is None else [_step_data(few.check)],
    }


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


def _read_shares(data: JsonObject, key: str) -> dict[Load, float]:
    return dict(
        data.many(key, lambda i: (_load(i.text("identifier")), i.number("value")))
    )


def _few_cores(data: JsonObject) -> FewCores:
    return FewCores(
        _loads(data.items("loads")),
        data.integer("cores"),
        tuple(str(sensor) for sensor in data.items("sensors")),
        tuple(data.many("steps", _step)),
        data.text("too_hot"),
        data.number("reached_c"),
        next(iter(data.many("check", _step)), None),
    )


def _step(data: JsonObject) -> CoolingStep:
    step = CoolingStep(
        _loads(data.items("loads")),
        _read_pairs(data, "percents"),
        _read_pairs(data, "temperatures"),
        data.flag("settled"),
        {_source(k): watts for k, watts in _read_pairs(data, "power_w").items()},
        data.flag("steady"),
        data.optional_text("fan"),
        data.number("asked"),
        _power_change(data.text("power_change")),
        data.integer("part"),
    )
    if not data.has("measured"):  # with the CPU load on a few cores
        return step

    def measured(more: JsonObject) -> CoolingStep:
        return MeasuredStep(
            step.loads,
            step.percents,
            step.temperatures,
            step.settled,
            step.power_w,
            step.steady,
            step.fan,
            step.asked,
            step.power_change,
            step.part,
            _read_shares(more, "shares"),
            _read_pairs(more, "rpm"),
            _read_pairs(more, "others"),
        )

    return data.inner("measured", measured)


def _loads(value: object) -> tuple[Load, ...]:
    if not isinstance(value, list):
        raise TypeError("a set of loads is not a list")
    return tuple(_load(item) for item in value)


def _plan(data: JsonObject) -> CoolingTestPlan:
    return CoolingTestPlan(
        tuple(str(fan) for fan in data.items("fans")),
        tuple(_loads(item) for item in data.items("loads")),
        tuple(_number(percent) for percent in data.items("percents")),
        data.number("everyday_s"),
        data.number("longest_step_s"),
        tuple(_number(percent) for percent in data.items("shared")),
    )


def _left_out(data: JsonObject) -> LeftOutStep:
    return LeftOutStep(
        _loads(data.items("loads")),
        data.text("fan"),
        data.number("percent"),
        _why(data.text("why")),
        data.optional_text("sensor"),
        _read_pairs(data, "percents"),
        data.number("reached_c"),
        data.integer("part"),
    )


def _power_change(value: str) -> PowerChange:
    match value:
        case "none" | "own" | "disturbed":
            return value
        case _:
            raise ValueError(f"{value} is not a change of power")


def _why(value: str) -> WhyLeftOut:
    match value:
        case "too-warm" | "no-change":
            return value
        case _:
            raise ValueError(f"{value} is not a reason")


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
