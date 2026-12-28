"""Read a FanControl config, whose values may be of any type."""

import json
from collections.abc import Mapping
from pathlib import Path

from .model import FanControlError


def read_config(path: Path) -> dict[str, object]:
    try:
        config = as_object(json.loads(path.read_text(encoding="utf-8-sig")))
    except FileNotFoundError as error:
        raise FanControlError(
            "FanControl has not saved its settings yet. Save them once in FanControl, "
            "then try again."
        ) from error
    except (OSError, ValueError) as error:
        raise FanControlError(
            f"Your FanControl config {path.name} could not be read."
        ) from error
    if "FanControl" not in config:
        raise FanControlError(f"{path.name} does not look like a FanControl config.")
    return config


def as_object(value: object) -> dict[str, object]:
    """A copy; empty when the value is no object."""
    if not isinstance(value, dict):
        return {}
    return {str(key): item for key, item in value.items()}


def section(parent: Mapping[str, object], key: str) -> dict[str, object]:
    return as_object(parent.get(key))


def objects(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    return [as_object(item) for item in value]


def text(parent: Mapping[str, object], key: str) -> str | None:
    """None also when it is empty."""
    value = parent.get(key)
    return value if isinstance(value, str) and value else None
