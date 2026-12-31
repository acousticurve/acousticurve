"""Saved results as short, structured facts, read from the app's folder.

The MCP server reads them itself, also while the window is open: a large result then
costs the window nothing. It never writes there.

Every number says in its key what it is and in which unit. The sentences are those that
the window shows, so that nobody reads two different answers.
"""

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from itertools import chain
from pathlib import Path
from typing import Literal

from ..analysis import FanResult
from ..curves.few_cores import on_few_cores
from ..fancontrol.warmth import part_of
from ..measure.cooling_model import CoolingResult, less_load
from ..measure.cooling_resume import FULL
from ..measure.cooling_store import load_cooling
from ..profile.store import Profile, load_profile
from ..ui.cooling_results import (
    answer,
    checked_message,
    ended_early,
    few_cores_message,
    finding,
    finding_text,
    is_whole,
    notes,
)
from ..ui.loudness import fan_loudness, hidden_where, within
from ..ui.pages import Message
from ..ui.results import judge, results_page
from .protocol import RefusedError, reason

_logger = logging.getLogger(__name__)

type Kind = Literal["sound", "cooling"]
type Facts = dict[str, object]

_NAMES: Mapping[Kind, tuple[str, ...]] = {
    "sound": ("Results *.json", "sound-test-*.json"),
    "cooling": ("Cooling *.json",),
}
_NO_DBA = (
    "Not known. It needs a measurement microphone with its calibration file, and "
    "the input volume at 100%."
)


@dataclass(frozen=True)
class _File:
    name: str
    kind: Kind
    at: datetime
    path: Path


def list_results(folder: Path) -> Facts:
    """The newest first."""
    listed: list[Facts] = [
        {
            "name": file.name,
            "kind": f"{file.kind} test",
            "measured": file.at.isoformat(" ", "minutes"),
        }
        for file in _files(folder, "sound") + _files(folder, "cooling")
    ]
    listed.sort(key=lambda one: str(one["measured"]), reverse=True)
    return {"results": listed}


def sound_result(folder: Path, name: str | None, *, values: bool) -> Facts:
    """name: None for the newest. values: also every speed of every fan."""
    file = _find(folder, "sound", name)
    try:
        profile = load_profile(file.path)
    except (OSError, ValueError) as error:
        raise _unreadable(error) from error
    page = results_page(profile, date.today())
    texts = {row.index: row for row in page.rows}
    fans: list[Facts] = []
    for index, fan in enumerate(profile.fans):
        about = _fan(profile, fan, values=values)
        row = texts.get(index)
        if row is not None:
            about["title"], about["text"] = row.title, row.text
        fans.append(about)
    return {
        "name": file.name,
        "measured": file.at.isoformat(" ", "minutes"),
        "title": page.title,
        "text": page.text,
        "messages": [_said(message) for message in page.messages],
        "microphone": {
            "name": profile.microphone,
            "kind": profile.microphone_kind,
            "calibrated": profile.calibration is not None,
        },
        "about_dba": "Estimated."
        if profile.dba_offset_db is not None
        else f"dB(A): {_NO_DBA}",
        "loudest": page.loudest,
        "levels_compare_between_fans": profile.loudness_compares,
        "fans": fans,
        "fans_not_finished": [fan.name for fan in profile.remaining],
        "pairs_that_ran_together": _pairs(profile),
    }


def _pairs(profile: Profile) -> list[Facts]:
    names = {fan.identifier: fan.name for fan in profile.fans}
    return [
        {
            "speeds_percent": {
                names.get(fan, fan): percent
                for fan, percent in zip(pair.fans, pair.percents, strict=True)
            },
            "pulse": pair.pulses,
            "pulse_only_faintly": pair.is_faint,
            "times_a_second": None if pair.rate_hz is None else round(pair.rate_hz, 1),
        }
        for pair in profile.pairs
    ]


