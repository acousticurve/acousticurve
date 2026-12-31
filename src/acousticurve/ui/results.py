"""A result as answers: does a fan hum, what to do about it, and the chart behind it."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

import numpy as np

from ..analysis import FanResult, StepResult, speeds_measured, turning
from ..dsp.badspeeds import FixedTone
from ..dsp.thresholds import Thresholds
from ..fancontrol.model import Readings, Temperature, UnusedHeader
from ..measure.miccheck import (
    FADES,
    FADES_0_0_1,
    LEAST_RISE_DB,
    TOO_LOUD,
    TOO_LOUD_0_0_1,
)
from ..measure.model import STOPPED, SoundTestPlan, SoundTestResult
from ..pairs import Pulses
from ..profile.store import Profile
from .heat import heat_rows
from .live import Outline, axis_range
from .loudness import (
    NO_SIGNAL_DB,
    Ranges,
    at_the_fastest,
    compared,
    fan_loudness,
    heard,
    hidden_where,
    loudest_fan,
    runs,
    slower_text,
    within,
)
from .pages import (
    Bar,
    ChartPoint,
    FanPage,
    Message,
    ResultRow,
    ResultsPage,
    SoundCurves,
    Strip,
)
from .state import (
    day_text,
    is_virtual,
    listed,
    ranges_text,
    short_name,
)

type Verdict = Literal["hums", "pulses", "fine", "unknown"]

LEAST_TOP_DB = 24.0
"""The scale of the bars reaches at least this far above the room."""
_LEAST_PULSING = 2
_PAIRS_IN_FULL = 2
"""With more of them, the page says only which."""
_TOO_FEW = "Not enough data"
_ORDER: tuple[Verdict, ...] = ("hums", "pulses", "unknown", "fine")
_LINKS: dict[Verdict, str] = {
    "hums": "How to avoid it",
    "pulses": "What you can do",
    "unknown": "Details",
    "fine": "Details",
}
BACK = "Your fan settings are restored."
_ENDED = "The test stopped"
_LONGEST_TITLE = 63
"""As much as a notification of Windows shows."""
_SWELLS = "Two fans running at almost the same speed create a pulsing sound."
_FILTERED = (
    "Windows may be filtering this microphone, so loudness and "
    "steady hums may measure too low."
)
_VIRTUAL = (
    "This is a virtual microphone, created by another program "
    "that may remove steady noise. Loudness and hums may measure "
    "too low."
)
_MOVED = "The microphone or the background noise changed between the parts of the test."


@dataclass(frozen=True)
class Judgement:
    verdict: Verdict
    title: str
    text: str
    short: str
    """Without the fan's name."""
    hums: Ranges
    """From and to, in percent."""
    avoidable: bool = True
    """False for a hum that is there at nearly every speed."""
    reason: str = ""
    """Why it is not clear, where that takes only a few words."""


