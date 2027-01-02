"""Is this a good place for the microphone, and if not, what would make it better?

What counts is how far the fans stand out from the room, not how loud they are, and that
no air blows on the microphone.
"""

import logging
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from ..analysis import Recording, is_unspoiled, record
from ..dsp.airflow import (
    MOMENTS_PER_S,
    SILENCE_DB,
    Airflow,
    AirflowState,
    Moments,
    hear_moments,
    join_moments,
    judge_airflow,
    moment_size,
)
from ..dsp.arrays import Floats
from ..dsp.spectrum import Spectrum
from ..dsp.thresholds import Thresholds
from ..dsp.tones import Tone, constant_frequencies, find_tones, without
from ..dsp.weighting import a_weighting_db
from .miccheck import (
    NO_SOUND,
    TOO_LOUD,
    closer_text,
    cutoff_text,
    fades_text,
    find_faults,
    goes_silent_text,
    ignored_text,
)
from .model import MicrophoneKind
from .moving import Stillness

_logger = logging.getLogger(__name__)

GOOD_DB = 15.0
"""From here a fan can lose half of its speed, which costs about 15 dB, and still be
heard. Single fans at full speed stood out by 11 to 24 dB in November."""
USABLE_DB = 6.0
HEARD_DB = 3.0
"""Heard at least a little: enough to go on anyway."""
_NOISY_ROOM_DB = 5.0
"""How much weaker a room gets from the first to the second of these pitches when
something runs in it. A quiet room is weaker there than the microphone's own hiss,
which is even: 1.5 to 4 dB in November, and 8 to 12 dB with one fan at full speed."""
_HISS_HZ = ((2000.0, 3000.0), (4500.0, 6000.0))
_FADED_DB = 3.0
_FANS_HZ = (100.0, 5000.0)
_LOWEST_TONE_HZ = 50.0
_PARTS = tuple((100.0 * 2**n, 200.0 * 2**n) for n in range(6))
"""In Hz, each an octave, up to 6400."""
_TURNED_DOWN_DB = 8.0
"""In each of them. Less than half the volume: a smaller change changes no verdict, as
every speed is compared with the new background."""
MOVED_DB = 5.0
"""Steady fans change by less than 1 dB from one recording to the next. Half or twice
the distance changes them by up to 6."""

type Verdict = Literal["good", "usable", "not usable"]
type Finding = Literal[
    "no sound",
    "goes silent",
    "air",
    "perhaps air",
    "too loud",
    "fans ignored",
    "noisy room",
    "fans too quiet",
    "uneven sound",
    "no tones",
    "fades",
    "no high pitches",
    "air unknown",
]

_AIR = "Air is blowing on the microphone."
_OUT_OF_AIR = "Move it to the side, out of the airflow."
_STEADY_NOISE = (
    "There is steady background noise in the room, such as an "
    "air conditioner, a heater or another PC."
)
_OVERLOADED_BY_AIR = (
    "The sound was too loud for the microphone at times. Moving air can cause that."
)
_LOWER_VOLUME = (
    "The sound is too loud for the microphone. Lower its input volume in Windows' "
    "sound settings."
)
_MAY_BE_INCONCLUSIVE = 'Quieter fans may come out as "Inconclusive".'
_PERHAPS_AIR = (
    "There is a low rumble while the fans run. Air may be blowing on the microphone."
)
_AIR_UNKNOWN = (
    "This microphone does not pick up very low frequencies, so "
    "the app cannot tell whether air is blowing on it. Keep it "
    "out of the airflow."
)
_NOT_YET = "The check is finished, but this position is not good enough yet."
_ALREADY_MOVED = "If you have already moved the microphone, press Check this position."
"""What was found is about where it was while the fans were recorded."""
_LOUDNESS: tuple[Finding, ...] = ("noisy room", "fans too quiet")
"""These two can be heard live."""
_NO_LIMITS: tuple[Finding, ...] = ("no high pitches", "air unknown")
"""The microphone is like that in every place."""
_VERDICTS: tuple[Verdict, ...] = ("not usable", "usable", "good")


