"""Words, and what the names of devices tell."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from unicodedata import bidirectional

from ..audio.devices import InputDevice
from ..fancontrol.model import UnusedHeader
from ..measure.model import MicrophoneKind

MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
"""Python's own follow the language of Windows."""


@dataclass(frozen=True)
class KindChoice:
    kind: MicrophoneKind
    label: str
    advice: str


KINDS = (
    KindChoice(
        "webcam",
        "Webcam",
        "Leave it where it is, and do not move it during the test.",
    ),
    KindChoice(
        "headset",
        "Headset",
        ("Take it off and put it next to the PC, with the microphone facing the case."),
    ),
    KindChoice(
        "bluetooth",
        "Bluetooth headset",
        "These often filter out fan noise. Use a webcam or a wired "
        "microphone if you have one.",
    ),
    KindChoice(
        "built-in",
        "Built into the laptop or monitor",
        "Do not move the laptop or monitor during the test.",
    ),
    KindChoice(
        "desk",
        "Desk microphone",
        "Point it at the PC, and do not move it during the test.",
    ),
    KindChoice(
        "measurement",
        "Measurement microphone",
        "Put it on a stand near the PC, out of the airflow.",
    ),
    KindChoice(
        "unknown",
        "Not sure",
        ("Put it near the PC if you can, and do not move it during the test."),
    ),
)

_GUESSES: tuple[tuple[str, MicrophoneKind], ...] = (
    (r"\bu(mik|mm)-?\d", "measurement"),
    (r"bluetooth|hands-free|airpods|\bbuds\b", "bluetooth"),
    (r"web ?cam|\bcamera\b|\bbrio\b|\bc9\d\d", "webcam"),
    (r"headset", "headset"),
    (r"microphone array", "built-in"),
    (
        r"\b(yeti|snowball|quadcast|r[øo]de|shure|fifine)\b|elgato wave",
        "desk",
    ),
)
_VIRTUAL = re.compile(
    r"voicemeeter|vb-audio|^cable\b|nvidia broadcast|steam streaming|\bvirtual\b|"
    r"\bobs\b|\bkrisp\b|steelseries sonar|stereo mix",
    re.IGNORECASE,
)
"""Other programs make their sound, often with steady noise taken out."""
_WINDOWS_NAME = re.compile(
    r"(?:headset )?\w*mi[ck]r[oó]\w* \((?:\d+- )?(.+)\)", re.IGNORECASE
)
"""The first word follows the language of Windows, such as Mikrofon or Micrófono."""


def guess_kind(name: str) -> MicrophoneKind | None:
    """What a device's name says it is, or None where it does not say."""
    for pattern, kind in _GUESSES:
        if re.search(pattern, name, re.IGNORECASE):
            return kind
    return None


def is_virtual(name: str) -> bool:
    return _VIRTUAL.search(name) is not None


def advice(kind: MicrophoneKind | None) -> str:
    return next(k.advice for k in KINDS if k.kind == (kind or "unknown"))


def short_name(name: str) -> str:
    """Windows calls a device "Microphone (HD Webcam)"."""
    match = _WINDOWS_NAME.fullmatch(name)
    return name if match is None else match[1]


def device_labels(devices: Sequence[InputDevice]) -> list[str]:
    seen: dict[str, int] = {}
    labels: list[str] = []
    for device in devices:
        name = short_name(device.name)
        count = seen[name] = seen.get(name, 0) + 1
        labels.append(name if count == 1 else f"{name} ({count})")
    return labels


def unused_text(headers: Sequence[UnusedHeader]) -> str:
    if not headers:
        return ""
    look = "it looks" if len(headers) == 1 else "they look"
    names = listed([h.name for h in headers])
    return f"Not listed because {look} unused: {names}."


def listed(words: Sequence[str], joint: str = "and") -> str:
    if len(words) < 2:
        return "".join(words)
    return f"{', '.join(words[:-1])} {joint} {words[-1]}"


def ranges_text(ranges: Sequence[tuple[float, float]]) -> str:
    return listed([f"{a:g}%" if a == b else f"{a:g} to {b:g}%" for a, b in ranges])


def number_of(count: int, thing: str) -> str:
    return f"{count} {thing}{'' if count == 1 else 's'}"


def duration_text(seconds: float) -> str:
    return f"about {number_of(max(1, round(seconds / 60)), 'minute')}"


def range_text(seconds: tuple[float, float]) -> str:
    """From the shortest to the longest, such as "about 14 to 30 minutes"."""
    shortest, longest = (_whole_minutes(s) for s in seconds)
    if shortest == longest:
        return f"about {number_of(longest, 'minute')}"
    return f"about {shortest} to {longest} minutes"


def _whole_minutes(seconds: float) -> int:
    """From 20 on only every fifth, as nobody can tell it more exactly."""
    minutes = seconds / 60
    return 5 * round(minutes / 5) if minutes > 20 else max(1, round(minutes))


def hours_text(seconds: float) -> str:
    """For a test that can take most of a day."""
    halves = round(seconds / 1800)
    if seconds < 55 * 60:
        return duration_text(seconds)
    return "about 1 hour" if halves <= 2 else f"about {halves / 2:g} hours"


def hours_range_text(seconds: tuple[float, float]) -> str:
    """From the shortest to the longest, such as "about 1.5 to 2.5 hours"."""
    shortest, longest = seconds
    if longest < 55 * 60:
        return range_text(seconds)
    first, last = (max(1, round(s / 1800)) / 2 for s in seconds)
    if shortest < 55 * 60:
        return f"{duration_text(shortest)} to {hours_text(longest)[6:]}"
    if first == last:
        return hours_text(longest)
    return f"about {first:g} to {last:g} hours"


def isolated(name: str) -> str:
    """For within a sentence: a name that is read from right to left would otherwise
    turn the words and numbers beside it around."""
    turns = any(bidirectional(letter) in ("R", "AL") for letter in name)
    return f"\u2068{name}\u2069" if turns else name


def day_name(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]}"


def day_text(day: date, today: date) -> str:
    if day == today:
        return "today"
    year = "" if day.year == today.year else f" {day.year}"
    return f"on {day_name(day)}{year}"