def judge(fan: FanResult) -> Judgement:
    speeds = [s.percent for s in fan.steps]
    hums = [(b.low_percent, b.high_percent) for b in fan.bad]
    if hums and not all(within(p, hums) for p in speeds):
        where = f"hums at {ranges_text(hums)}"
        return _judged(fan, "hums", where, _keep(hums, speeds), hums)
    if hums or fan.unavoidable:
        tones = [t for t in fan.unavoidable if t.freq_hz]
        everywhere = bool(hums) or any(len(t.steps) == len(speeds) for t in tones)
        text = "No fan speed avoids it."
        if tones:
            text += f" The tone is at {tones[0].freq_hz:,.0f} Hz."
        where = f"hums at {'every speed' if everywhere else 'most speeds'}"
        return _judged(
            fan, "hums", where, text, hums or _toned(fan, tones), avoidable=False
        )
    if sum(bool(s.pulses) for s in fan.steps) >= _LEAST_PULSING:
        return _judged(fan, "pulses", _pulsing(fan.steps), _SWELLS)
    th = Thresholds()
    least, speeds_run = th.min_trend_steps, speeds_measured(fan.steps, th)
    if speeds_run < least:
        text = (
            f"At least {least} speeds are needed, but only {speeds_run} "
            "could be measured."
        )
        if len(turning(fan.steps)) >= least:
            text = (
                f"At least {least} different speeds are needed, but "
                f"FanControl could only set {speeds_run} on this fan."
            )
        title = f"{fan.name}: not enough data"
        return Judgement("unknown", title, text, _TOO_FEW, [])
    if not fan.followed:
        reason = "no RPM reading"
        text = (
            "This fan has no RPM reading, and its speed could not be "
            "worked out from the sound. If it has a speed sensor, pair "
            "it in FanControl, then test again."
        )
        if any(s.rpm for s in fan.steps):
            reason = "a faint tone at some speeds"
            text = (
                "There is a faint tone at some speeds. It may be a hum or "
                "the fan's normal sound."
            )
    elif _mostly_hidden(fan):
        reason = "too much background noise"
        text = (
            "Background noise was louder than this fan at most speeds, "
            "so a hum may have been missed."
        )
    else:
        title, text = f"{fan.name} does not hum", "No hum found."
        return Judgement("fine", title, text, "No hum at any speed", [])
    title = f"{fan.name}: inconclusive"
    return Judgement("unknown", title, text, "Inconclusive", [], reason=reason)


def _mostly_hidden(fan: FanResult) -> bool:
    return 2 * sum(s.at_background for s in fan.steps) > len(fan.steps)


def _judged(
    fan: FanResult,
    verdict: Verdict,
    what: str,
    text: str,
    hums: Ranges | None = None,
    *,
    avoidable: bool = True,
) -> Judgement:
    title, short = f"{fan.name} {what}", what[0].upper() + what[1:]
    return Judgement(verdict, title, text, short, hums or [], avoidable)


def results_page(
    profile: Profile, today: date, *, fahrenheit: bool = False, back: str = ""
) -> ResultsPage:
    """Without what became of saving it.

    back: what to say about the fans right after the test, such as back_text().
    """
    judged = [judge(fan) for fan in profile.fans]
    percents, top_db = all_percents(profile), loudest_db(profile)
    room_db = quiet_room_db(profile)
    order = sorted(
        range(len(judged)), key=lambda i: (_ORDER.index(judged[i].verdict), i)
    )
    rows = [
        ResultRow(
            i,
            judged[i].verdict,
            judged[i].title,
            _advice(profile.fans[i], judged[i]),
            _LINKS[judged[i].verdict] if judged[i].avoidable else "What you can do",
            fan_strip(profile.fans[i], room_db, percents, top_db),
            fan_loudness(profile, profile.fans[i]),
        )
        for i in order
    ]
    unfinished = profile.unfinished
    if unfinished is not None:
        rows.append(_begun(unfinished, room_db, percents, top_db))
    rows += [
        ResultRow(
            -1,
            "not-tested",
            f"{fan.name} was not tested",
            "The test stopped before this fan was tested.",
            "",
            Strip(
                tuple(Bar(p, 0.0, "waiting") for p in percents),
                f"{fan.name} was not tested.",
                lines_every_10_db(top_db),
            ),
        )
        for fan in profile.remaining
        if unfinished is None or fan.identifier != unfinished.identifier
    ]
    messages: list[Message] = []
    if profile.ended is not None:
        messages += how_it_ended(profile.ended, back=back)
    messages += _about_microphone(profile)
    messages += _misheard(profile)
    messages += _pulsing_together(profile)
    if not profile.loudness_compares:
        messages.append(
            Message(
                "problem",
                _MOVED,
                "Loudness is not comparable between fans from different "
                "parts. The humming speeds are still valid.",
            )
        )
    title, text = _answer(profile, judged)
    if profile.ended is not None:
        title, text = ended_title(profile.ended), ""
    return ResultsPage(
        title,
        text,
        tuple(messages),
        tuple(rows),
        _measured(profile, today),
        False,
        "",
        None,
        heat=heat_rows(
            [Temperature(h.identifier, h.name, h.limit_c) for h in profile.heat],
            Readings({}, {}, {h.identifier: h.celsius for h in profile.heat}),
            fahrenheit=fahrenheit,
        ),
        loudest=loudest_fan(profile),
    )


