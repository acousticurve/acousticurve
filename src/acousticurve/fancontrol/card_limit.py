"""How warm an NVIDIA graphics card may get, by what its driver says."""

import re
import shutil
import subprocess
import sys

_WAITS_S = 10.0
_BELIEVABLE_C = (75.0, 105.0)
_LINE = re.compile(r"^\s*(GPU [^:]*?)\s*:\s*(-?\d+(?:\.\d+)?) C\s*$", re.MULTILINE)


def nvidia_limit() -> float | None:
    """From this on, the driver slows the card down. None without an NVIDIA card, or if
    it does not say."""
    program = shutil.which("nvidia-smi")
    if program is None:
        return None
    try:
        said = subprocess.run(
            [program, "--id=0", "-q", "-d", "TEMPERATURE"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_WAITS_S,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    return limit_in(said.stdout)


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