def cooling_result(folder: Path, name: str | None, *, values: bool) -> Facts:
    """name: None for the newest. values: also every step."""
    file = _find(folder, "cooling", name)
    try:
        result = load_cooling(file.path)
    except (OSError, ValueError) as error:
        raise _unreadable(error) from error
    whole = is_whole(result)
    title, text = "The test is not finished", ended_early(result)
    if whole:
        title, text = answer(result, fahrenheit=False)
    found: Facts = {
        "name": file.name,
        "measured": file.at.isoformat(" ", "minutes"),
        "test": "full" if len(result.plan.loads) > 1 else "quick",
        "finished": whole,
        "title": title,
        "text": text,
        "new_speeds_tried_together": bool(result.checked),
        "about_new_speeds": _said(checked_message(result, fahrenheit=False))
        if whole
        else "",
        "speeds_that_were_confirmed_percent": {
            result.fans.get(fan, fan): percent
            for fan, percent in result.checked.items()
        },
        "limits": [
            {
                "id": sensor,
                "name": result.names.get(sensor, sensor),
                "part": part_of(result.temperature(sensor)).name,
                "limit_c": limit,
            }
            for sensor, limit in result.limits.items()
        ],
        "load_percent": {
            load: round(100 * result.load_shares.get(load, 1.0))
            for load in dict.fromkeys(chain(*result.plan.loads))
        },
        "less_load": less_load(result.load_shares),
        "fans": [_cooled(result, fan) for fan in result.plan.fans],
        "a_few_busy_cores": _on_few_cores(result),
        "notes": list(notes(result)),
    }
    if values:
        found["steps"] = [
            {
                "loads": list(step.loads),
                "slower_fan": None
                if step.fan is None
                else result.fans.get(step.fan, step.fan),
                "speeds_percent": {
                    result.fans.get(fan, fan): p for fan, p in step.percents.items()
                },
                "measured_c": {
                    result.names.get(sensor, sensor): round(c, 1)
                    for sensor, c in step.temperatures.items()
                },
                "settled": step.settled,
                "all_new_speeds_together": step in result.checks,
            }
            for step in (*result.steps, *result.checks)
        ]
    return found


def _on_few_cores(result: CoolingResult) -> Facts | str:
    if result.few_cores is None:
        return "Not tested."
    found = on_few_cores(result)
    if found is None:
        return (
            "The CPU does not get hotter with a few busy cores than with all of them."
        )
    about = few_cores_message(result, fahrenheit=False)
    return {
        "busy_cores": found.cores,
        "cpu_c_with_all_fans_at_100_percent": round(found.reached_c, 1),
        "stopped_before_it_was_as_hot_as_it_gets": found.hotter_c is None,
        "hotter_than_with_all_cores_busy_by_c": None
        if found.hotter_c is None
        else round(found.hotter_c, 1),
        "limit_c": found.limit_c,
        "new_speeds_confirmed_for_this": found.checked is True,
        "text": "" if about is None else _said(about),
    }


def known_fans(folder: Path) -> Facts:
    """While nobody can ask FanControl."""
    file = _find(folder, "sound", None)
    try:
        profile = load_profile(file.path)
    except (OSError, ValueError) as error:
        raise _unreadable(error) from error
    tested = [(fan.identifier, fan.name) for fan in profile.fans]
    left = [(fan.identifier, fan.name) for fan in profile.remaining]
    return {
        "from_result": file.name,
        "fans": [{"id": fan, "name": name} for fan, name in (*tested, *left)],
    }


def known_temperatures(folder: Path) -> Facts:
    found = cooling_result(folder, None, values=False)
    return {"from_result": found["name"], "temperatures": found["limits"]}