def _about_microphone(profile: Profile) -> list[Message]:
    """What makes every level doubtful, as far as its name and mode tell."""
    doubts = [_FILTERED] if profile.mode == "shared" else []
    if is_virtual(short_name(profile.microphone)):
        doubts.append(_VIRTUAL)
    return [Message("problem", "", doubt) for doubt in doubts]


def _misheard(profile: Profile) -> list[Message]:
    """What the test found out about the microphone. The page of each fan has it too."""
    notes = dict.fromkeys(note for fan in profile.fans for note in fan.notes)
    found = [note for note in notes if note.startswith((FADES, FADES_0_0_1))]
    if TOO_LOUD in notes or TOO_LOUD_0_0_1 in notes:
        found.append(f"{TOO_LOUD} They may be louder than shown.")
    return [Message("problem", "", text) for text in found]


def _pulsing_together(profile: Profile) -> list[Message]:
    pairs, faint = pulsing_pairs(profile), _faint_pairs(profile)
    if len(pairs) <= _PAIRS_IN_FULL:
        return [*(Message("problem", *text) for text in pairs), *faint]
    names = {f.identifier: f.name for f in profile.fans}
    swells = [p.fans for p in profile.pairs if p.pulses]
    which = "; ".join(
        f"{names[one]} and {names[other]}"
        for one, other in swells
        if one in names and other in names
    )
    fact = f"{len(pairs)} pairs of fans pulse when they run together."
    text = f"{which}. Each fan's page shows the speeds."
    return [Message("problem", fact, text), *faint]


def _faint_pairs(profile: Profile, fan: str | None = None) -> list[Message]:
    """One message for all those that a microphone picks up better than people do. fan:
    only the pairs with this one, by its identifier."""
    names = {f.identifier: f.name for f in profile.fans}
    found = [
        f"{names[one]} and {names[other]} by {pair.depth_db:.1f} dB"
        for pair in profile.pairs
        for one, other in [pair.fans]
        if pair.is_faint and one in names and other in names
        if fan is None or fan in pair.fans
    ]
    if not found:
        return []
    least_db = Thresholds().min_pulse_depth_db
    text = (
        f"The sound got louder and quieter with {'; '.join(found)}. "
        f"The app only counts {least_db:g} dB or more as pulsing."
    )
    return [Message("unknown", "Some fans pulse together, but only faintly.", text)]


def not_together(profile: Profile) -> list[str]:
    """The pairs of fans that could pulse and were not listened to, or without a clear
    answer, in the order of listening. It takes a moment to find them."""
    names = {f.identifier: f.name for f in profile.fans if f.identifier is not None}
    meetings = Pulses(profile).meetings(list(names))
    return [
        f"{names[one]} and {names[other]}"
        for one, other in (meeting.fans for meeting in meetings)
    ]


def pulsing_pairs(profile: Profile, fan: str | None = None) -> list[tuple[str, str]]:
    """What was heard of two fans at a time, as a fact and what to do. fan: only the
    pairs with this one, by its identifier."""
    names = {f.identifier: f.name for f in profile.fans}
    found: list[tuple[str, str]] = []
    for pair in profile.pairs:
        if not pair.pulses or not all(one in names for one in pair.fans):
            continue
        if fan is not None and fan not in pair.fans:
            continue
        one, other = (names[i] for i in pair.fans)
        at, at_other = (f"{p:g}%" for p in pair.percents)
        text = (
            f"With {one} at {at} and {other} at {at_other}, the sound got louder "
            f"and quieter {pair.rate_hz:.1f} times a second. It happens wherever "
            "their tones are almost the same, so run one of them a little "
            "faster or slower."
        )
        found.append((f"{one} and {other} pulse when they run together.", text))
    return found


