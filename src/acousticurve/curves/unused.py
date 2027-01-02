"""Which curves and helper sensors of a config nothing uses.

What is not understood counts as used: a fan whose curve is missing would run at any
speed, and a curve too many does no harm.
"""

from collections.abc import Collection, Iterator, Mapping

from .config import as_object, identifier, objects, section_name, section_of, text

_LABELS = ("Name", "NickName", "Identifier")
"""What an entry is called itself."""
_REFERENCES = ("SelectedTempSource", "SelectedFanCurves", "SelectedControl")
_KINDS = (*_REFERENCES, "Percent")
"""Each kind of curve that the app knows has one of these."""
_WITH_LABELS = ("CustomSensors", "FanSensors", "TemperatureSensors")


def used_curves(
    config: Mapping[str, object], also: Collection[str] = ()
) -> frozenset[str] | None:
    """Their names, in lower case. None if something in the config may name a curve in a
    way that the app does not know.

    Used is what any fan has, also one that is off or hidden, what anything else in the
    config names, such as a tray icon, and every curve that these are made of.
    also: names of more curves that are used.
    """
    section = section_of(config)
    parts = _parts(section)
    named = None if parts is None else _named(config, section, parts.keys())
    if parts is None or named is None:
        return None
    waiting = [*named, *(name.lower() for name in also)]
    used: set[str] = set()
    while waiting:
        name = waiting.pop()
        if name not in used:
            used.add(name)
            waiting += parts.get(name, ())
    return frozenset(used)


def unused_sensors(
    config: Mapping[str, object], these: Collection[str], needed: Collection[str] = ()
) -> frozenset[str]:
    """Those of these sensors that nothing in this config names, by identifier.

    needed: more that are used.
    """
    if used_curves(config) is None:
        return frozenset()
    section = section_of(config)
    sensors = objects(section, "CustomSensors")
    rest = {key: value for key, value in section.items() if key != "CustomSensors"}
    others = [*_texts({**config, section_name(config) or "": rest}), *needed]
    gone: set[str] = set()
    while True:
        unused = {
            name
            for one in sensors
            if (name := identifier(one)) in these
            and not any(name in text for text in others)
            and not any(
                name in _texts(other) for other in sensors if identifier(other) != name
            )
        }
        if not unused:
            return frozenset(gone)
        gone |= unused
        sensors = [one for one in sensors if identifier(one) not in unused]


def _parts(section: Mapping[str, object]) -> dict[str, set[str]] | None:
    """What each curve is made of."""
    curves = objects(section, "FanCurves")
    names = {text(curve, "Name").lower() for curve in curves}
    if "" in names:
        return None
    found: dict[str, set[str]] = {name: set() for name in names}
    for curve in curves:
        mixed = curve.get("SelectedFanCurves")
        if not any(kind in curve for kind in _KINDS) or not (
            mixed is None or (isinstance(mixed, list) and all(map(_is_named, mixed)))
        ):
            return None
        for key, value in curve.items():
            if key in ("Name", "Points"):
                continue
            texts = {one.lower() for one in _texts(value)}
            if key not in _REFERENCES and not texts <= names:
                return None
            found[text(curve, "Name").lower()] |= texts & names
    return found


def _named(
    config: Mapping[str, object], section: Mapping[str, object], names: Collection[str]
) -> set[str] | None:
    """The curves that anything but a curve names."""
    found: set[str] = set()
    inside: list[object] = []
    for control in objects(section, "Controls"):
        chosen = control.pop("SelectedFanCurve", None)
        if not identifier(control) or (chosen and not _is_named(chosen)):
            return None
        found.add(text(as_object(chosen), "Name").lower())
        inside.append(_without_labels(control))
    for key, value in section.items():
        if key in _WITH_LABELS:
            inside += map(_without_labels, objects(section, key))
        elif key not in ("Controls", "FanCurves"):
            inside.append({key: value})
            words = {one.lower() for one in _texts(value)} - {*names}
            if any(name in word for name in names for word in words):
                return None
    outside = {k: v for k, v in config.items() if k != section_name(config)}
    if any(_may_name_curves(one, names) for one in (*inside, outside)):
        return None
    texts = {one.lower() for entry in inside for one in _texts(entry)}
    # Nobody knows how a tray icon would name one.
    around = [one.lower() for one in _texts(outside)]
    found |= {name for name in names if name in texts or any(name in t for t in around)}
    return found - {""}


def _is_named(reference: object) -> bool:
    return isinstance(reference, dict) and "Name" in reference


def _may_name_curves(value: object, names: Collection[str]) -> bool:
    """Whether a field about curves has something else than a name of one."""
    if isinstance(value, list):
        return any(_may_name_curves(one, names) for one in value)
    if not isinstance(value, dict):
        return False
    return any(
        _may_name_curves(one, names)
        or (
            "curve" in str(key).lower()
            and bool(one)
            and one is not True
            and not any(text.lower() in names for text in _texts(one))
        )
        for key, one in value.items()
    )


def _without_labels(entry: Mapping[str, object]) -> dict[str, object]:
    return {key: value for key, value in entry.items() if key not in _LABELS}


def _texts(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for one in value.values():
            yield from _texts(one)
    elif isinstance(value, list):
        for one in value:
            yield from _texts(one)
