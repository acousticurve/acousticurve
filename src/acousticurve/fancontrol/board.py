"""What the names of a motherboard's own temperature sensors tell.

LibreHardwareMonitor has a table of names for each board that it knows, such as
"VRM MOS" and "PCH" for those of Gigabyte. For all others it only numbers them.
"""

import re
from typing import Literal

type BoardKind = Literal["VRM", "chipset", "M.2", "PCIe", "case", "CPU", "other"]
"""other: the name does not tell, and nobody should guess."""


def _word(pattern: str) -> str:
    """Also with a number or an underscore beside it, as in "CPU_VRM1"."""
    return rf"(?<![A-Z]){pattern}(?![A-Z])"


_BOARD = re.compile(r"^/lpc/")
_KINDS: tuple[tuple[str, BoardKind], ...] = (
    (_word(r"(VR|VRMs?|(VRM)?MOS(FETs?)?|VREG)"), "VRM"),
    # What the chipset says of the CPU is not its own temperature.
    (_word(r"(PCH(?![ _](Chip )?CPU|[ _]MCH)|Chipset|(North|South)bridge)"), "chipset"),
    (r"(?<![A-Z])CPU|" + _word("PECI"), "CPU"),
    (_word(r"M\.?2"), "M.2"),
    (r"(?<![A-Z])PCI-?E", "PCIe"),
    (_word(r"(System|Motherboard|SYSTIN)"), "case"),
)
_OWN_NAME = re.compile(
    r"\b(VRM|VSoC|MOS|VREG|PCH|Chipset|Northbridge|Southbridge|CPU|PECI|M\.?2|PCI-?E"
    r"|System(?! (Product|Manufacturer))|Motherboard|Temperature|Auxiliary|External"
    r"|Thermistor|T[ _-]?Sensor|Water|Virtual|Probe|DIMM)(?=\b|\d|_).*$",
    re.IGNORECASE,
)


FIRST_LIMIT_C = 90.0
"""In the cooling test, of a part of the board whose maximum is known. The most that the
BIOS of a Gigabyte board warns about for its voltage regulators."""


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
