"""How hot a CPU or GPU may get, where only people can find out."""

from collections.abc import Sequence

from ..fancontrol.maximum import CPU_TYPED_C, GPU_TYPED_C, maker_of
from ..fancontrol.model import Temperature
from ..fancontrol.warmth import separate_gpus
from ..units import format_temperature
from .cooling_limits import highest_limit, lead_of
from .pages import MaximumQuestion, Message

_BOUNDS_C = {"CPU": CPU_TYPED_C, "GPU": GPU_TYPED_C}


def ask_for_maximums(
    temperatures: Sequence[Temperature], *, fahrenheit: bool
) -> tuple[MaximumQuestion, ...]:
    """Not for a GPU that is a part of the CPU: no load heats it by itself."""
    questions: list[MaximumQuestion] = []
    for part, (lowest, highest) in _BOUNDS_C.items():
        lead = lead_of(temperatures, part)
        if lead is None or (part == "GPU" and not separate_gpus([lead])):
            continue
        if lead.maximum_c is not None and not lead.maximum_entered:
            continue
        maker, page = maker_of(lead.identifier)
        entered = lead.maximum_c
        most = format_temperature(highest_limit(lead), fahrenheit=fahrenheit)
        message = Message(
            "unknown",
            f"The maximum temperature of your {part} is not known.",
            f"{device_name(lead)} does not report it, and it is not in AcoustiCurve's "
            f"list. Until you enter it, you can set its limit to at most {most}."
            + (
                " Do not enter the maximum of the hot spot or junction, which is a "
                "hotter sensor."
                if part == "GPU"
                else ""
            ),
        )
        if entered is not None:
            message = Message(
                "none", f"You entered {entered:g} °C as the maximum of your {part}."
            )
        questions.append(
            MaximumQuestion(
                part, message, int(lowest), int(highest), entered, maker, page
            )
        )
    return tuple(questions)


def device_name(temperature: Temperature) -> str:
    """What its maximum is saved for."""
    return temperature.device or temperature.name