def _advice(fan: FanResult, judged: Judgement) -> str:
    """With what each way around a hum costs. The picture to share has it without."""
    if judged.verdict != "hums" or not judged.avoidable:
        return judged.text
    speeds = [s.percent for s in fan.steps]
    return _keep(judged.hums, speeds, _cost(fan, judged.hums))


def _cost(fan: FanResult, hums: Ranges) -> str:
    """Such as " (7 dB louder)"."""
    at = {s.percent: s for s in fan.steps}
    good = _good(hums, list(at))
    found = ""
    if len(good) == 2:
        found = compared(at[good[1][0]], at[good[0][1]])
    elif len(good) == 1 and good[0][0] == fan.steps[0].percent and 100 in at:
        found = compared(at[good[0][1]], at[100], "at full speed")
    return f" ({found})" if found else ""


def ended_title(why: str) -> str:
    """With the reason, if that is short enough."""
    if why == STOPPED:
        return STOPPED.rstrip(".")
    reason = split_reason(why)[0].rstrip(".")
    for start in ("The test stopped because ", "The test ended, because "):
        if reason.startswith(start):
            reason = reason.removeprefix(start)
            break
    else:
        if reason.startswith(("The microphone ", "The fans ", "There ")):
            reason = f"t{reason[1:]}"
        elif not reason.startswith("FanControl "):
            return _ENDED
    title = f"{_ENDED}: {reason}"
    whole = ":" not in reason and len(title) <= _LONGEST_TITLE
    return title if whole else _ENDED


def back_text(unseen: Sequence[str]) -> str:
    """unseen: the names of the tested fans whose speed FanControl does not show, so
    nothing tells whether they turn."""
    if not unseen:
        return BACK
    spin = "it is spinning" if len(unseen) == 1 else "they are spinning"
    return (
        "Your fan settings are restored. FanControl shows no RPM for "
        f"{listed(unseen)}, so check that {spin}."
    )


def how_it_ended(why: str, *, back: str) -> list[Message]:
    """What the title does not say."""
    if why == STOPPED:
        return [Message("good", "", back)] if back else []
    reason, rest = split_reason(why)
    fact = reason if ended_title(why) == _ENDED else ""
    text = f"{back} {rest}".strip()
    return [Message("problem", fact, text)] if fact or text else []


def split_reason(why: str) -> tuple[str, str]:
    """The first sentence, and the others."""
    end = min(
        (at + 1 for mark in ".?" if (at := why.find(f"{mark} ")) >= 0),
        default=len(why),
    )
    return why[:end], why[end:].strip()


def sound_curves(result: SoundTestResult) -> SoundCurves | None:
    """What the check of the microphone heard; None in results from before it was kept,
    and without any sound."""
    room, full = (result.spectra.get(name) for name in ("room", "full speed"))
    quiet, loud = result.profile.room_db, result.profile.full_speed_db
    if room is None or full is None or quiet is None or loud is None:
        return None
    if max(quiet, loud) <= NO_SIGNAL_DB:
        return None
    fans, still = Outline(full.freqs), Outline(room.freqs)
    now = fans.tops(np.maximum(full.level_db, NO_SIGNAL_DB))
    below = still.tops(np.maximum(room.level_db, NO_SIGNAL_DB))
    ends = [axis_range(fans.freqs, now), axis_range(still.freqs, below)]
    limits = min(low for low, _ in ends), max(high for _, high in ends)
    # Of the figures shown, so that people can check it.
    difference = round(round(loud, 1) - round(quiet, 1), 1) + 0.0
    text = (
        f"Fans stopped: {quiet:.1f} dB. Fans at full speed: "
        f"{loud:.1f} dB. Difference: {difference:.1f} dB."
    )
    if loud - quiet < LEAST_RISE_DB:
        text += f" The test needs a difference of at least {LEAST_RISE_DB:g} dB."
    return SoundCurves(
        fans.curve(now, limits),
        still.curve(below, limits),
        (),
        text,
    )