@dataclass(frozen=True)
class Placement:
    verdict: Verdict
    stands_out_db: float
    """The fans at full speed against the room, from 100 Hz to 5 kHz, A-weighted. Air on
    the microphone raises it too, so it means little when that was found."""
    tones: int
    """Those of the fans that the room does not have."""
    airflow: Airflow
    findings: tuple[Finding, ...]
    """The most important first."""
    cutoff_hz: float | None = None
    ignoring: tuple[str, ...] = ()
    """The fans whose speed signal shows that they stayed as they were."""
    tones_hz: tuple[float, ...] = ()
    """Those counted above, from low to high."""

    @property
    def can_go_on(self) -> bool:
        """Whether a test makes any sense here, if the user wants it anyway."""
        return self.stands_out_db >= HEARD_DB


def judge_place(
    room: Floats,
    full: Floats,
    rate: int,
    ignoring: Sequence[str] = (),
    *,
    faded: bool = False,
) -> Placement:
    """room: the ticked fans stand still. full: the same fans at full speed. faded: the
    microphone did that to them just before they were recorded."""
    th = Thresholds()
    before, after = (hear_moments(x, rate) for x in (room, full))
    airflow = judge_airflow(after, before, th)
    faults = find_faults(room, full, rate)
    if faults.silent or faults.goes_silent:
        what: Finding = "no sound" if faults.silent else "goes silent"
        return Placement("not usable", 0.0, 0, airflow, (what,))

    stands_out = _typical(after.fans_db) - _typical(before.fans_db)
    quiet, loud = (record(x, rate) for x in (room, full))
    heard = _new_tones(loud.spectrum, quiet.spectrum, th)
    tones = len(heard)
    blowing = airflow.state == "blowing"
    fades = faults.fades and (_faded(before, th) or _faded(after, th))
    fades = (fades or faded) and not blowing
    even = is_unspoiled(quiet, th) and (blowing or is_unspoiled(loud, th))
    findings: list[Finding] = []
    if blowing:
        findings.append("air")
    if airflow.state == "possible":
        findings.append("perhaps air")
    if faults.clipped:
        findings.append("too loud")
    if stands_out < GOOD_DB:
        findings.append(_why_weak(stands_out, quiet, faults.cutoff_hz, ignoring, th))
    if fades:
        findings.append("fades")
    elif not even:
        findings.append("uneven sound")
    if tones == 0 and stands_out >= USABLE_DB:
        findings.append("no tones")
    limits = bool(findings)
    if faults.cutoff_hz is not None:
        findings.append("no high pitches")
    if airflow.state == "unknown":
        findings.append("air unknown")

    verdict: Verdict = "usable" if limits else "good"
    if stands_out < USABLE_DB or airflow.reaches_fans:
        verdict = "not usable"
    _logger.info(
        "Microphone position: %s, fans %.1f dB above background noise, "
        "%d tones, airflow %s (%.1f dB, gusts %.1f dB, falls %.1f dB), %s",
        verdict,
        stands_out,
        tones,
        airflow.state,
        airflow.rise_db,
        airflow.gusts_db,
        airflow.falls_db,
        ", ".join(findings) or "nothing else",
    )
    return Placement(
        verdict,
        stands_out,
        tones,
        airflow,
        tuple(findings),
        faults.cutoff_hz,
        tuple(ignoring),
        tuple(sorted(tone.freq_hz for tone in heard)),
    )


def as_hint(placement: Placement) -> Placement:
    """Without the claim that air blows on the microphone, only that it may."""
    findings = ("perhaps air" if f == "air" else f for f in placement.findings)
    return replace(placement, findings=tuple(findings))


def is_better(one: Placement, other: Placement) -> bool:
    """Whether to prefer the first place. One in the airflow never wins by loudness."""
    return _rank(one) > _rank(other)


def describe(placement: Placement, kind: MicrophoneKind) -> list[str]:
    """What was found, for the user; the most important first."""
    texts = [_finding_text(f, placement, kind) for f in placement.findings]
    if placement.verdict == "good":
        texts.insert(0, f"The fans {_louder(placement)}.")
    return texts


