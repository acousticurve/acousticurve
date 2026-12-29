"""What the window leaves in its folder for the MCP server: whether assistants may
connect, and where.

Only the standard library: the server has to start quickly.
"""

import json
import logging
import os
import re
import secrets
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path

HOW_TO_ALLOW = (
    "AcoustiCurve does not let AI assistants connect. The person at this PC can change "
    'that: open AcoustiCurve, go to Settings and turn on "Let AI assistants connect '
    '(MCP)".'
)
SETTINGS = "settings.json"
_SETTING = "assistants"
_WHERE = "assistant.json"
_NAME = re.compile(r"acousticurve-[0-9a-f]{32}")

_logger = logging.getLogger(__name__)


def is_allowed(folder: Path) -> bool:
    return _read(folder / SETTINGS).get(_SETTING) is True


def new_name() -> str:
    """For the pipe. Windows lets any user wait under a name that is still free, and
    whoever connects would then talk to them. So nobody may be able to guess it."""
    return f"acousticurve-{secrets.token_hex(16)}"


def leave_name(folder: Path, name: str) -> None:
    file = folder / _WHERE
    partial = file.with_name(f"{file.name}.tmp")
    partial.write_text(json.dumps({"pipe": name}), encoding="utf-8")
    os.replace(partial, file)


def forget_name(folder: Path) -> None:
    with suppress(OSError):
        (folder / _WHERE).unlink(missing_ok=True)


def pipe_name(folder: Path) -> str | None:
    """None if no window waits, as far as the folder tells. One that crashed may have
    left its name.

    Only a name like ours: a path in this file could lead to another computer.
    """
    name = _read(folder / _WHERE).get("pipe")
    return name if isinstance(name, str) and _NAME.fullmatch(name) else None


def _read(file: Path) -> Mapping[object, object]:
    try:
        data: object = json.loads(file.read_text(encoding="utf-8"))
    except OSError, ValueError, RecursionError:
        return {}
    return dict(data) if isinstance(data, dict) else {}