def _begun(
    fan: FanResult, room_db: float, percents: Sequence[float], top_db: float
) -> ResultRow:
    measured = ranges_text([(fan.steps[0].percent, fan.steps[-1].percent)])
    strip = Strip(
        _bars(fan, [], room_db, percents, top_db),
        f"{fan.name}, loudness at {measured} speed. Not finished.",
        lines_every_10_db(top_db),
    )
    return ResultRow(
        -1,
        "unfinished",
        f"{fan.name} was not finished",
        (f"Measured at {measured}. All speeds are needed to check for a hum."),
        "",
        strip,
    )


def _answer(profile: Profile, judged: Sequence[Judgement]) -> tuple[str, str]:
    clear = [j for j in judged if j.verdict != "unknown"]
    if not clear and all(j.short == _TOO_FEW for j in judged):
        return "Not enough data to check for hums", "Run the sound test again."
    if not clear:
        return "The results are inconclusive", "Open each fan's page for details."
    humming = [i for i, j in enumerate(judged) if j.verdict == "hums"]
    pulsing = sum(j.verdict == "pulses" for j in judged)
    whole = len(clear) == len(judged) and not profile.remaining
    title = _title(len(clear), len(humming), pulsing, whole=whole)
    if not humming:
        these = "this fan" if len(clear) == 1 else "these fans"
        fine = f"No speeds to avoid{'' if whole else f' with {these}'}."
        if not pulsing and pulsing_pairs(profile):
            fine = "No fan has a speed to avoid by itself, but some pulse together."
        return title, _SWELLS if pulsing else fine
    if not all(judged[i].avoidable for i in humming):
        return title, "Open each fan's page to see what you can do."
    if len(humming) == 1:
        name, where = profile.fans[humming[0]].name, judged[humming[0]].hums
        return (
            title,
            f"Avoid running {name} at {ranges_text(where)}.",
        )
    return (
        title,
        "Avoid the humming speeds listed for each fan.",
    )


def _title(fans: int, humming: int, pulsing: int, *, whole: bool) -> str:
    """whole: every chosen fan was tested and has a clear result."""
    if fans == 1:
        one = "Your fan" if whole else "The one fan with a clear result"
        does = "hums" if humming else "pulses" if pulsing else "does not hum"
        return f"{one} {does}"
    of = f"your {fans} fans" if whole else f"the {fans} fans with a clear result"
    count, does = (humming, "hum") if humming or not pulsing else (pulsing, "pulse")
    title = f"{count or 'None'} of {of} {does}{'s' if count < 2 else ''}"
    if count == fans:
        title = f"All of {of} {does}"
        if whole and fans == 2:
            title = f"Both of your fans {does}"
    if humming and pulsing:
        title += f", and {pulsing} pulse{'s' if pulsing == 1 else ''}"
    return title


def _measured(profile: Profile, today: date) -> str:
    when = ""
    if profile.measured is not None:
        try:
            day = datetime.fromisoformat(profile.measured).date()
        except ValueError:
            pass
        else:
            when = f" {day_text(day, today)}"
    return f"Measured{when} with {short_name(profile.microphone)}"


