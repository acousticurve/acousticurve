"""Made-up pages in every state of the design, for tests and pictures of the window."""

import math
from pathlib import Path

from acousticurve.measure.model import MicrophoneKind
from acousticurve.ui.pages import (
    Bar,
    BarState,
    ChartPoint,
    Colours,
    FanInTest,
    FanPage,
    FanRow,
    FansPage,
    FansStatus,
    HeatRow,
    LivePage,
    Message,
    MicrophonePage,
    MicrophoneRow,
    Need,
    Next,
    Page,
    PartOfTest,
    RailStep,
    ResultRow,
    ResultsPage,
    SoundTestPage,
    StartPage,
    StepOfTest,
    Strip,
)
from acousticurve.units import TemperatureUnit

SPEEDS = tuple(range(20, 101, 5))
CPU = (1.6, 2.4, 3.6, 5.1, 6.8, 8.2, 9.7, 11, 12.4, 13.6, 14.9, 16.1, 17.2, 18.4, 19.5)
CPU += (20.6, 21.7)
REAR = (0.9, 1.2, 1.9, 2.8, 4.2, 12.6, 15.4, 13.1, 8.9, 10.2, 11.6, 12.9, 14.1, 15.3)
REAR += (16.4, 17.5, 18.5)
FRONT = (1.1, 1.5, 2.1, 2.9, 4.4, 6, 7.5, 8.9, 10.3, 11.6, 12.8, 14, 15.1, 16.2, 17.3)
FRONT += (18.3, 19.3)
TOP = (1, 1.4, 2.2, 3.3, 4.9, 6.6, 8, 9.4, 10.7, 12, 13.3, 14.4, 15.6, 16.7, 17.7)
TOP += (18.8, 19.8)
LOUDEST = 22.0
LONG_NAME = "Микрофон (High Definition Audio Device, Rückseite <links> & rechts)"

_FLOW: tuple[tuple[Page, str], ...] = (
    ("start", "Start"),
    ("microphone", "Microphone"),
    ("fans", "Fans"),
    ("test", "Sound test"),
    ("results", "Results"),
)
_TOO_WARM = "The test starts below 75 °C."
_COOL_DOWN = "Close games and other heavy programs, then wait a few minutes."
_BACK = "Your fans are back on your own settings."


def _state(percent: int, hidden_to: int, hums: tuple[int, int] | None) -> BarState:
    if hums is not None and hums[0] <= percent <= hums[1]:
        return "hums"
    return "hidden" if percent <= hidden_to else "measured"


def strip(
    levels: tuple[float, ...],
    hidden_to: int,
    spoken: str,
    hums: tuple[int, int] | None = None,
    done: int = len(SPEEDS),
    now: int | None = None,
) -> Strip:
    """done: how many speeds are measured. now: the one that is being heard."""
    bars: list[Bar] = []
    for i, (percent, level) in enumerate(zip(SPEEDS, levels, strict=True)):
        state = _state(percent, hidden_to, hums)
        if i == now:
            state = "measuring"
        elif i >= done:
            state = "waiting"
        bars.append(Bar(percent, level / LOUDEST, state))
    return Strip(tuple(bars), spoken)


