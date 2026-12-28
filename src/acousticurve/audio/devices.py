"""The microphones Windows offers."""

from dataclasses import dataclass


@dataclass(frozen=True)
class InputDevice:
    index: int
    name: str
    channels: int
    default_rate: int


def list_inputs() -> list[InputDevice]:
    """Each microphone once, through WASAPI, Windows' own audio interface.

    The one that Windows uses by default comes first.
    """
    import sounddevice as sd

    interfaces = sd.query_hostapis()
    usual = [api["default_input_device"] for api in interfaces]
    found = [
        InputDevice(
            device["index"],
            device["name"],
            device["max_input_channels"],
            int(device["default_samplerate"]),
        )
        for device in sd.query_devices()
        if interfaces[device["hostapi"]]["name"] == "Windows WASAPI"
        and device["max_input_channels"] > 0
    ]
    return sorted(found, key=lambda device: device.index not in usual)


def refresh_inputs() -> list[InputDevice]:
    """List again, with what was plugged in since. No stream may be open."""
    import sounddevice as sd

    # PortAudio looks for devices only when it starts.
    sd._terminate()
    sd._initialize()
    return list_inputs()
