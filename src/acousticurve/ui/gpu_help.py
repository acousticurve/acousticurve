"""What to do before a separate GPU can be tested, step by step."""

from collections.abc import Mapping
from dataclasses import dataclass

from .pages import Message, StepOfTest

NOT_SEEN: Mapping[str, str] = {
    "source": "FanControl is not set to read your GPU.",
    "temperature": "FanControl shows no GPU temperature.",
    "sensor": "The selected sensor does not show your GPU.",
    "load": "Your GPU cannot be put under load.",
}
STILL: Mapping[str, str] = {
    "source": "FanControl is still not set to read your GPU.",
    "temperature": "FanControl still shows no GPU temperature.",
    "load": "Your GPU still cannot be put under load.",
}

_WHY = (
    "Your PC has a separate GPU. Without its temperature, AcoustiCurve cannot tell "
    "which fans it needs, so there is no cooling test and there are no new curves. The "
    "sound test still works."
)
_NO_LOAD = (
    "Your PC has a separate GPU. Without this load, the new speeds would never be "
    "tried with the heat of a game, so there is no cooling test and there are no new "
    "curves. The sound test still works."
)
_ON_PURPOSE = Message(
    "unknown",
    "Did you turn the GPU off in FanControl on purpose?",
    "For the test and the new curves, FanControl only has to read the GPU temperature. "
    "It does not have to control the GPU fans. You can turn the source off again, but "
    "then load your own config first: the new curves need the GPU temperature.",
)


@dataclass(frozen=True)
class GpuHelp:
    title: str
    text: str
    steps: tuple[StepOfTest, ...]
    messages: tuple[Message, ...] = ()
    explained_in: str = "fancontrol-settings"
    """The page of docs/ that says more."""


def _step(title: str, text: str) -> StepOfTest:
    return StepOfTest(title, text, "")


_RESTART = _step("Restart FanControl", "Close it completely, then start it again.")
_LOOK = _step(
    "Look at your temperatures, fans and curves",
    "FanControl has to show the GPU temperature now. Check that your fans and curves "
    "are still there. A fan can have a different name in another source, and a curve "
    "that used the old one has to be assigned again.",
)
_SAVE = _step("Save the config in FanControl", "The test uses the saved config.")
_AGAIN = _step(
    "Press Check again",
    "AcoustiCurve looks for the GPU again. You do not have to restart it.",
)
_UPDATE = "Get the latest one from NVIDIA, AMD or Intel, then restart the PC."

_HELP: Mapping[str, GpuHelp] = {
    "source": GpuHelp(
        NOT_SEEN["source"].rstrip("."),
        _WHY,
        (
            _step(
                "Turn on a GPU source",
                "In FanControl's settings, turn on GPU, or NvAPI for NVIDIA, or ADLX "
                "for AMD. You only need one of them.",
            ),
            _RESTART,
            _LOOK,
            _SAVE,
            _AGAIN,
        ),
        (_ON_PURPOSE,),
    ),
    "temperature": GpuHelp(
        NOT_SEEN["temperature"].rstrip("."),
        f"A GPU source is turned on in FanControl, but it shows no temperature. {_WHY}",
        (
            _step(
                "Try another GPU source",
                "In FanControl's settings, turn on another one: GPU, or NvAPI for "
                "NVIDIA, or ADLX for AMD. You only need one that works.",
            ),
            _RESTART,
            _LOOK,
            _step("If there is still no temperature, update the GPU driver", _UPDATE),
            _SAVE,
            _AGAIN,
        ),
    ),
    "sensor": GpuHelp(
        NOT_SEEN["sensor"].rstrip("."),
        "The cooling test put your GPU under load and compared that sensor with it. "
        "They do not match, so the test stopped.",
        (
            _step(
                "Select another sensor below",
                "It has to show the temperature of the GPU chip, not of the case or "
                "the motherboard.",
            ),
            _step(
                "Or turn on a GPU source in FanControl",
                "In FanControl's settings, turn on GPU, or NvAPI for NVIDIA, or ADLX "
                "for AMD. Then restart FanControl and select None of these.",
            ),
        ),
    ),
    "load": GpuHelp(
        NOT_SEEN["load"].rstrip("."),
        _NO_LOAD,
        (_step("Update the GPU driver", _UPDATE), _AGAIN),
        explained_in="",
    ),
}


def help_with(missing: str) -> GpuHelp | None:
    return _HELP.get(missing)