def fan_page(profile: Profile, index: int, unused: Sequence[UnusedHeader]) -> FanPage:
    fan = profile.fans[index]
    judged = judge(fan)
    room_db = quiet_room_db(profile)
    steps = heard(fan)
    percents = [s.percent for s in fan.steps]
    pairs = [_note(*text) for text in pulsing_pairs(profile, fan.identifier)]
    pairs += _faint_pairs(profile, fan.identifier)
    notes = [*_notes(fan, judged), *pairs, *_about_microphone(profile)]
    # Which part of the test the microphone or the room changed in is not known.
    offset_db = profile.dba_offset_db if profile.loudness_compares else None
    if not profile.loudness_compares:
        text = "The levels above background noise may be wrong for this fan."
        notes.append(Message("problem", _MOVED, text))
    room = ["0.0", ""] if offset_db is None else ["0.0", "", ""]
    header = ["Speed", "RPM", "dB above background noise", "Hums"]
    if offset_db is not None:
        header.append("dB(A), estimated")
    slower = slower_text(fan, judged.hums if judged.avoidable else [])
    return FanPage(
        judged.title,
        _advice(fan, judged),
        tuple(_actions(fan, judged, unused, slower=bool(slower))),
        (
            *(ChartPoint(p, 0.0, 0.0, "hidden") for p in fan.silent),
            *(
                ChartPoint(s.percent, _above(s, room_db), s.rpm, _state(s, judged.hums))
                for s in steps
            ),
        ),
        tuple(_shaded(one, percents) for one in judged.hums),
        f"Hums {ranges_text(judged.hums)}" if len(judged.hums) == 1 else "Hums",
        math.ceil(loudest_db(profile) / 6) * 6.0,
        tuple(notes),
        tuple(header),
        (
            *((f"{p:g}%", "0", *room) for p in fan.silent),
            *(_table_row(s, room_db, judged.hums, offset_db) for s in steps),
        ),
        f"{at_the_fastest(profile, fan)} {slower}".strip(),
    )


def fan_strip(
    fan: FanResult, room_db: float, percents: Sequence[float], top_db: float
) -> Strip:
    """percents: every speed of the test, also those this fan did not run at."""
    judged = judge(fan)
    bars = _bars(fan, judged.hums, room_db, percents, top_db)
    speeds = f"{percents[0]:g} to {percents[-1]:g}%" if percents else "0%"
    return Strip(
        bars,
        f"{fan.name}, loudness from {speeds} speed. {judged.title}.",
        lines_every_10_db(top_db),
    )


def _bars(
    fan: FanResult,
    hums: Ranges,
    room_db: float,
    percents: Sequence[float],
    top_db: float,
) -> tuple[Bar, ...]:
    steps = {s.percent: s for s in heard(fan)}
    return tuple(
        Bar(p, 0.0, "hidden" if p in fan.silent else "waiting")
        if (step := steps.get(p)) is None
        else Bar(p, _above(step, room_db) / top_db, _state(step, hums))
        for p in percents
    )


def all_percents(profile: Profile) -> list[float]:
    """Of an ended test also those that no fan has reached."""
    planned = () if profile.ended is None else SoundTestPlan(()).percents
    return sorted(
        {s.percent for fan in profile.fans for s in fan.steps}.union(
            planned, *(fan.silent for fan in profile.fans)
        )
    )


def quiet_room_db(profile: Profile) -> float:
    """Results from before the room was kept take the quietest speed for it."""
    if profile.room_db is not None:
        return profile.room_db
    return min(_levels(profile), default=0.0)


def loudest_db(profile: Profile) -> float:
    """Above the room: the top of a scale that all fans share."""
    room_db = quiet_room_db(profile)
    return max([LEAST_TOP_DB, *(level - room_db for level in _levels(profile))])


def lines_every_10_db(top_db: float) -> tuple[float, ...]:
    """As parts of the scale of the bars."""
    return tuple(db / top_db for db in range(10, math.ceil(top_db), 10))


def _levels(profile: Profile) -> list[float]:
    return [
        s.level_db
        for fan in [*profile.fans, profile.unfinished]
        if fan is not None
        for s in heard(fan)
    ]