def _fan(profile: Profile, fan: FanResult, *, values: bool) -> Facts:
    judged = judge(fan)
    about: Facts = {
        "id": fan.identifier,
        "name": fan.name,
        "verdict": {
            "hums": "hums",
            "pulses": "pulses",
            "fine": "no hum found",
            "unknown": "inconclusive",
        }[judged.verdict],
        "why_inconclusive": judged.reason,
        "hums": [
            {
                "from_percent": hum.low_percent,
                "to_percent": hum.high_percent,
                "from_rpm": hum.low_rpm,
                "to_rpm": hum.high_rpm,
            }
            for hum in fan.bad
        ],
        "masked_by_background_noise": hidden_where(fan) or "at no speed",
        "loudness": fan_loudness(profile, fan),
    }
    if values:
        # A fan that was not tested alone is compared with those that kept running.
        about["db_compared_with"] = (
            "background noise" if fan.alone else "the other fans"
        )
        about["speeds"] = _speeds(profile, fan, judged.hums)
    return about


def _speeds(
    profile: Profile, fan: FanResult, hums: Sequence[tuple[float, float]]
) -> list[Facts]:
    room, offset = profile.room_db, profile.dba_offset_db
    if not profile.loudness_compares:
        room = offset = None
    return [
        {
            "percent": step.percent,
            "rpm": step.rpm,
            "db_above": None if room is None else round(step.level_db - room, 1),
            "estimated_dba": None
            if offset is None
            else round(step.level_db + offset, 1),
            "masked_by_background_noise": step.at_background,
            "hums": within(step.percent, list(hums)),
            "disturbed": not step.steady,
        }
        for step in fan.steps
    ]


def _cooled(result: CoolingResult, fan: str) -> Facts:
    found = finding(result, fan)
    return {
        "id": fan,
        "name": result.fans.get(fan, fan),
        "text": finding_text(found, fahrenheit=False) or "Not measured yet.",
        "warmer": [
            {
                "part": one.part,
                "warmer_by_c": round(one.degrees, 1),
                "with_this_fan_at_percent": one.percent,
                "than_with_this_fan_at_percent": FULL if one.than is None else one.than,
                "with_the_other_fans_at_percent": one.others,
                "settled": one.settled,
            }
            for one in found.warmer
        ],
        "too_close_to_the_limit": [
            {
                "part": hot.part,
                "at_percent": hot.percent,
                "with_the_other_fans_at_percent": hot.others,
            }
            for hot in found.too_hot
        ],
    }


def _find(folder: Path, kind: Kind, name: str | None) -> _File:
    """name: only one of the list, so it cannot lead out of the folder."""
    files = _files(folder, kind)
    if not files:
        raise RefusedError(f"There is no saved result of a {kind} test yet.")
    if name is None:
        return files[0]
    found = next((file for file in files if file.name == name), None)
    if found is None:
        raise RefusedError(
            f"There is no saved result of a {kind} test with this name. list_results "
            "has the names."
        )
    return found


def _files(folder: Path, kind: Kind) -> list[_File]:
    """The newest first."""
    found: list[_File] = []
    for path in (p for pattern in _NAMES[kind] for p in folder.glob(pattern)):
        try:
            at = datetime.fromtimestamp(path.stat().st_mtime)
            if kind == "sound":
                at = _measured(path) or at
        except OSError, ValueError, OverflowError, RecursionError:
            continue  # damaged, or gone by now
        found.append(_File(path.stem, kind, at, path))
    return sorted(found, key=lambda file: file.at, reverse=True)


def _measured(path: Path) -> datetime | None:
    data: object = json.loads(path.read_text(encoding="utf-8"))
    at = dict(data).get("measured") if isinstance(data, dict) else None
    if not isinstance(at, str):
        return None
    when = datetime.fromisoformat(at)
    # The app leaves none, but one with a time zone does not compare with the others.
    return when if when.tzinfo is None else when.astimezone().replace(tzinfo=None)


def _unreadable(error: OSError | ValueError) -> RefusedError:
    if not isinstance(error, OSError):
        return RefusedError(str(error))
    _logger.warning("A result cannot be read: %s", error)
    return RefusedError(f"The file of the result cannot be read: {reason(error)}")


def _said(message: Message) -> str:
    return f"{message.fact} {message.text}".strip()
