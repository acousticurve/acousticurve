"""What the picture and the text to share say about a result.

They are for people who do not have the PC, so they say "4 fans" and not "your 4 fans".
What hums is decided in results.py alone. Neither has a loudness in dB, a score, the
microphone's name, a date or a temperature; see design 9.11.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from ..measure.model import MicrophoneKind, SoundTestResult
from ..profile.store import Profile
from .pages import Card, CardLine, CardRow, Headline, ResultRow, SoundCurves, Strip
from .results import (
    Judgement,
    judge,
    pulsing_pairs,
    results_page,
    sound_curves,
    split_reason,
)
from .state import listed, number_of, ranges_text, short_name

ADDRESS = "github.com/acousticurve"
LONGEST_TEXT = 280
"""What a post on X can hold."""
_MOST_ROWS = 4
_NAMES_IN_A_LINE = 34
"""Columns, beside "do not hum"."""
_TOGETHER = re.compile(r"(?<=\d) (?=%)|(?<=\d) (?=to \d)|(?<=\d to) (?=\d)")
_LONGEST_NAME = 40
"""In the text, which nothing can shorten later."""

_FINE = "No hum at any speed."
_FINE_BUT = "No hum at any speed, but two of them pulse when they run together."
_LINES = "Each line up: about twice as loud."
"""They are 10 dB apart. The picture has no dB, as that needs explaining."""
_ONE_FAN_ONLY = "Loudness is only comparable within one fan."

type _Verdict = Literal["hums", "pulses", "fine", "unknown", "unfinished", "not-tested"]

_WITH: dict[MicrophoneKind, str] = {
    "webcam": "a webcam",
    "headset": "a headset",
    "bluetooth": "a Bluetooth headset",
    "built-in": "a built-in microphone",
    "desk": "a desk microphone",
    "measurement": "a measurement microphone",
    "unknown": "a microphone",
}
_DOES: dict[_Verdict, tuple[str, str]] = {
    "hums": ("hums", "hum"),
    "pulses": ("pulses", "pulse"),
    "unknown": ("inconclusive", "inconclusive"),
    "fine": ("does not hum", "do not hum"),
    "unfinished": ("not finished", "not finished"),
    "not-tested": ("not tested", "not tested"),
}
"""One fan, several fans."""


@dataclass(frozen=True)
class _Fan:
    name: str
    verdict: _Verdict
    judged: Judgement | None
    """None without a verdict."""
    row: ResultRow
    measured: str = ""
    """The speeds of an unfinished fan."""


def cards(result: SoundTestResult) -> tuple[Card, Card]:
    """With the names of the fans, and with "Fan 1, Fan 2" instead."""
    return make_card(result), make_card(replace(result, profile=_numbered(result)))


def make_card(result: SoundTestResult) -> Card:
    profile = _tidied(result.profile)
    fans = _found(profile)
    finished = profile.ended is None and not profile.remaining
    count = Counter(f.verdict for f in fans)
    text = _text(profile, fans, finished=finished)
    if not finished:
        measured = len(fans) > count["not-tested"]
        sound = None if measured else sound_curves(result)
        lead = _lead_unfinished(profile, fans)
        if sound is not None:
            return _sound_card(profile, fans, sound, lead, text)
        return _rows_card(profile, fans, "Test not finished", lead, text)
    problems = count["hums"] or count["pulses"]
    if len(fans) == 1 or problems == 1:
        return _headline_card(profile, fans, text)
    return _rows_card(profile, fans, *_summary(profile, fans), text)


def _found(profile: Profile) -> list[_Fan]:
    """As Results shows them, those with a problem first."""
    rows = results_page(profile, date.min).rows
    begun = profile.unfinished
    waiting = [
        fan.name
        for fan in profile.remaining
        if begun is None or fan.identifier != begun.identifier
    ]
    found: list[_Fan] = []
    for row in rows:
        if row.index >= 0:
            fan = profile.fans[row.index]
            found.append(_Fan(fan.name, row.verdict, judge(fan), row))
        elif row.verdict == "unfinished" and begun is not None:
            last = begun.steps[-1].percent
            measured = f"Only measured up to {last:g}%"
            if begun.steps[0].percent != row.strip.bars[0].percent:
                span = ranges_text([(begun.steps[0].percent, last)])
                measured = f"Only measured at {span}"
            found.append(_Fan(begun.name, row.verdict, None, row, measured))
        else:
            found.append(_Fan(waiting.pop(0), row.verdict, None, row))
    return found


# The three pictures


def _headline_card(profile: Profile, fans: Sequence[_Fan], text: str) -> Card:
    first, others = fans[0], fans[1:]
    judged = first.judged
    if judged is None:
        raise ValueError("a finished test has a verdict for each fan")
    does, _, where = judged.short.partition(" ")
    headline = Headline(first.name, does.lower(), where)
    if where.endswith("%"):
        headline = Headline(first.name, does.lower(), f"{where} speed")
    elif judged.verdict == "fine":
        headline = Headline(first.name, "does not hum", "at any speed")
    elif judged.verdict == "unknown":
        headline = Headline(first.name, "", judged.short)
    unclear = judged.verdict == "unknown"
    lead = split_reason(judged.text)[0] if unclear else judged.text
    if judged.verdict == "fine":
        lead = _FINE
    dashed = " Dashed: masked by background noise." if _dashed([first]) else ""
    compares = "Loudness is only comparable within this PC, not with other PCs."
    return _card(
        profile,
        text,
        headline=headline,
        lead=lead,
        strip=first.row.strip,
        key=f"{_LINES}{dashed}",
        lines=_lines(others),
        compares=compares,
    )


def _rows_card(
    profile: Profile, fans: Sequence[_Fan], title: str, lead: str, text: str
) -> Card:
    shown = fans if len(fans) <= _MOST_ROWS else fans[: _MOST_ROWS - 1]
    common = _common_reason(fans)
    return _card(
        profile,
        text,
        title=title,
        lead=lead,
        rows=tuple(CardRow(f.name, _says(f, common), f.row.strip) for f in shown),
        more=_counted(fans[len(shown) :]),
        key=f"One bar per speed. {_LINES}",
        dashed=_dashed(shown),
        compares="Loudness is only comparable within this PC.",
    )


def _sound_card(
    profile: Profile, fans: Sequence[_Fan], sound: SoundCurves, lead: str, text: str
) -> Card:
    names = fans[0].name if len(fans) == 1 else f"{len(fans)} fans"
    were = "was not tested" if len(fans) == 1 else "were not tested"
    return _card(
        profile,
        text,
        title="Test not finished",
        lead=lead,
        # Its own text has levels in dB.
        sound=replace(sound, text=""),
        key=(
            "Sound level by frequency, from low to high. Where the lines "
            "overlap, background noise masks the fans."
        ),
        lines=(CardLine("unknown", names, were),),
        compares="Not comparable with other PCs.",
    )


def _card(
    profile: Profile,
    text: str,
    *,
    title: str = "",
    headline: Headline | None = None,
    lead: str = "",
    strip: Strip | None = None,
    rows: tuple[CardRow, ...] = (),
    more: str = "",
    sound: SoundCurves | None = None,
    key: str = "",
    lines: tuple[CardLine, ...] = (),
    dashed: bool = False,
    compares: str,
) -> Card:
    filtered = " (may be filtered by Windows)" if profile.mode == "shared" else ""
    if not profile.loudness_compares:
        compares = _ONE_FAN_ONLY
    note = f"Measured with {_microphone(profile)}{filtered}. {compares}"
    if dashed:
        note = f"Dashed: masked by background noise. {note}"
    if headline is not None:
        headline = replace(headline, where=_kept_together(headline.where))
    return Card(
        _kept_together(title),
        headline,
        _kept_together(lead),
        strip,
        tuple(replace(row, text=_kept_together(row.text)) for row in rows),
        more,
        sound,
        key,
        tuple(replace(line, text=_kept_together(line.text)) for line in lines),
        note,
        ADDRESS,
        text,
    )


# Their words


def _summary(profile: Profile, fans: Sequence[_Fan]) -> tuple[str, str]:
    """Title and lead for a finished test of several fans."""
    count = Counter(f.verdict for f in fans)
    for verdict in ("hums", "pulses", "fine"):
        if some := count[verdict]:
            break
    else:
        common = _common_reason(fans)
        lead = f"{common[0].upper()}{common[1:]}." if common else ""
        return f"Inconclusive for all {len(fans)} fans", lead
    does = _DOES[verdict][some > 1]
    title = f"{some} of {len(fans)} fans {does}"
    if some == len(fans):
        title = f"All {some} fans {does}" if some > 2 else f"Both fans {does}"
        if verdict == "fine":
            title = f"These {some} fans {does}"
    if verdict == "pulses":
        return title, (
            "Two fans running at almost the same speed create a pulsing sound."
        )
    if verdict == "fine":
        if some == len(fans):
            return title, _FINE_BUT if pulsing_pairs(profile) else _FINE
        rest = len(fans) - some
        others = "the other one" if rest == 1 else f"the other {rest}"
        return title, f"The result for {others} is inconclusive."
    stuck = [f for f in fans if f.judged is not None and not f.judged.avoidable]
    if not stuck:
        return f"{title} at some speeds", "Avoid the speeds marked in amber."
    if len(stuck) == some:
        return title, "No fan speed avoids it."
    who = "one of them" if len(stuck) == 1 else f"{len(stuck)} of them"
    return title, f"For {who}, no fan speed avoids it."


def _lead_unfinished(profile: Profile, fans: Sequence[_Fan]) -> str:
    if profile.ended_by == "microphone" and profile.ended is not None:
        reason = split_reason(profile.ended)[0]
        # It can name the device, and a fan that the picture calls "Fan 1".
        names = [profile.microphone, short_name(profile.microphone)]
        if any(name.casefold() in reason.casefold() for name in names):
            return "There was a problem with the microphone."
        return reason
    tested = [f for f in fans if f.judged is not None]
    if not tested:
        return f"None of {number_of(len(fans), 'fan')} was fully tested."
    text = f"{len(tested)} of {len(fans)} fans tested"
    clear = sum(f.verdict != "unknown" for f in tested)
    if clear == len(tested):
        return f"{text}."
    if len(tested) == 1:
        return f"{text}, without a clear result."
    many = {0: "none", 1: "one"}.get(clear, str(clear))
    return f"{text}, {many} with a clear result."


def _says(fan: _Fan, common: str) -> str:
    if fan.judged is None:
        return fan.measured or "Not tested"
    reason = fan.judged.reason
    if reason and reason != common:
        return f"Inconclusive: {reason}"
    return fan.judged.short


def _common_reason(fans: Sequence[_Fan]) -> str:
    """Why it is not clear, if no fan has a clear result and all for one reason."""
    reasons = {f.judged.reason if f.judged is not None else "" for f in fans}
    return reasons.pop() if len(reasons) == 1 else ""


def _lines(fans: Sequence[_Fan]) -> tuple[CardLine, ...]:
    """The fans beside the one in the headline, at most three lines."""
    lines: list[CardLine] = []
    for verdict in ("pulses", "unknown", "fine"):
        some = [f for f in fans if f.verdict == verdict]
        if not some:
            continue
        text = _DOES[verdict][len(some) > 1]
        names = _names([f.name for f in some], _NAMES_IN_A_LINE)
        judged = some[0].judged
        if verdict == "unknown":
            names = f"{names}:"
            text = "inconclusive"
        elif verdict == "pulses" and len(some) == 1 and judged is not None:
            text = _lowered(judged.short)
        lines.append(CardLine(verdict, names, text))
    return tuple(lines)


def _counted(fans: Sequence[_Fan]) -> str:
    """Such as "3 more fans: 1 pulses, 2 do not hum"."""
    if not fans:
        return ""
    count = Counter(f.verdict for f in fans)
    parts = [f"{n} {_DOES[v][n > 1]}" for v, n in count.items()]
    more = f"{len(fans)} more {'fan' if len(fans) == 1 else 'fans'}"
    if len(parts) == 1:
        colon = "" if fans[0].verdict in ("hums", "pulses", "fine") else ":"
        return f"{more}{colon} {_DOES[fans[0].verdict][len(fans) > 1]}"
    return f"{more}: {', '.join(parts)}"


def _names(names: Sequence[str], room: int) -> str:
    """As many as fit into so many columns, and a count of the others."""
    for shown in range(len(names), 0, -1):
        rest = [f"{len(names) - shown} more"] if shown < len(names) else []
        text = listed([*names[:shown], *rest])
        if _columns(text) <= room:
            return text
    return names[0] if len(names) == 1 else f"{len(names)} other fans"


def _dashed(fans: Sequence[_Fan]) -> bool:
    return any(bar.state == "hidden" for f in fans for bar in f.row.strip.bars)


def _microphone(profile: Profile) -> str:
    known = {str(kind): text for kind, text in _WITH.items()}
    return known.get(profile.microphone_kind, _WITH["unknown"])


# The text to paste


def _text(profile: Profile, fans: Sequence[_Fan], *, finished: bool) -> str:
    """Short lines and no table, which Discord does not draw. It gives up the note about
    loudness first, then names, until it fits into a post."""
    measured = f"Measured with AcoustiCurve and {_microphone(profile)}."
    compares = "Loudness is only comparable within this PC."
    if not profile.loudness_compares:
        compares = _ONE_FAN_ONLY
    begin: list[str] = []
    if not finished:
        begin.append(_unfinished_text(profile, fans))
    judged = [f for f in fans if f.judged is not None]
    text = ""
    for shown in range(len(judged), -1, -1):
        lines = [*begin, *_findings(judged, shown)]
        for end in (f"{measured} {compares}", measured):
            text = "\n".join([*lines, end])
            if len(text) <= LONGEST_TEXT:
                return text
        if shown <= 1:
            break
    return text


def _unfinished_text(profile: Profile, fans: Sequence[_Fan]) -> str:
    return f"Test not finished: {_lowered(_lead_unfinished(profile, fans))}"


def _findings(fans: Sequence[_Fan], shown: int) -> list[str]:
    """A line for each hum, and one for all else. fans: those with a verdict."""
    lines: list[str] = []
    others: list[str] = []
    named = fans[:shown]
    for fan in named:
        if fan.verdict == "hums" and fan.judged is not None:
            advice = fan.judged.text
            if not fan.judged.avoidable:
                advice = split_reason(advice)[0]
            does = _lowered(fan.judged.short)
            lines.append(f"{_in_text(fan.name)} {does}. {advice}")
        elif fan.verdict == "pulses" and fan.judged is not None:
            others.append(f"{_in_text(fan.name)} {_lowered(fan.judged.short)}.")
    unclear = [_in_text(f.name) for f in named if f.verdict == "unknown"]
    if unclear:
        others.append(f"Inconclusive: {listed(unclear)}.")
    fine = [_in_text(f.name) for f in named if f.verdict == "fine"]
    if fine:
        others.append(f"{listed(fine)} {_DOES['fine'][len(fine) > 1]}.")
    if rest := _counted(fans[shown:]):
        others.append(f"{rest}.")
    return [*lines, *([" ".join(others)] if others else [])]


def _in_text(name: str) -> str:
    if _columns(name) > _LONGEST_NAME:
        name = f"{name[: _LONGEST_NAME - 1].rstrip()}…"
    if any(unicodedata.bidirectional(c) in ("R", "AL") for c in name):
        # Keeps a name that runs from right to left from turning the sentence around.
        return f"\N{FIRST STRONG ISOLATE}{name}\N{POP DIRECTIONAL ISOLATE}"
    return name


# Names


def _numbered(result: SoundTestResult) -> Profile:
    """In the order of the test."""
    profile = result.profile
    fans = [replace(f, name=f"Fan {i}") for i, f in enumerate(profile.fans, 1)]
    remaining = [
        replace(f, name=f"Fan {i}")
        for i, f in enumerate(profile.remaining, len(fans) + 1)
    ]
    begun = profile.unfinished
    if begun is not None:
        names = {f.identifier: f.name for f in remaining}
        begun = replace(begun, name=names.get(begun.identifier or "", "Fan"))
    why = (profile.ended or "").casefold()
    ended_by = profile.ended_by
    if any(f.name.casefold() in why for f in [*profile.fans, *profile.remaining]):
        ended_by = "fault"  # whose reason the picture leaves out
    return replace(
        profile, fans=fans, remaining=remaining, unfinished=begun, ended_by=ended_by
    )


def _tidied(profile: Profile) -> Profile:
    begun = profile.unfinished
    if begun is not None:
        begun = replace(begun, name=_tidy(begun.name))
    return replace(
        profile,
        fans=[replace(f, name=_tidy(f.name)) for f in profile.fans],
        remaining=[replace(f, name=_tidy(f.name)) for f in profile.remaining],
        unfinished=begun,
    )


def _tidy(name: str) -> str:
    """On one line, and without what would turn the words around it."""
    turning = ("LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI")
    kept = "".join(
        " " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c
        for c in name
        if unicodedata.bidirectional(c) not in turning
    )
    return " ".join(kept.split()) or "A fan"


def _columns(text: str) -> int:
    """Chinese, Japanese and Korean letters are twice as wide."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def _lowered(text: str) -> str:
    return text[:1].lower() + text[1:]


def _kept_together(text: str) -> str:
    """Such as "45 to 55%", on one line."""
    return _TOGETHER.sub("\N{NO-BREAK SPACE}", text)
