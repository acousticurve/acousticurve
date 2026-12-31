"""What the names of a motherboard's own temperature sensors tell.

LibreHardwareMonitor has a table of names for each board that it knows, such as
"VRM MOS" and "PCH" for those of Gigabyte. For all others it only numbers them.
"""

import re
from typing import Literal

type BoardKind = Literal["VRM", "chipset", "M.2", "PCIe", "case", "CPU", "other"]
"""other: the name does not tell, and nobody should guess."""

_BOARD = re.compile(r"^/lpc/")
_KINDS: tuple[tuple[str, BoardKind], ...] = (
    (r"\bVRM\b|\bMOS(FETs?)?\b|\bVREG\b", "VRM"),
    # What the chipset says of the CPU is not its own temperature.
    (r"\bPCH\b(?! (Chip )?CPU| MCH)|\bChipset\b|\b(North|South)bridge\b", "chipset"),
    (r"\bCPU|\bPECI\b", "CPU"),
    (r"\bM\.?2\b", "M.2"),
    (r"\bPCI-?E", "PCIe"),
    (r"\bSystem(?=\b|\d)|\bMotherboard\b|\bSYSTIN\b", "case"),
)
_OWN_NAME = re.compile(
    r"\b(VRM|VSoC|MOS|VREG|PCH|Chipset|Northbridge|Southbridge|CPU|PECI|M\.?2|PCI-?E"
    r"|System(?! (Product|Manufacturer))|Motherboard|Temperature|Auxiliary|External"
    r"|Thermistor|T[ _-]?Sensor|Water|Virtual|Probe|DIMM)(?=\b|\d|_).*$",
    re.IGNORECASE,
)


def is_board(identifier: str) -> bool:
    """Read by a chip on the motherboard. Some boards list one that nothing is connected
    to, so any of these can be wrong."""
    return _BOARD.match(identifier) is not None


def board_kind(name: str) -> BoardKind:
    for pattern, kind in _KINDS:
        if re.search(pattern, name, re.IGNORECASE):
            return kind
    return "other"


def own_name(full_name: str) -> str:
    """Without the name of the board before it. For results that did not save it."""
    found = _OWN_NAME.search(full_name)
    return found.group() if found else full_name