def is_turned_down(before: Floats, room: Floats, rate: int) -> bool:
    """Whether the microphone hears less than it did, by two recordings of the room.

    Something that was switched off is not that: it was loud at some pitches, while the
    microphone's own hiss stays at others.
    """
    th = Thresholds()
    was, now = (record(x, rate) for x in (before, room))
    if was.loudness.silent or now.loudness.silent:
        return now.loudness.silent and not was.loudness.silent
    if not (is_unspoiled(was, th) and is_unspoiled(now, th)):
        return False
    fell = was.spectrum.level_db - now.spectrum.level_db
    freqs = was.spectrum.freqs
    parts = (
        float(np.median(fell[(freqs >= low) & (freqs < high)])) for low, high in _PARTS
    )
    return min(parts) >= _TURNED_DOWN_DB


def louder_by_db(
    before: tuple[Floats, Floats], now: tuple[Floats, Floats], rate: int
) -> float | None:
    """How much louder the fans are than they were. Both: the room, and the same fans at
    the same speed. None if that cannot be told."""
    th = Thresholds()
    levels: list[float] = []
    for room, fans in (before, now):
        quiet, loud = (_typical(hear_moments(x, rate).fans_db) for x in (room, fans))
        if loud - quiet < USABLE_DB or not is_unspoiled(record(fans, rate), th):
            return None
        levels.append(float(10 * np.log10(10 ** (loud / 10) - 10 ** (quiet / 10))))
    return levels[1] - levels[0]


def last_loudness(placement: Placement) -> str:
    """For somebody who has moved the microphone since."""
    return f"At the last check, the fans {_louder(placement, 'were')}."


def not_good_enough(
    placement: Placement, kind: MicrophoneKind, reason: str = ""
) -> tuple[str, str]:
    """A title that says what was found, and a text with the one thing to do about it.
    reason: why a position that was good enough no longer is."""
    what = placement.findings[0] if placement.findings else None
    match what:
        case "air" | "perhaps air":
            may = "is" if what == "air" else "may be"
            title = f"Air {may} blowing on the microphone"
            to_do = (
                "Move the microphone to the side, out of the airflow, then check again."
            )
        case "too loud":
            title = "The sound is too loud for the microphone"
            to_do = (
                "Lower the microphone's input volume in Windows' sound settings, then "
                "check again."
            )
        case "noisy room":
            title = "The background noise is too loud"
            to_do = (
                "Turn off what makes a steady noise, such as an air conditioner, a "
                "heater or another PC, then check again."
            )
        case _:
            title = "The fans are too quiet at this position"
            to_do = closer_text(kind)
    measured = last_loudness(placement)
    if _in_air(placement.findings):
        measured += " Air can raise this value."
    elif placement.stands_out_db < GOOD_DB:
        measured += f" Aim for {GOOD_DB:.0f} dB or more."
    texts = (_NOT_YET, reason, to_do, _ALREADY_MOVED, measured)
    return title, " ".join(text for text in texts if text)


def advise(placement: Placement, kind: MicrophoneKind) -> list[str]:
    """Each finding with what to do about it, the most important first. Without how
    loud the fans are."""
    return [_advice(f, placement, kind) for f in placement.findings]


def too_loud_text(findings: Sequence[Finding]) -> str:
    """Gusts overload a microphone too, and then its volume is not to blame."""
    if _in_air(findings):
        return _OVERLOADED_BY_AIR
    return TOO_LOUD if {*_LOUDNESS}.isdisjoint(findings) else _LOWER_VOLUME


def _in_air(findings: Sequence[Finding]) -> bool:
    return not {"air", "perhaps air"}.isdisjoint(findings)


def _advice(finding: Finding, placement: Placement, kind: MicrophoneKind) -> str:
    match finding:
        case "noisy room":
            text = _STEADY_NOISE
        case "fans too quiet":
            text = _MAY_BE_INCONCLUSIVE
        case _:
            text = _finding_text(finding, placement, kind)
    return f"{text} {_step(finding, placement.findings, kind)}".strip()


def _step(finding: Finding, findings: Sequence[Finding], kind: MicrophoneKind) -> str:
    """Empty where the finding says it itself, or where something else comes first."""
    if finding in ("air", "perhaps air"):
        return "Move it to the side, out of the airflow, then check again."
    if _in_air(findings):
        return ""
    match finding:
        case "noisy room":
            return "Turn off what you can, then check again."
        case "uneven sound":
            return "Stay quiet, leave the microphone alone, then check again."
        case "fans too quiet" | "no tones" if "too loud" not in findings:
            return closer_text(kind)
        case _:
            return ""


