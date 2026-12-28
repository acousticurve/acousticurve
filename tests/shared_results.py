"""Results to share: the one of the approved picture, and the awkward ones."""

from collections.abc import Sequence
from dataclasses import replace

import numpy as np
from demo_states import LONG_NAME

from acousticurve.analysis import FanResult, StepResult
from acousticurve.dsp.badspeeds import BadRange, FixedTone
from acousticurve.dsp.pulsing import Pulse
from acousticurve.dsp.spectrum import Spectrum
from acousticurve.measure.model import SoundTestResult
from acousticurve.profile.store import FanToTest, HeatAtEnd, Profile

ROOM_DB = -80.0
MICROPHONE = "Microphone (Anna's HD Webcam)"
_HUMMING = (0.9, 1.2, 1.9, 2.8, 4.2, 12.6, 15.4, 13.1, 8.9, 10.2, 11.6, 12.9, 14.1)
_HUMMING += (15.3, 16.4, 17.5, 18.5)
_RISING = (1.0, 1.4, 2.2, 3.3, 4.9, 6.6, 8.0, 9.4, 10.7, 12.0, 13.3, 14.4, 15.6, 16.7)
_RISING += (17.7, 18.8, 19.8)
_FAINT = (1, 1.4, 1.9, 2.2, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 3.9, 5, 6.2, 7.3, 8.4, 9.5)
_FAINT += (10.6,)


def fan(
    name: str, levels: Sequence[float] = _RISING, hidden_to: float = 35
) -> FanResult:
    steps = [
        StepResult(p, p * 15, ROOM_DB + db, 1.0, p <= hidden_to, True, [], [])
        for p, db in zip(range(20, 101, 5), levels, strict=False)
    ]
    return FanResult(name, f"/{name}", steps, [], [], [], [], [])


def humming(name: str, *hums: tuple[float, float]) -> FanResult:
    """At 45 to 55%, unless told otherwise. It is louder there."""
    if not hums:
        bad = [BadRange(45, 55, None, None)]
        return replace(fan(name, _HUMMING), bad=bad)
    levels = [
        db + 8 * any(low <= percent <= high for low, high in hums)
        for percent, db in zip(range(20, 101, 5), _RISING, strict=True)
    ]
    bad = [BadRange(low, high, None, None) for low, high in hums]
    return replace(fan(name, levels), bad=bad)


def droning(name: str) -> FanResult:
    tone = FixedTone(120, tuple(range(17)), confirmed=True)
    return replace(fan(name, hidden_to=20), unavoidable=[tone])


def pulsing(name: str) -> FanResult:
    quiet = fan(name)
    pulse = [Pulse(150, 1.5, 6)]
    steps = [replace(s, pulses=pulse) if s.percent >= 40 else s for s in quiet.steps]
    return replace(quiet, steps=steps)


def unclear(name: str) -> FanResult:
    """The room is louder at most speeds."""
    return fan(name, _FAINT, 65)


def short(name: str) -> FanResult:
    return fan(name, _RISING[:3], 30)


def begun(name: str) -> FanResult:
    return fan(name, _RISING[:9])


def result(*fans: FanResult, spectra: bool = False) -> SoundTestResult:
    profile = Profile(
        MICROPHONE,
        "webcam",
        "exclusive",
        None,
        list(fans),
        measured="2026-12-28T14:32",
        room_db=ROOM_DB,
        full_speed_db=-79.0 if spectra else -55.0,
    )
    return SoundTestResult(profile, _covered() if spectra else {})


def ended(
    before: SoundTestResult,
    why: str,
    by: str,
    unfinished: FanResult | None = None,
    waiting: Sequence[str] = (),
) -> SoundTestResult:
    remaining = [FanToTest(f"/{name}", name) for name in waiting]
    if unfinished is not None:
        first = FanToTest(unfinished.identifier or "", unfinished.name)
        remaining.insert(0, first)
    heat = [HeatAtEnd("cpu", "CPU package", 86.5, 85)] if by == "heat" else []
    profile = replace(
        before.profile,
        remaining=remaining,
        ended=why,
        ended_by=by,
        unfinished=unfinished,
        heat=heat,
    )
    return replace(before, profile=profile)


