"""Reading FanControl's config, whose parts may be missing or of another shape."""

import math
from collections.abc import Mapping

SECTIONS = ("FanControl", "Main")
"""Where the fans and curves are; older versions used the second name."""


def as_object(value: object) -> dict[str, object]:
    """A shallow copy, empty when it is no object."""
    if not isinstance(value, Mapping):
        return {}
    return {str(key): item for key, item in value.items()}


def objects(section: Mapping[str, object], key: str) -> list[dict[str, object]]:
    items = section.get(key)
    if not isinstance(items, list):
        return []
    return [as_object(item) for item in items]


def section_name(config: Mapping[str, object]) -> str | None:
    return next((name for name in SECTIONS if as_object(config.get(name))), None)


def section_of(config: Mapping[str, object]) -> dict[str, object]:
    name = section_name(config)
    return {} if name is None else as_object(config.get(name))


def without_hiding(value: object) -> object:
    """The same without which cards FanControl shows. That changes no fan."""
    if isinstance(value, dict):
        shown = ("IsHidden", "ShowHiddenCards")
        return {k: without_hiding(v) for k, v in value.items() if k not in shown}
    if isinstance(value, list):
        return [without_hiding(item) for item in value]
    return value


def text(item: Mapping[str, object], key: str) -> str:
    value = item.get(key)
    return value if isinstance(value, str) else ""


def number(item: Mapping[str, object], key: str, otherwise: float = 0.0) -> float:
    value = item.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return otherwise
    return float(value) if math.isfinite(value) else otherwise


def identifier(value: object) -> str:
    """Of an entry that refers to a sensor, such as SelectedTempSource."""
    return text(as_object(value), "Identifier")