def _why_weak(
    stands_out: float,
    room: Recording,
    cutoff_hz: float | None,
    ignoring: Sequence[str],
    th: Thresholds,
) -> Finding:
    if ignoring and stands_out < HEARD_DB:
        return "fans ignored"
    heard = cutoff_hz is None or cutoff_hz >= _HISS_HZ[1][1]
    if heard and is_unspoiled(room, th) and _fall_db(room.spectrum) >= _NOISY_ROOM_DB:
        return "noisy room"
    return "fans too quiet"


def _finding_text(finding: Finding, placement: Placement, kind: MicrophoneKind) -> str:
    match finding:
        case "no sound":
            return NO_SOUND
        case "goes silent":
            return goes_silent_text(kind)
        case "air":
            return _AIR
        case "perhaps air":
            return _PERHAPS_AIR
        case "too loud":
            return too_loud_text(placement.findings)
        case "fans ignored":
            return ignored_text(placement.ignoring)
        case "noisy room":
            return f"The fans {_louder(placement)}. {_STEADY_NOISE}"
        case "fans too quiet":
            return f"The fans {_louder(placement)}. {_MAY_BE_INCONCLUSIVE}"
        case "uneven sound":
            return "There was an intermittent noise during the recording."
        case "no tones":
            return (
                "No clear fan tone was found. Fans without an RPM reading "
                'may come out as "Inconclusive".'
            )
        case "fades":
            return fades_text(kind)
        case "no high pitches":
            return cutoff_text(placement.cutoff_hz or 0.0, kind)
        case "air unknown":
            return _AIR_UNKNOWN


def _louder(placement: Placement, are: str = "are") -> str:
    return f"{are} {louder_text(placement)}"


def louder_text(placement: Placement) -> str:
    """Of the fans."""
    if placement.stands_out_db < 1:
        return "no louder than the background noise"
    return f"{placement.stands_out_db:.0f} dB louder than the background noise"


def _rank(placement: Placement) -> tuple[int, bool, float]:
    dry = placement.airflow.state != "blowing"
    return _VERDICTS.index(placement.verdict), dry, placement.stands_out_db


def _new_tones(full: Spectrum, room: Spectrum, th: Thresholds) -> list[Tone]:
    known = constant_frequencies([], [room], np.array([]), th)
    tones = find_tones(full, th.tone_excess_db, _LOWEST_TONE_HZ, _FANS_HZ[1])
    return without(tones, known, th)


def _fall_db(room: Spectrum) -> float:
    plain = room.level_db - a_weighting_db(room.freqs)
    first, second = (
        float(np.median(plain[(room.freqs >= low) & (room.freqs <= high)]))
        for low, high in _HISS_HZ
    )
    return first - second


def _faded(moments: Moments, th: Thresholds) -> bool:
    """Weaker at the end and steady there, unlike somebody who talks."""
    third = len(moments) // 3
    first, last = moments.fans_db[:third], moments.fans_db[-third:]
    low, high = np.percentile(last, [10, 90])
    fell = _typical(first) - _typical(last)
    return fell >= _FADED_DB and float(high - low) <= th.max_spread_db


def _typical(levels: Floats) -> float:
    return float(np.median(levels))


type Advice = Literal[
    "no sound",
    "listening",
    "out of the air",
    "further away",
    "hold still",
    "closer",
    "stay",
]

_FADES_IN_S = 3
_FADES_AT_ONCE = 0.25
"""So much of a fade comes in the first of these seconds."""
_JUMPS = 0.15
"""A fade is fastest as it begins. If half a second later on takes this share of it more
than the first, somebody moved the microphone away."""
_WINDOW = int(2.5 * MOMENTS_PER_S)
_FEWEST = MOMENTS_PER_S
_RECENT = MOMENTS_PER_S
_SMOOTHING = 0.25
"""How much of each new value counts, eight times a second."""
_AGREED = MOMENTS_PER_S
"""New advice has to hold for a second before it shows,"""
_SHOWN = 2 * MOMENTS_PER_S
"""and the old one stays for at least two."""
_GUSTS_REST = 3 * MOMENTS_PER_S
"""A sign of air counts for this long, as gusts come and go."""
_MARGIN_DB = 2.0
"""Good is lost only this far below where it was won."""
_RESTLESS_DB = 2.0
"""From one moment to the next, typically: talking, or a hand on the microphone. Moving
nearer changes the level once, and steady fans change it by 0.3 dB."""