def _covered() -> dict[str, Spectrum]:
    """The room, and fans that hardly add to it."""
    rng = np.random.default_rng(3)
    freqs = np.arange(20.0, 20000.0, 2.0)
    slope = -90 - 9 * np.log10(freqs / 100)
    return {
        "room": Spectrum(freqs, slope + rng.normal(0, 1.2, len(freqs))),
        "full speed": Spectrum(freqs, slope + 0.8 + rng.normal(0, 1.2, len(freqs))),
    }


USUAL = ("CPU cooler", "Rear exhaust", "Front intake", "Top exhaust")
CPU, REAR, FRONT, TOP = USUAL
STOPPED = "You stopped the test."
WARM = "The test stopped because CPU package reached 85 °C. Let the PC cool down."
DEAF = "The microphone picked up almost no difference. Put the webcam closer to the PC."
ARABIC = "مروحة خلفية"

EXAMPLES: dict[str, SoundTestResult] = {
    "one": result(fan(CPU), humming(REAR), pulsing(FRONT), fan(TOP)),
    "one-of-many": result(
        *(fan(f"Case fan {i}") for i in range(1, 6)),
        humming(REAR, (30, 35), (45, 55), (80, 90)),
        pulsing(FRONT),
        unclear(TOP),
    ),
    "single": result(humming(REAR)),
    "single-fine": result(fan(CPU)),
    "single-unclear": result(unclear(CPU)),
    "every-speed": result(droning(REAR), fan(CPU)),
    "several": result(fan(CPU), humming(REAR), humming(FRONT, (60, 60)), pulsing(TOP)),
    "several-of-many": result(
        fan(CPU),
        humming(REAR),
        pulsing(FRONT),
        droning("Chassis Fan 4"),
        short(TOP),
        fan("Side fan"),
        unclear("Bottom fan"),
    ),
    "no-hum": result(*(fan(name) for name in USUAL)),
    "no-hum-but-one": result(fan(CPU), fan(REAR), unclear(FRONT), fan(TOP)),
    "not-clear": result(*(unclear(name) for name in USUAL)),
    "not-clear-mixed": result(unclear(CPU), short(REAR), unclear(FRONT)),
    "unfinished": ended(
        result(humming(REAR), unclear(CPU)), STOPPED, "stop", begun(FRONT), [TOP]
    ),
    "unfinished-many": ended(
        result(humming(REAR), pulsing(FRONT)),
        WARM,
        "heat",
        begun(CPU),
        [TOP, "Side fan", "Bottom fan"],
    ),
    "microphone": ended(result(spectra=True), DEAF, "microphone", None, USUAL),
    "long-name": result(humming(f"{LONG_NAME} 1"), fan(f"{LONG_NAME} 2"), fan(CPU)),
    "long-names": result(
        humming(f"{LONG_NAME} 1", (30, 35), (45, 55), (80, 90)),
        droning("W" * 60),
        pulsing("风扇" * 20),
        unclear(f"{LONG_NAME} 4"),
        fan(f"{LONG_NAME} 5"),
    ),
    "right-to-left": result(humming(ARABIC), pulsing(f"{ARABIC} 2"), fan(CPU)),
    "right-to-left-rows": result(humming(ARABIC), humming(f"{ARABIC} 2"), fan(CPU)),
    "worst-note": ended(
        replace(
            result(unclear(CPU), droning(REAR)),
            profile=replace(
                result(unclear(CPU), droning(REAR)).profile,
                mode="shared",
                microphone_kind="measurement",
                loudness_compares=False,
            ),
        ),
        STOPPED,
        "stop",
        begun(FRONT),
        [TOP],
    ),
}