def _above(step: StepResult, room_db: float) -> float:
    return max(step.level_db - room_db, 0.0)


def _state(step: StepResult, hums: Ranges) -> Literal["measured", "hums", "hidden"]:
    if within(step.percent, hums):
        return "hums"
    return "hidden" if step.at_background else "measured"


def _toned(fan: FanResult, tones: Sequence[FixedTone]) -> Ranges:
    steps = {i for t in tones for i in t.steps}
    return runs([(s.percent, i in steps) for i, s in enumerate(fan.steps)])


def _good(hums: Ranges, speeds: Sequence[float]) -> Ranges:
    return runs([(p, not within(p, hums)) for p in speeds])


def _keep(hums: Ranges, speeds: Sequence[float], cost: str = "") -> str:
    """cost: what follows the last of the places."""
    places: list[str] = []
    for low, high in _good(hums, speeds):
        if low == speeds[0]:
            places.append(f"at {high:g}% or below")
        elif high == speeds[-1]:
            places.append(f"at {low:g}%" + " or above" * (low < 100))
        else:
            places.append(f"at {ranges_text([(low, high)])}")
    if len(places) < 2:
        return f"Run it {''.join(places)}{cost}."
    return f"Run it {', '.join(places[:-1])}, or {places[-1]}{cost}."


def _pulsing(steps: Sequence[StepResult]) -> str:
    found = runs([(s.percent, bool(s.pulses)) for s in steps])
    if len(found) == 1 and found[0][1] == steps[-1].percent:
        return f"pulses at {found[0][0]:g}% and above"
    return f"pulses at {ranges_text(found)}"


def _shaded(one: tuple[float, float], percents: Sequence[float]) -> tuple[float, float]:
    """Halfway to the neighbouring speeds, so that a single one can be seen."""
    low, high = one
    below = max((p for p in percents if p < low), default=low)
    above = min((p for p in percents if p > high), default=high)
    return (below + low) / 2, (above + high) / 2


def _actions(
    fan: FanResult,
    judged: Judgement,
    unused: Sequence[UnusedHeader],
    *,
    slower: bool,
) -> list[str]:
    """slower: it is known to get quieter then."""
    actions: list[str] = []
    if judged.verdict == "hums":
        actions += _avoid(fan, judged.hums) if judged.avoidable else _quieten()
    if sum(bool(s.pulses) for s in fan.steps) >= _LEAST_PULSING:
        actions += _separate(unused)
    if judged.verdict == "unknown":
        if _mostly_hidden(fan) or any(s.rpm for s in fan.steps):
            actions.append(
                "Wait until the room is quieter, or move the microphone closer."
            )
        actions.append("Run the sound test again.")
    if actions:
        return actions
    quieter = (
        " To make this fan quieter, run it slower and keep an eye on the temperatures."
    )
    return [f"No speeds to avoid.{quieter if slower else ''}"]


def _avoid(fan: FanResult, hums: Ranges) -> list[str]:
    at = {s.percent: s for s in fan.steps}
    speeds = list(at)

    def costs(percent: float, other: float, name: str) -> str:
        found = compared(at[percent], at[other], name) if other in at else ""
        return f" At {percent:g}% it is {found}." if found else ""

    actions = [f"In FanControl, open the curve assigned to {fan.name}."]
    for low, high in hums:
        below = max((p for p in speeds if p < low), default=None)
        above = min((p for p in speeds if p > high), default=None)
        if below is None:
            actions.append(
                f"Start the curve at {above:g}% so the fan never runs slower than that."
            )
        elif above is None:
            actions.append(
                f"Keep the curve at {below:g}% or below, and only go to 100% "
                f"when the PC gets hot.{costs(below, 100, 'at full speed')}"
            )
        else:
            actions.append(
                f"Add a point at {below:g}% and another at {above:g}%, one "
                "degree apart, so the fan skips the humming "
                f"speeds.{costs(above, below, f'at {below:g}%')}"
            )
    return [*actions, "Save the curve, then listen while the PC warms up."]


