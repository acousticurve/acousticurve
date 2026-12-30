"""How warm each NVIDIA graphics card may get, by what the driver says."""

import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

_WAITS_S = 10.0
_BELIEVABLE_C = (75.0, 105.0)
_CARD = re.compile(r"^GPU [0-9A-F]+:.*$", re.MULTILINE | re.IGNORECASE)
_NAME = re.compile(r"^\s*Product Name\s*:\s*(.*\S)\s*$", re.MULTILINE)
_LINE = re.compile(r"^\s*(GPU [^:]*?)\s*:\s*(-?\d+(?:\.\d+)?) C\s*$", re.MULTILINE)


@dataclass(frozen=True)
class Card:
    name: str
    limit_c: float | None
    """From this on, the driver slows the card down. None if it does not say."""


def nvidia_cards() -> tuple[Card, ...]:
    """All that the driver has. Empty without one."""
    program = shutil.which("nvidia-smi")
    if program is None:
        return ()
    try:
        said = subprocess.run(
            [program, "-q"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_WAITS_S,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except OSError, subprocess.TimeoutExpired:
        return ()
    return cards_in(said.stdout) if said.returncode == 0 else ()


def cards_in(said: str) -> tuple[Card, ...]:
    _, *each = _CARD.split(said)
    named = [(_NAME.search(one), one) for one in each]
    return tuple(Card(n[1] if n else "", limit_in(one)) for n, one in named)


def limit_in(said: str) -> float | None:
    """Newer cards only say how far they are from it, which is called T.Limit."""
    values = {name: float(value) for name, value in _LINE.findall(said)}
    limit = values.get("GPU Max Operating Temp")
    if limit is None:
        now = values.get("GPU Current Temp")
        left = values.get("GPU Current T.Limit Temp", values.get("GPU T.Limit Temp"))
        limit = None if now is None or left is None else float(round(now + left))
    lowest, highest = _BELIEVABLE_C
    return limit if limit is not None and lowest <= limit <= highest else None