@dataclass(frozen=True)
class LivePlace:
    stands_out_db: float
    """Smoothed. It does not rise while air blows on the microphone."""
    share: float
    """For the bar, from 0 to 1. A good place begins at GOOD_SHARE."""
    advice: Advice
    sentence: str
    good: bool = False
    """Never while there is a sign of air, or something that only a check can clear."""
    hint: str = ""
    """About air that is not sure."""
    at_least: bool = False
    """The fans may stand out by more, as they did not stand still before."""


_KNOWN_LATER = (
    "Closer to the PC is better. Whether it is close enough here is known once the "
    "fans have stopped."
)
_LOUD_ENOUGH = (
    "The fans are clearly louder than the background noise. Closer to the PC is better."
)
_LEAVE_THE_AIR = (
    "The fans are loud enough here. If the microphone is out of the airflow, press "
    "Check this position."
)
"""True for somebody who has moved it already, too."""
_CHECK_IT = (
    "The fans are loud enough here. Press Check this position to see whether the "
    "rest is better now."
)
_FULL_BAR_DB = 25.0
GOOD_SHARE = GOOD_DB / _FULL_BAR_DB


class PlaceGuide:
    """Judges the place while people move the microphone and the fans run at full speed.

    add may be called from the thread of the sound; now is safe to read from any other.
    """

    def __init__(
        self,
        room: Floats | None,
        rate: int,
        kind: MicrophoneKind,
        findings: Sequence[Finding] = (),
        *,
        at_least: bool = False,
    ) -> None:
        """room: recorded just before, while the fans stood still. findings: of the
        last check. at_least: the fans ran as usual in that recording. The room alone is
        no louder than that, so what stands out from it does so from the room too.
        Without a room, nobody knows how far the fans stand out."""
        self._in_air = _in_air(findings)
        self._is_open = not {*_LOUDNESS, *_NO_LIMITS}.issuperset(findings)
        """Only another check can clear one of them."""
        self._rate = rate
        self._kind = kind
        self._th = Thresholds()
        self._room = None if room is None else hear_moments(room, rate)
        self._at_least = at_least
        self.stillness = Stillness()
        self._course: list[float] = []
        """All levels of the fans since the beginning."""
        self._waiting: Floats = np.zeros(0)
        self._recent: deque[Moments] = deque(maxlen=_WINDOW)
        self._clipped: deque[bool] = deque(maxlen=_RECENT)
        self._clipping = False
        self._value: float | None = None
        self._candidate: Advice = "listening"
        self._agreed = 0
        self._shown = _SHOWN
        self._windy = 0
        """For how many moments more a sign of air counts."""
        self.now = LivePlace(
            0.0, 0.0, "listening", _live_text("listening", kind), at_least=at_least
        )

    @property
    def faded(self) -> bool:
        """Steady sound got weaker from the beginning on and never stronger, as noise
        suppression does it. People do not begin at once to move the microphone."""
        seconds = len(self._course) // MOMENTS_PER_S
        if seconds < _FADES_IN_S:
            return False
        course = np.array(self._course[: seconds * MOMENTS_PER_S])
        levels = np.median(course.reshape(seconds, MOMENTS_PER_S), axis=1)
        fell = float(levels[0] - levels[-1])
        begun = float(levels[0] - levels[_FADES_IN_S - 1])
        rises = float(np.max(levels - np.minimum.accumulate(levels)))
        if fell < _FADED_DB or begun < _FADES_AT_ONCE * fell or rises > 1.0:
            return False
        size = MOMENTS_PER_S // 2
        halves = np.median(sliding_window_view(course, size), axis=1)
        falls = halves[:-size] - halves[size:]
        later, first = (float(np.max(part)) for part in (falls[2:], falls[:2]))
        return later - first <= _JUMPS * fell

    def add(self, samples: Floats, clipped: bool = False) -> None:
        self._clipping |= clipped
        self._waiting = np.concatenate([self._waiting, samples])
        size, step = moment_size(self._rate), self._rate // MOMENTS_PER_S
        while len(self._waiting) >= size:
            moment = hear_moments(self._waiting[:size], self._rate)
            self._recent.append(moment)
            self.stillness.add(moment)
            self._course.extend(moment.fans_db.tolist())
            self._waiting = self._waiting[step:]
            self._clipped.append(self._clipping)
            self._clipping = False
            self._judge()

    def _judge(self) -> None:
        if all(float(m.fans_db[0]) <= SILENCE_DB for m in self._recent):
            self._say("no sound")
            return
        if self.now.advice == "no sound":  # it has just been switched on
            self._recent = deque([self._recent[-1]], maxlen=_WINDOW)
            self._value = None
            self._say("listening")
        # Gusts come and go, and only a good place can be recorded within seconds.
        if len(self._recent) < (_WINDOW if self._at_least else _FEWEST):
            return
        moments = join_moments(self._recent)
        room = self._room = self._room or moments
        heard = _typical(moments.fans_db[-_RECENT:]) - _typical(room.fans_db)
        air = judge_airflow(moments, room, self._th).state
        if self._at_least and air != "blowing":
            air = "none"  # fans that ran before hide what would tell
        blowing = air == "blowing"
        windy = air in ("blowing", "possible")
        self._windy = _GUSTS_REST if windy else max(self._windy - 1, 0)
        if self._value is None:
            self._value = 0.0 if blowing else heard
        elif not blowing or heard < self._value:
            self._value += _SMOOTHING * (heard - self._value)
        self._change(self._wanted(moments, self._value, blowing))
        advice = self.now.advice
        if self._shown == 0:
            advice = self._candidate
        windy = self._windy > 0
        good = advice == "stay" and not windy and not self._is_open
        if advice == "stay" and not good:
            # Air that it notices no more may still be there, and only weaker.
            sentence = _LEAVE_THE_AIR if windy or self._in_air else _CHECK_IT
        elif advice == "further away" and (windy or self._in_air):
            sentence = f"{_OVERLOADED_BY_AIR} {_OUT_OF_AIR}"
        elif advice == "closer" and self._at_least:
            loud = self._value >= USABLE_DB
            sentence = _LOUD_ENOUGH if loud else _KNOWN_LATER
        else:
            sentence = _live_text(advice, self._kind)
        self.now = LivePlace(
            self._value,
            min(max(self._value / _FULL_BAR_DB, 0.0), 1.0),
            advice,
            sentence,
            good,
            _live_hint(advice, air, windy=windy),
            self._at_least,
        )

    def _say(self, advice: Advice) -> None:
        """Without anything that could be judged."""
        text = _live_text(advice, self._kind)
        self.now = LivePlace(0.0, 0.0, advice, text, at_least=self._at_least)

    def _wanted(self, moments: Moments, value: float, blowing: bool) -> Advice:
        if blowing:
            return "out of the air"
        if any(self._clipped):
            return "further away"
        if _typical(np.abs(np.diff(moments.fans_db))) > _RESTLESS_DB:
            return "hold still"
        good_from = GOOD_DB - (_MARGIN_DB if self.now.advice == "stay" else 0)
        return "stay" if value >= good_from else "closer"

    def _change(self, wanted: Advice) -> None:
        """Count how long the new advice held; 0 in _shown means that it shows now."""
        self._agreed = self._agreed + 1 if wanted == self._candidate else 1
        self._candidate = wanted
        self._shown += 1
        first = self.now.advice == "listening"
        ready = self._agreed >= _AGREED and self._shown >= _SHOWN
        if wanted != self.now.advice and (first or ready):
            self._shown = 0


def _live_hint(advice: Advice, air: AirflowState, *, windy: bool) -> str:
    if advice == "out of the air":
        return ""
    if windy:
        return _PERHAPS_AIR
    return _AIR_UNKNOWN if air == "unknown" else ""


def _live_text(advice: Advice, kind: MicrophoneKind) -> str:
    match advice:
        case "no sound":
            return NO_SOUND
        case "listening":
            return "Listening to the fans."
        case "out of the air":
            return f"{_AIR} {_OUT_OF_AIR}"
        case "further away":
            return TOO_LOUD
        case "hold still":
            return (
                "The sound level keeps changing. Hold the microphone still "
                "and stay quiet."
            )
        case "closer":
            return f"{closer_text(kind)} Point it at the case."
        case "stay":
            return "This is a good spot. Leave the microphone here."