def _quieten() -> list[str]:
    return [
        ("Listen close to the fan to make sure the noise comes from it."),
        ("Tighten its screws, or fit rubber mounts between the fan and the case."),
        (
            "Run the sound test again. If the hum is still there, "
            "replacing the fan is probably the only fix."
        ),
    ]


def _separate(unused: Sequence[UnusedHeader]) -> list[str]:
    again = "Run the sound test again afterwards."
    if not unused:
        return [
            (
                "Connect the two fans to separate headers if your "
                "motherboard has a free one. Then you can run them at "
                "different speeds."
            ),
            again,
        ]
    names = listed([h.name for h in unused], "or")
    looks = "looks" if len(unused) == 1 else "look"
    return [
        (
            f"Move one of the two fans to {names}, which {looks} unused. "
            "Then you can run them at different speeds."
        ),
        (
            "First check that nothing is plugged into that header, and "
            "that your motherboard's manual allows a fan on it."
        ),
        again,
    ]


def _notes(fan: FanResult, judged: Judgement) -> list[Message]:
    percents = [s.percent for s in fan.steps]
    notes: list[Message] = []
    if judged.avoidable and (loudest := _loudest_tone(fan, judged.hums)) is not None:
        percent, freq_hz, excess_db = loudest
        notes.append(
            _note(
                f"The hum is a {freq_hz:,.0f} Hz tone at {percent:g}% speed.",
                (f"It is {excess_db:.0f} dB louder than the surrounding frequencies."),
            )
        )
    for tone in fan.fixed:
        if not tone.confirmed:
            where = listed([f"{percents[i]:g}%" for i in tone.steps])
            notes.append(
                _note(
                    (
                        f"A {tone.freq_hz:,.0f} Hz tone was detected only once, at "
                        f"{where}."
                    ),
                    "It may be background noise, so it is not counted as a hum.",
                )
            )
    if judged.avoidable:
        notes += [
            _note(
                f"There is a {t.freq_hz:,.0f} Hz tone at most speeds.",
                "No fan speed avoids it.",
            )
            for t in fan.unavoidable
        ]
    pulsing = [s.percent for s in fan.steps if s.pulses]
    if pulsing and judged.verdict != "pulses":
        where = ranges_text(runs([(s.percent, bool(s.pulses)) for s in fan.steps]))
        notes.append(_note(f"The sound pulses at {where}.", ""))
    if hidden := hidden_where(fan):
        notes.append(
            _note(
                f"Background noise masks this fan {hidden}.",
                "Its real loudness there is lower than or equal to the level "
                "shown, and a quiet hum may have been missed.",
            )
        )
    return notes + [_note("", f"{note.rstrip('.')}.") for note in fan.notes]


def _note(fact: str, text: str) -> Message:
    return Message("unknown", fact, text)


def _loudest_tone(fan: FanResult, hums: Ranges) -> tuple[float, float, float] | None:
    """Percent, Hz, and dB above the sounds around it."""
    found = [
        (tone.excess_db, step.percent, tone.freq_hz)
        for step in fan.steps
        if within(step.percent, hums)
        for tone in step.tones
    ]
    if not found:
        return None
    excess_db, percent, freq_hz = max(found)
    return percent, freq_hz, excess_db


def _table_row(
    step: StepResult, room_db: float, hums: Ranges, dba_offset_db: float | None
) -> tuple[str, ...]:
    most = "at most " if step.at_background else ""
    row = [
        f"{step.percent:g}%",
        "" if step.rpm is None else f"{step.rpm:,.0f}",
        f"{most}{_above(step, room_db):.1f}",
        "Yes" if within(step.percent, hums) else "",
    ]
    if dba_offset_db is not None:
        row.append(f"{most}{step.level_db + dba_offset_db:.0f}")
    return tuple(row)
