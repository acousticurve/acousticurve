"""What the window says, and what it lets people do."""

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..audio.devices import InputDevice
from ..dsp.tones import Tone
from ..fancontrol.model import Fan, Readings, UnusedHeader
from ..measure.model import MicrophoneKind, SoundTestPlan
from .live import LiveSnapshot

QUESTION = "What are you measuring with?"
MAY_TAKE_MICROPHONE = "While this runs, other programs may lose the microphone."
SHARED_MODE = (
    "Windows may be filtering this microphone, so steady noise can read too low."
)
SILENCE = "No signal. Is the microphone muted?"
CLIPPING = "Too loud: lower the microphone's input level."
NO_FANCONTROL = "FanControl isn't running. Start it, then press Try again."
MAYBE_PUMP = "This may be a pump. Tick it only if it is a fan."
WHAT_WILL_HAPPEN = (
    "All fans stop for about 10 seconds, to hear how quiet the room is.",
    "Then each fan you ticked runs from slow to fast. It gets loud at times.",
    "At the end, or when you press Stop, your own fan settings come back.",
)
STAY_QUIET = "Please stay quiet and leave the PC alone until it is done."
SAVE_FIRST = (
    "If you changed something in FanControl, save it there first. "
    "Unsaved changes are lost when the test starts."
)

_SETTLE_S = 8.0
"""From a new speed being asked for until the fan holds it."""
_REPEATED = 0.25
"""The share of speeds that is typically recorded twice."""


@dataclass(frozen=True)
class KindChoice:
    kind: MicrophoneKind
    label: str
    advice: str


KINDS = (
    KindChoice(
        "webcam",
        "Webcam",
        "Leave it where it is and don't move it during the test.",
    ),
    KindChoice(
        "headset",
        "Headset",
        "Take it off and put it near the PC, microphone towards the case.",
    ),
    KindChoice(
        "bluetooth",
        "Bluetooth headset",
        "These often remove fan noise. Use a webcam or a cabled microphone if you can.",
    ),
    KindChoice(
        "built-in",
        "Built into the laptop or monitor",
        "Keep the laptop or monitor where it is during the test.",
    ),
    KindChoice(
        "desk",
        "Microphone on the desk",
        "Point it at the PC and don't move it during the test.",
    ),
    KindChoice(
        "measurement",
        "Measurement microphone",
        "Put it on a stand near the PC, out of the fans' breeze.",
    ),
    KindChoice(
        "unknown",
        "Not sure",
        "Put it near the PC if you can, and don't move it during the test.",
    ),
)

_GUESSES: tuple[tuple[str, MicrophoneKind], ...] = (
    (r"\bu(mik|mm)-?\d", "measurement"),
    (r"bluetooth|hands-free|airpods|\bbuds\b", "bluetooth"),
    (r"web ?cam|\bcamera\b|\bbrio\b|\bc9\d\d", "webcam"),
    (r"headset", "headset"),
    (r"microphone array", "built-in"),
    (r"blue yeti|\bsnowball\b|\bquadcast\b|røde nt|rode nt", "desk"),
)


def guess_kind(name: str) -> MicrophoneKind | None:
    """What a device's name says it is, or None where it does not say."""
    for pattern, kind in _GUESSES:
        if re.search(pattern, name, re.IGNORECASE):
            return kind
    return None


def advice(kind: MicrophoneKind | None) -> str:
    return next((k.advice for k in KINDS if k.kind == kind), "")


def device_labels(devices: Sequence[InputDevice]) -> list[str]:
    seen: dict[str, int] = {}
    labels: list[str] = []
    for device in devices:
        count = seen[device.name] = seen.get(device.name, 0) + 1
        labels.append(device.name if count == 1 else f"{device.name} ({count})")
    return labels


def microphone_notices(mode: str, snapshot: LiveSnapshot | None) -> list[str]:
    """Most pressing first."""
    notices: list[str] = []
    if snapshot is not None and snapshot.silent:
        notices.append(SILENCE)
    if snapshot is not None and snapshot.clipped:
        notices.append(CLIPPING)
    if mode == "shared":
        notices.append(SHARED_MODE)
    return notices


def level_unit(dba_offset: float | None) -> str:
    return "relative dB" if dba_offset is None else "dB(A), estimated"


def level_text(level_db: float, dba_offset: float | None) -> str:
    return f"{level_db + (dba_offset or 0):.0f} {level_unit(dba_offset)}"


def tone_label(tone: Tone) -> str:
    return f"tone {tone.freq_hz:.0f} Hz"


def chosen_file(answer: object) -> Path | None:
    """What a Dear PyGui file dialog gives, whose path may end in the filter's ".*"."""
    if not isinstance(answer, dict):
        return None
    values: dict[object, object] = dict(answer)
    selected = values.get("selections")
    if isinstance(selected, dict) and selected:
        paths: list[object] = list(selected.values())
        return Path(str(paths[0]))
    typed = values.get("file_path_name")
    return Path(typed) if isinstance(typed, str) else None


@dataclass(frozen=True)
class FanChoice:
    fan: Fan
    ticked: bool

    @property
    def hint(self) -> str:
        return MAYBE_PUMP if self.fan.maybe_pump else ""


def choose_fans(fans: Sequence[Fan], earlier: Mapping[str, bool]) -> list[FanChoice]:
    """earlier: what the user ticked or unticked, by identifier."""
    return [FanChoice(f, earlier.get(f.identifier, not f.maybe_pump)) for f in fans]


def fan_text(readings: Readings | None, identifier: str) -> str:
    if readings is None:
        return ""
    percent = readings.percent.get(identifier)
    rpm = readings.rpm.get(identifier)
    parts = [
        "" if percent is None else f"{percent:.0f} %",
        "" if rpm is None else f"{rpm:.0f} rpm",
    ]
    return ", ".join(p for p in parts if p)


def unused_text(headers: Sequence[UnusedHeader]) -> str:
    if not headers:
        return ""
    start = "This header looks" if len(headers) == 1 else "These headers look"
    return f"{start} unused: {', '.join(h.name for h in headers)}."


def estimate_seconds(plan: SoundTestPlan) -> float:
    one = _SETTLE_S + plan.record_s
    speeds = len(plan.percents) * (1 + _REPEATED)
    room = plan.countdown_s + _SETTLE_S + plan.room_s
    return room + len(plan.fans) * one * (1 + speeds)


def duration_text(seconds: float) -> str:
    minutes = max(1, math.ceil(seconds / 60))
    return f"about {minutes} minute{'' if minutes == 1 else 's'}"


def why_not_start(
    *, connected: bool, listening: bool, fans: Sequence[FanChoice]
) -> str | None:
    """What to do in Set up before a sound test can start; None when it can."""
    if not connected:
        return "FanControl isn't connected. See Set up."
    if not listening:
        return "Start the microphone in Set up first."
    if not any(f.ticked for f in fans):
        return "Tick at least one fan in Set up first."
    return None