class ExamplePages:
    """Satisfies Pages. state picks one of the design's states of the page."""

    def __init__(self, page: Page = "start", state: str = "") -> None:
        self.page: Page = page
        self.state = state
        self.calls: list[tuple[object, ...]] = []
        self.problem: str | None = None
        self.closing = False
        self.can_close = False
        self.testing = state in ("running", "stopping", "room") or (
            page == "test" and state == "many"
        )
        self.temperature_unit: TemperatureUnit = "same"
        self.colours: Colours = "dark"
        self.minutes_left = 11
        self.frame = 0

    def rail(self) -> tuple[RailStep, ...]:
        page = "results" if self.page == "fan" else self.page
        order = [p for p, _ in _FLOW]
        at = order.index(page) if page in order else 3
        return tuple(
            RailStep(
                p,
                label,
                "current" if p == page else "done" if i < at else "later",
                not self.testing or p == "test",
            )
            for i, (p, label) in enumerate(_FLOW)
        )

    def status(self) -> FansStatus:
        if self.state == "missing":
            return FansStatus("lost", "Not connected", "FanControl isn't running")
        if self.state == "stopping":
            return FansStatus("test", "Going back", "To your own settings")
        if self.testing:
            return FansStatus("test", "Under test", "CPU 47 °C · Graphics 41 °C")
        if self.state == "warm":
            return FansStatus(
                "own",
                "On your own settings",
                "CPU 84 °C · Graphics 52 °C",
                "CPU too warm to test",
            )
        return FansStatus("own", "On your own settings", "CPU 45 °C · Graphics 40 °C")

    def start_page(self) -> StartPage:
        missing, warm = self.state == "missing", self.state == "warm"
        control = Need("FanControl", Message("good", "", "Running, with 6 fans"))
        heat = Need("A cool PC", Message("good", "", "CPU 45 °C, graphics card 40 °C"))
        after = Next("Set up the microphone", "About 20 to 30 minutes, mostly waiting")
        if missing:
            control = Need(
                "FanControl",
                Message(
                    "problem", "", "FanControl isn't running. Start it, then try again."
                ),
                button="try-again",
            )
            heat = Need(
                "A cool PC", Message("unknown", "", "Shown once FanControl runs.")
            )
            after = Next("Set up the microphone", "Start FanControl first.", False)
        if warm:
            heat = Need(
                "A cool PC",
                Message("problem", "The CPU is at 84 °C.", _TOO_WARM),
                _COOL_DOWN,
            )
            after = Next(
                "Set up the microphone",
                "You can set everything up while the PC cools down.",
            )
        heard = Message("good", "", "HD Webcam, USB Headset and 1 more")
        return StartPage((control, Need("A microphone", heard), heat), after)

    def microphone_page(self) -> MicrophonePage:
        state = self.state
        virtual, none = state == "virtual", state == "none"
        off = state in ("off", "virtual", "none", "taken")
        kind: MicrophoneKind | None = "webcam"
        advice = "Leave it where it is, and do not move it during the test."
        message = Message(
            "good", "", "It hears you. The bar jumped when you tapped the desk."
        )
        if state == "unsure" or virtual:
            kind = None
            advice = (
                "Put it near the PC if you can, and do not move it during the test."
            )
        if state == "off":
            message = Message(
                "unknown",
                "",
                "Start listening, then tap the desk. "
                "Meanwhile, other programs may lose the microphone.",
            )
        if state == "taken":
            message = Message(
                "problem",
                "",
                "Another program is using the microphone. Close it there.",
            )
        if virtual:
            message = Message(
                "problem",
                "",
                "Another program makes this sound and may remove the hum from it. "
                "Choose a real microphone if you can.",
            )
        if none:
            kind = None
            advice = (
                "A webcam on the monitor or a headset laid next to the PC is enough."
            )
            message = Message(
                "unknown", "", "Plug in a webcam or a headset, then press Refresh."
            )
        measurement = state == "calibration"
        if measurement:
            kind = "measurement"
            advice = "Put it on a stand near the PC, out of the breeze of the fans."
        long = state == "long"
        real = (
            MicrophoneRow(0, "HD Webcam", "webcam", not virtual and not long),
            MicrophoneRow(1, "USB Headset", "headset", False),
            MicrophoneRow(2, "USB Audio Device", None, False),
        )
        if long:
            real = (
                *real,
                MicrophoneRow(6, LONG_NAME, None, True),
                MicrophoneRow(
                    7,
                    "麦克风阵列 (适用于数字麦克风的英特尔智音技术)",
                    "built-in",
                    False,
                ),
            )
        return MicrophonePage(
            real=() if none else real,
            virtual=(
                MicrophoneRow(3, "Mixer Out 1", None, virtual),
                MicrophoneRow(4, "Mixer Out 2", None, False),
                MicrophoneRow(5, "Noise Remover", None, False),
            ),
            kind=kind,
            advice=advice,
            state="off" if off else "on",
            message=message,
            can_retry=state == "taken",
            level=None if off else 16 / 48,
            highest=None if off else 28 / 48,
            calibration="1234567.txt" if measurement else None,
            volume_confirmed=False,
            next=Next(
                "Choose the fans",
                "Start listening to check the microphone." if off else "",
                not off,
            ),
        )

    def fans_page(self) -> FansPage:
        if self.state == "empty":
            next_page = Next(
                "Continue to the sound test", "Tick at least one fan.", False
            )
            return FansPage((), (), "", (), None, next_page)
        warm, none = self.state == "warm", self.state == "none"
        many = tuple(
            FanRow(f"{i}", f"{LONG_NAME} {i}", True, 40, "1,040 rpm") for i in range(12)
        )
        return FansPage(
            fans=many
            if self.state == "many"
            else (
                FanRow("cpu", "CPU cooler", not none, 38, "690 rpm"),
                FanRow("rear", "Rear exhaust", not none, 42, "610 rpm"),
                FanRow("front", "Front intake", not none, 35, "540 rpm"),
                FanRow("top", "Top exhaust", not none, 40, "650 rpm"),
            ),
            maybe_pumps=(
                FanRow("pump", "AIO pump", False, 100, "2,800 rpm"),
                FanRow("chassis", "Chassis Fan 4", False, 60, "No signal"),
            ),
            unused="Not listed, because they look unused: "
            "System Fan #2 and System Fan #3.",
            heat=(
                HeatRow(
                    "CPU",
                    "84 °C" if warm else "45 °C",
                    0.84 if warm else 0.45,
                    0.85,
                    "Fans at full speed from 85 °C",
                    "CPU package",
                    warm,
                ),
                HeatRow(
                    "Graphics card",
                    "40 °C",
                    0.4,
                    0.8,
                    "Fans at full speed from 80 °C",
                    "GPU core",
                ),
                HeatRow(
                    "Memory",
                    "42 °C",
                    0.42,
                    0.7,
                    "Fans at full speed from 70 °C",
                    "The hotter of 2 modules",
                ),
            ),
            warning=Message(
                "problem", "The CPU is at 84 °C.", f"{_TOO_WARM} {_COOL_DOWN}"
            )
            if warm
            else None,
            next=Next(
                "Continue to the sound test",
                "Tick at least one fan." if none else "4 fans, about 18 minutes",
                not none,
            ),
        )

    def test_page(self) -> SoundTestPage:
        if self.testing:
            return self._running()
        message: Message | None = None
        if self.state == "stopped":
            message = Message("good", "You stopped the test.", _BACK)
        if self.state == "failed":
            message = Message(
                "problem",
                "The test ended, because the CPU got too warm.",
                f"{_BACK} Close heavy programs, let the PC cool down and start again.",
            )
        warm = self.state == "warm"
        steps = (
            StepOfTest(
                "Your microphone is checked",
                "The fans run quietly, then at full speed once. That is loud.",
                "1 minute",
            ),
            StepOfTest(
                "All fans stop for about 10 seconds",
                "This is to hear how quiet your room is. Pumps keep running.",
                "10 seconds",
            ),
            StepOfTest(
                "Each fan runs from slow to fast",
                "CPU cooler, Rear exhaust, Front intake and Top exhaust.",
                "4 minutes each",
            ),
            StepOfTest(
                "Your own fan settings come back",
                "Also when you press Stop, or if AcoustiCurve closes.",
                "A few seconds",
            ),
        )
        too_warm = Message(
            "problem", "The CPU is at 84 °C.", f"{_TOO_WARM} {_COOL_DOWN}"
        )
        return SoundTestPage(
            running=False,
            title="What happens in the sound test",
            text="It takes about 18 minutes for 4 fans, and works by itself.",
            message=message,
            steps=steps,
            warning=too_warm if warm else None,
            minutes_left=None,
            parts=(),
            fans=(),
            stopping=False,
            next=Next(
                "Start the sound test" if message is None else "Start again",
                "You can start once the CPU is below 75 °C." if warm else "",
                not warm,
            ),
        )

    def _running(self) -> SoundTestPage:
        if self.state == "many":
            return self._running_many()
        room = self.state == "room"
        title, text = (
            "Listening to Rear exhaust at 50 %",
            "Fan 2 of 4. It gets loud at times.",
        )
        if room:
            title = "All fans are off"
            text = "Hearing how quiet your room is. They start again in a few seconds."
        if self.state == "stopping":
            title, text = "Stopping", "Giving your fans back to FanControl."
        waiting = Message("none", "", "Waiting")
        done = Message("good", "", "No hum at any speed")
        now = Message("none", "", "Now at 50 %, 760 rpm")
        started = 0 if room else 6
        return SoundTestPage(
            running=True,
            title=title,
            text=text,
            message=None,
            steps=(),
            warning=None,
            minutes_left=self.minutes_left,
            parts=(
                PartOfTest("Room", 1 / 13, 0.7 if room else 1, room),
                PartOfTest("CPU cooler", 3 / 13, 0 if room else 1, False),
                PartOfTest("Rear exhaust", 3 / 13, 0 if room else 0.34, not room),
                PartOfTest("Front intake", 3 / 13, 0, False),
                PartOfTest("Top exhaust", 3 / 13, 0, False),
            ),
            fans=(
                FanInTest(
                    "CPU cooler",
                    waiting if room else done,
                    strip(
                        CPU,
                        25,
                        "CPU cooler, loudness from 20 to 100 % speed. No hum.",
                        done=0 if room else 17,
                    ),
                ),
                FanInTest(
                    "Rear exhaust",
                    waiting if room else now,
                    strip(
                        REAR,
                        35,
                        f"Rear exhaust: {started} of 17 speeds measured",
                        done=started,
                        now=None if room else 6,
                    ),
                ),
                FanInTest(
                    "Front intake",
                    waiting,
                    strip(FRONT, 35, "Front intake: 0 of 17 speeds measured", done=0),
                ),
                FanInTest(
                    "Top exhaust",
                    waiting,
                    strip(TOP, 30, "Top exhaust: 0 of 17 speeds measured", done=0),
                ),
            ),
            stopping=self.state == "stopping",
            next=Next("", ""),
        )

    def _running_many(self) -> SoundTestPage:
        waiting = strip(TOP, 30, "0 of 17 speeds measured", done=0)
        return SoundTestPage(
            running=True,
            title=f"Listening to {LONG_NAME} at 50 %",
            text="Fan 1 of 12. It gets loud at times.",
            message=None,
            steps=(),
            warning=None,
            minutes_left=52,
            parts=(
                PartOfTest("Room", 0.04, 1, False),
                *(
                    PartOfTest(f"{LONG_NAME} {i}", 0.08, 0.3 * (i == 0), i == 0)
                    for i in range(12)
                ),
            ),
            fans=tuple(
                FanInTest(f"{LONG_NAME} {i}", Message("none", "", "Waiting"), waiting)
                for i in range(12)
            ),
            stopping=False,
            next=Next("", ""),
        )

    def results_page(self) -> ResultsPage:
        fine = "Every speed is fine."
        rows = (
            ResultRow(
                1,
                "hums",
                "Rear exhaust hums at 45 to 55 %",
                "Keep it at 40 % or below, or at 60 % or above.",
                "How to avoid it",
                strip(
                    REAR,
                    35,
                    "Rear exhaust, loudness from 20 to 100 % speed. "
                    "Rear exhaust hums at 45 to 55 %.",
                    (45, 55),
                ),
            ),
            ResultRow(
                2,
                "pulses",
                "Front intake pulses from 40 % up",
                "Two fans at almost the same speed swell and fade together.",
                "What you can do",
                strip(FRONT, 35, "Front intake pulses from 40 % up."),
            ),
            ResultRow(
                0,
                "fine",
                "CPU cooler does not hum",
                fine,
                "Details",
                strip(CPU, 25, "CPU cooler does not hum."),
            ),
            ResultRow(
                3,
                "fine",
                "Top exhaust does not hum",
                fine,
                "Details",
                strip(TOP, 30, "Top exhaust does not hum."),
            ),
        )
        messages: tuple[Message, ...] = ()
        if self.state == "filtered":
            messages = (
                Message(
                    "problem",
                    "",
                    "Windows may have filtered this microphone, "
                    "so a steady hum can read too low.",
                ),
            )
        saved = self.state == "saved"
        return ResultsPage(
            title="One of your 4 fans hums, and one pulses",
            text="Keep Rear exhaust away from 45 to 55 %, and the hum is gone.",
            messages=messages,
            rows=rows[:2] if self.state == "partial" else rows,
            measured="Measured today with HD Webcam",
            can_save=not saved,
            saved="Saved as Results 28 December." if saved else "",
            saved_file=str(Path("data", "results.json")) if saved else None,
            remaining="Test the 2 remaining fans" if self.state == "partial" else "",
        )

    def fan_page(self) -> FanPage:
        hums = (45, 55)
        return FanPage(
            title="Rear exhaust hums at 45 to 55 %",
            text="Keep it at 40 % or below, or at 60 % or above.",
            actions=(
                "Open FanControl and choose the curve of Rear exhaust.",
                "Put a point at 40 % and the next one at 60 %, one degree apart, so "
                + "the fan jumps over the hum.",
                "Save, then listen while the PC warms up.",
            ),
            points=tuple(
                ChartPoint(
                    p,
                    db,
                    p * 14.6,
                    "hums" if 45 <= p <= 55 else "hidden" if p <= 35 else "measured",
                )
                for p, db in zip(SPEEDS, REAR, strict=True)
            ),
            hums=((42.5, 57.5),),
            hums_label="Hums 45 to 55 %",
            top_db=24,
            notes=(
                Message(
                    "unknown",
                    "The hum is a tone at 113 Hz at 50 %.",
                    "It is 11 dB louder than the speeds around it lead you to expect, "
                    "and was there again when that speed was repeated.",
                ),
                Message(
                    "unknown",
                    "A tone at 1,920 Hz was heard once, at 80 %.",
                    "It may be something else in the room, so it does not count.",
                ),
            ),
            header=("Speed", "Turns per minute", "dB above the room", "Hums"),
            table=tuple(
                (
                    f"{p} %",
                    f"{p * 14.6:.0f}",
                    f"{'at most ' if p <= 35 else ''}{db:.1f}",
                    "Yes" if hums[0] <= p <= hums[1] else "",
                )
                for p, db in zip(SPEEDS, REAR, strict=True)
            ),
        )

    def live_page(self) -> LivePage:
        if self.state == "off":
            return LivePage("off", None, (), (), (), (), (0, 1), ())
        freqs = tuple(20 * 1000 ** (i / 259) for i in range(260))

        def level(freq: float) -> float:
            total = 6 + 17 * math.exp(-(math.log2(freq / 900) ** 2) / 14)
            for tone, strength in ((113, 30), (226, 11), (339, 7)):
                total += strength * math.exp(-(math.log2(freq / tone) ** 2) * 900)
            return total

        now = tuple(
            level(f) + 1.4 * math.sin(i * 2.3 + self.frame) * math.sin(i * 0.7)
            for i, f in enumerate(freqs)
        )
        peak = tuple(level(f) + 1.8 for f in freqs)
        return LivePage(
            "on",
            None,
            freqs,
            now,
            freqs,
            peak,
            (0, 46),
            ((113, "Tone at 113 Hz"), (226, "226 Hz")),
        )

    def start(self) -> None:
        self.calls.append(("start",))

    def pump(self) -> None: ...

    def show(self, page: Page) -> None:
        self.calls.append(("show", page))
        self.page = page

    def show_next(self) -> None:
        self.calls.append(("show_next",))
        order = [p for p, _ in _FLOW]
        self.page = order[order.index(self.page) + 1]

    def show_fan(self, index: int) -> None:
        self.calls.append(("show_fan", index))
        self.page = "fan"

    def back(self) -> None:
        self.calls.append(("back",))
        order = [p for p, _ in _FLOW]
        self.page = (
            order[max(0, order.index(self.page) - 1)]
            if self.page in order
            else "results"
        )

    def connect(self) -> None:
        self.calls.append(("connect",))

    def choose_device(self, index: int) -> None:
        self.calls.append(("choose_device", index))

    def choose_kind(self, kind: MicrophoneKind) -> None:
        self.calls.append(("choose_kind", kind))

    def refresh_microphones(self) -> None:
        self.calls.append(("refresh_microphones",))

    def start_microphone(self) -> None:
        self.calls.append(("start_microphone",))
        self.state = ""

    def stop_microphone(self) -> None:
        self.calls.append(("stop_microphone",))
        self.state = "off"

    def load_calibration(self, path: Path) -> None:
        self.calls.append(("load_calibration", path))

    def confirm_volume(self, confirmed: bool) -> None:
        self.calls.append(("confirm_volume", confirmed))

    def tick(self, identifier: str, ticked: bool) -> None:
        self.calls.append(("tick", identifier, ticked))

    def start_test(self) -> None:
        self.calls.append(("start_test",))
        self.testing, self.state = True, "running"

    def stop_test(self) -> None:
        self.calls.append(("stop_test",))
        self.testing, self.state = False, "stopped"

    def resume_test(self) -> None:
        self.calls.append(("resume_test",))
        self.testing, self.state, self.page = True, "running", "test"

    def save_result(self) -> None:
        self.calls.append(("save_result",))
        self.state = "saved"

    def reset_peaks(self) -> None:
        self.calls.append(("reset_peaks",))

    def choose_unit(self, unit: TemperatureUnit) -> None:
        self.calls.append(("choose_unit", unit))
        self.temperature_unit = unit

    def choose_colours(self, colours: Colours) -> None:
        self.calls.append(("choose_colours", colours))
        self.colours = colours

    def ask_to_close(self) -> None:
        self.calls.append(("ask_to_close",))
        self.closing = True
        self.can_close = not self.testing

    def close(self) -> None:
        self.calls.append(("close",))
