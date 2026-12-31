import pytest

from acousticurve.fancontrol.board import BoardKind, board_kind, is_board, own_name
from acousticurve.fancontrol.model import Temperature
from acousticurve.fancontrol.warmth import part_of


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        # From LibreHardwareMonitor, on boards of Gigabyte, MSI, ASUS and ASRock.
        ("VRM MOS", "VRM"),
        ("VSoC MOS", "VRM"),
        ("MOS", "VRM"),
        ("VRM", "VRM"),
        ("VRM SOC", "VRM"),
        ("VREG", "VRM"),
        ("MOS CPU", "VRM"),
        # Names that other programs or people use.
        ("VRM1", "VRM"),
        ("VRM_1", "VRM"),
        ("CPU_VRM", "VRM"),
        ("CPU VRM Out", "VRM"),
        ("CPU VR", "VRM"),
        ("VRMs", "VRM"),
        ("MOSFET 1", "VRM"),
        ("VRMMOS", "VRM"),
        ("PCH1", "chipset"),
        ("PCH_1", "chipset"),
        ("PCH_CPU", "CPU"),
        ("M2_1", "M.2"),
        ("Drive R", "other"),
        ("PCH", "chipset"),
        ("Chipset", "chipset"),
        ("Chipset #2", "chipset"),
        ("PCH Chip", "chipset"),
        ("Southbridge", "chipset"),
        ("PCH CPU", "CPU"),
        ("PCH Chip CPU Max", "CPU"),
        ("CPU", "CPU"),
        ("CPU Socket", "CPU"),
        ("CPU (PECI)", "CPU"),
        ("PECI 0 Calibrated", "CPU"),
        ("CPUTIN", "CPU"),
        ("M2 #1", "M.2"),
        ("M.2", "M.2"),
        ("PCIe x16", "PCIe"),
        ("PCI-E 1", "PCIe"),
        ("System #1", "case"),
        ("System2", "case"),
        ("Motherboard", "case"),
        ("Temperature #3", "other"),
        ("Auxiliary", "other"),
        ("External #2", "other"),
        ("T_Sensor", "other"),
        ("Water In", "other"),
        ("PCH MCH", "other"),
        ("AUX 0", "other"),
    ],
)
def test_a_name_is_only_taken_for_what_it_says(name: str, kind: BoardKind) -> None:
    assert board_kind(name) == kind


def shown(name: str, own: str = "") -> Temperature:
    return Temperature("/lpc/it8696e/temperature/4", name, 80, own_name=own)


@pytest.mark.parametrize(
    ("temperature", "part", "in_text", "known"),
    [
        (shown("Some X870E VRM MOS", "VRM MOS"), "VRM", "the VRM", True),
        (shown("Some X870E PCH", "PCH"), "Chipset", "the chipset", True),
        (shown("X PCIe x16", "PCIe x16"), "PCIe x16 slot", "PCIe x16 slot", False),
        (
            shown("X Temperature #3", "Temperature #3"),
            "Temperature #3 (board sensor)",
            "Temperature #3 (board sensor)",
            False,
        ),
        (
            shown("X System #1", "System #1"),
            "System #1 (board sensor)",
            "System #1 (board sensor)",
            False,
        ),
        # People can say what the board does not.
        (shown("VRM", "Temperature #3"), "VRM", "the VRM", True),
        (shown("CPU_VRM", "Temperature #3"), "VRM", "the VRM", True),
        (shown("PCH1", "Temperature #3"), "Chipset", "the chipset", True),
        (shown("Fan VRM", "CPU"), "VRM", "the VRM", True),
        (shown("Behind the door", "Temperature #3"), "Behind the door", None, False),
        # A name that people gave it does not hide what it is.
        (shown("Hot corner", "VRM MOS"), "VRM", "the VRM", True),
        # An older result only has the whole name.
        (shown("Gigabyte X870E AORUS PRO VRM MOS"), "VRM", "the VRM", True),
        (shown("Gigabyte X870E AORUS PRO PCIe x4"), "PCIe x4 slot", None, False),
    ],
)
def test_board_sensors_are_parts(
    temperature: Temperature, part: str, in_text: str | None, *, known: bool
) -> None:
    found = part_of(temperature)
    assert (found.name, found.in_text) == (part, in_text or part)
    assert found.known is known and found.source is None


def test_the_boards_view_of_the_cpu_is_no_second_cpu() -> None:
    found = part_of(shown("Some X870E CPU", "CPU"))
    assert found.is_hidden and found.source is None and not found.known
    assert not part_of(shown("Some X870E PCH", "PCH")).is_hidden


def test_only_the_boards_own_chips_count_as_the_board() -> None:
    assert is_board("/lpc/it8696e/temperature/0") and is_board("/lpc/ec/temperature/1")
    assert not is_board("/amdcpu/0/temperature/2")
    assert part_of(Temperature("Plugin/1", "VRM", 80)).name == "VRM"
    assert not part_of(Temperature("Plugin/1", "VRM", 80)).known


@pytest.mark.parametrize(
    ("full", "own"),
    [
        ("Gigabyte X870E AORUS PRO System #1", "System #1"),
        ("ASUS System Product Name Temperature #2", "Temperature #2"),
        ("MSI MAG B650 TOMAHAWK CPU Socket", "CPU Socket"),
        ("Embedded Controller T Sensor", "T Sensor"),
        ("My own name", "My own name"),
    ],
)
def test_the_name_of_the_board_is_left_out(full: str, own: str) -> None:
    assert own_name(full) == own
