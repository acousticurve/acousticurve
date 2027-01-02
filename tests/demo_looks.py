"""What every state of the demo has to show, which is the approved design."""

from collections.abc import Callable

from acousticurve.ui.demo import DemoState
from acousticurve.ui.pages import PositionCheck
from acousticurve.ui.session import Session

type Look = Callable[[Session], object]


def position(session: Session) -> PositionCheck:
    check = session.microphone_page().check
    assert check is not None
    return check


def heard(session: Session, name: str) -> str:
    """A line of the check of the position."""
    check = session.check_now()
    assert check is not None
    return next(line.text for line in check.lines if line.name == name)


def positions(session: Session) -> str:
    """What to do while people position the microphone."""
    check = session.check_now()
    assert check is not None and check.position is not None
    return check.position.advice


def next_of(session: Session) -> str:
    following = session.results_page().next
    return "" if following is None else following.label


def shared(session: Session) -> tuple[str, list[str]]:
    """The title of the picture, and what the lines below it say."""
    panel = session.share_panel()
    assert panel.is_open
    return panel.cards[0].title, [line.verdict for line in panel.cards[0].lines]


LOOKS: dict[DemoState, tuple[Look, object]] = {
    "start": (lambda s: s.start_page().next.enabled, True),
    "no-fancontrol": (lambda s: s.start_page().needs[0].button, "try-again"),
    "old-fancontrol": (lambda s: s.start_page().needs[0].button, "get-fancontrol"),
    "too-warm": (lambda s: s.status().too_warm, "CPU too hot to test"),
    "no-cpu": (lambda s: s.start_page().needs[2].button, "try-again"),
    "microphone": (lambda s: s.microphone_page().message.mark, "good"),
    "same-place": (lambda s: s.test_page().same_place is not None, True),
    "same-place-running": (lambda s: heard(s, "Background"), "Being recorded."),
    "checked": (lambda s: heard(s, "Recording").split(",")[0], "Clean"),
    "position-first": (lambda s: positions(s).startswith("The fans are clearly"), True),
    "position-ready": (lambda s: positions(s).startswith("This is a good spot"), True),
    "position-air": (lambda s: positions(s).startswith("Air is blowing"), True),
    "position-moved": (
        lambda s: position(s).text.startswith("The sound changed"),
        True,
    ),
    "test-position": (
        lambda s: (s.page, positions(s).startswith("The fans are clearly")),
        ("test", True),
    ),
    "position-full-speed": (lambda s: "tone" in heard(s, "Fans"), True),
    "position-cooling": (
        lambda s: (position(s).title, "tone" in heard(s, "Fans")),
        ("Cooling your PC", True),
    ),
    "position-running": (
        lambda s: (s.page, position(s).title),
        ("microphone", "Selected fans stopped"),
    ),
    "position-place": (
        lambda s: getattr(position(s).place, "good", None),
        False,
    ),
    "position-good": (lambda s: position(s).messages[0].mark, "good"),
    "position-usable": (lambda s: position(s).messages[0].mark, "unknown"),
    "position-bad": (lambda s: position(s).messages[0].mark, "problem"),
    "microphone-off": (lambda s: s.microphone_page().next.enabled, False),
    "microphone-unsure": (lambda s: s.microphone_page().kind, None),
    "virtual": (lambda s: s.microphone_page().virtual[0].chosen, True),
    "only-virtual": (
        lambda s: s.microphone_page().message.fact,
        "No real microphone found.",
    ),
    "no-signal": (
        lambda s: s.microphone_page().message.text,
        "No signal. Is the microphone muted?",
    ),
    "filtered": (lambda s: "filtering" in s.microphone_page().message.text, True),
    "measurement": (lambda s: s.microphone_page().kind, "measurement"),
    "unplugged": (lambda s: s.microphone_page().can_retry, True),
    "fans": (
        lambda s: (s.fans_page().water, s.fans_page().next.note),
        ("ask", "Answer the question about water cooling first."),
    ),
    "fans-air": (
        lambda s: (s.fans_page().water, s.fans_page().next.note),
        ("no", "6 fans, about 40 to 85 minutes"),
    ),
    "fans-water": (
        lambda s: (s.fans_page().water, s.fans_page().next.note),
        ("yes", "Select at least one fan that is not the pump."),
    ),
    "fans-warm": (lambda s: s.fans_page().warning is not None, True),
    "fans-none": (lambda s: s.fans_page().next.enabled, False),
    "ordinary-fans": (
        lambda s: [(f.name, f.ticked, f.speed) for f in s.fans_page().fans],
        [
            ("Fan #1", False, "684 RPM"),
            ("Fan #2", False, "630 RPM"),
            ("Fan #3", False, "No RPM"),
        ],
    ),
    "laptop": (lambda s: s.start_page().needs[0].message.mark, "problem"),
    "before": (lambda s: s.test_page().next.enabled, True),
    "before-warm": (
        lambda s: s.test_page().next.note,
        "You can start once the CPU is below 75 °C.",
    ),
    "before-busy": (
        lambda s: getattr(s.test_page().warning, "fact", ""),
        "The PC is under load: CPU at 98%.",
    ),
    "room": (lambda s: s.test_page().title, "Selected fans stopped"),
    "place": (
        lambda s: (
            s.test_page().title,
            "closer" in getattr(s.test_page().place, "advice", ""),
            getattr(s.test_page().place, "can_go_on", None),
        ),
        ("The fans are too quiet at this position", True, True),
    ),
    "place-good": (lambda s: getattr(s.test_page().place, "good", None), True),
    "running": (
        lambda s: (
            s.test_page().fans[0].message.text,
            s.test_page().fans[1].message.text,
            s.testing,
        ),
        ("No hum at any speed", "Now at 50%, 750 RPM", True),
    ),
    "stopping": (lambda s: s.test_page().title, "Stopping"),
    "stopped": (
        lambda s: (
            [r.verdict for r in s.results_page().rows],
            next_of(s),
            s.results_page().sound is not None,
        ),
        (
            ["fine", "unfinished", "not-tested", "not-tested"],
            "Test the 3 remaining fans",
            True,
        ),
    ),
    "stopped-early": (
        lambda s: (s.results_page().title, s.results_page().text, next_of(s)),
        ("You stopped the test", "Nothing was measured.", "Start again"),
    ),
    "ended": (
        lambda s: (
            s.results_page().title,
            [r.verdict for r in s.results_page().rows],
            [(h.name, h.warm) for h in s.results_page().heat],
        ),
        (
            "The test stopped: the CPU got too hot",
            ["fine", "unfinished", "not-tested", "not-tested"],
            [("CPU", True), ("GPU", False), ("RAM", False)],
        ),
    ),
    "ended-microphone": (
        lambda s: (
            s.results_page().title,
            next_of(s),
            s.results_page().again,
            s.results_page().sound is not None,
        ),
        (
            "The test stopped: the microphone picked up almost no difference",
            "Go to the Microphone page",
            "Start again",
            True,
        ),
    ),
    "not-back": (lambda s: (s.closing, s.can_close), (True, False)),
    "results": (
        lambda s: [r.verdict for r in s.results_page().rows],
        ["hums", "hums", "pulses", "unknown", "fine"],
    ),
    "calibrated": (
        lambda s: s.results_page().rows[2].loudness,
        (
            "At full speed: 48 dB(A) (estimated), 26 dB above background noise. Up to "
            "30%, it is masked by background noise."
        ),
    ),
    "no-hum": (
        lambda s: s.results_page().loudest,
        (
            "At full speed, Front intake is the loudest fan at the microphone, 4 dB "
            "louder than CPU cooler."
        ),
    ),
    "unfinished": (lambda s: next_of(s), "Test the 2 remaining fans"),
    "fan-hums": (lambda s: s.fan_page().title, "Rear exhaust hums at 45 to 55%"),
    "fan-pulses": (
        lambda s: s.fan_page().title,
        "Front intake pulses at 40% and above",
    ),
    "fan-fine": (lambda s: s.fan_page().title, "CPU cooler does not hum"),
    "live": (lambda s: len(s.live_page().now.across) > 100, True),
    "live-off": (lambda s: s.live_page().state, "off"),
    "recording-off": (lambda s: s.recording_page().message, None),
    "recording": (
        lambda s: getattr(s.recording_page().message, "text", ""),
        "23 sensors, once a second.",
    ),
    "recording-stopped": (
        lambda s: getattr(s.recording_page().message, "text", ""),
        "The disk is nearly full. AcoustiCurve tries again every minute.",
    ),
    "recording-exported": (
        lambda s: getattr(s.recording_page().news, "fact", ""),
        "Exported.",
    ),
    "recording-delete": (lambda s: s.recording_page().asks_delete, True),
    "settings": (lambda s: s.page, "settings"),
    "start-update": (
        lambda s: (s.page, s.update_panel().found),
        ("start", "Version 9.9.9 is available"),
    ),
    "settings-update": (
        lambda s: (s.page, s.update_panel().allowed, s.update_panel().url != ""),
        ("settings", True, True),
    ),
    "share": (lambda s: shared(s)[1], ["pulses", "fine"]),
    "share-several": (lambda s: shared(s)[0], "2 of 5 fans hum"),
    "share-no-hum": (lambda s: shared(s)[0], "These 4 fans do not hum"),
    "share-not-clear": (lambda s: shared(s)[0], "Inconclusive for all 4 fans"),
    "share-unfinished": (lambda s: shared(s)[0], "Test not finished"),
    "share-ended": (lambda s: shared(s)[1], ["unknown"]),
    "report": (lambda s: len(s.report_panel().parts), 3),
    "report-logs": (lambda s: len(s.report_panel().parts), 2),
    "report-saved": (lambda s: s.report_panel().title, "Saved in Downloads"),
    "report-failed": (lambda s: s.report_panel().state, "failed"),
    "cooling-no-sound": (
        lambda s: (s.cooling_page().next.label, s.cooling_page().limits),
        ("Go to the sound test", ()),
    ),
    "cooling": (
        lambda s: (
            s.cooling_page().next.note,
            [o.chosen for o in s.cooling_page().tests],
        ),
        ("About 1.5 to 3 hours", [True, False]),
    ),
    "cooling-full": (lambda s: s.cooling_page().next.note, "About 6.5 to 10 hours"),
    "cooling-water": (lambda s: s.cooling_page().next.label, "Go to the Fans page"),
    "cooling-battery": (
        lambda s: s.cooling_page().next.note,
        "Connect the charger first.",
    ),
    "cooling-gpu-off": (
        lambda s: (
            s.cooling_page().title,
            s.cooling_page().next.label,
            [o.name for o in s.cooling_page().sensors],
        ),
        ("FanControl is not set to read your GPU", "Check again", ["Plugin sensor 1"]),
    ),
    "cooling-gpu-silent": (
        lambda s: (s.cooling_page().title, s.cooling_page().next.label),
        ("FanControl shows no GPU temperature", "Check again"),
    ),
    "cooling-gpu-load": (
        lambda s: (s.cooling_page().title, s.cooling_page().next.label),
        ("Your GPU cannot be put under load", "Check again"),
    ),
    "cooling-gpu-ask": (
        lambda s: (s.cooling_page().gpu, s.cooling_page().next.enabled),
        ("ask", False),
    ),
    "cooling-ram-off": (
        lambda s: (s.cooling_page().messages[0].fact, s.cooling_page().next.enabled),
        ("FanControl is not set to read your RAM.", True),
    ),
    "cooling-board": (
        lambda s: [(r.part, r.text) for r in s.cooling_page().limits if r.on_board],
        [
            ("VRM", "90 °C"),
            ("Chipset", "No limit"),
            ("System #1 (board sensor)", "No limit"),
            ("Temperature #6 (board sensor)", "No limit"),
        ],
    ),
    "cooling-board-results": (
        lambda s: [
            f.message.text
            for f in s.cooling_page().fans
            if f.message.text.startswith("Motherboard")
        ],
        ["Motherboard: System #1 3 °C and VRM 2 °C warmer at 40% than at 80%."],
    ),
    "cooling-high": (
        lambda s: [o.facts for o in s.cooling_page().levels if o.chosen],
        [("CPU 90 °C, GPU 85 °C", "Changed: CPU 88 °C")],
    ),
    "cooling-maximum": (
        lambda s: [(q.part, q.maker, q.entered_c) for q in s.cooling_page().maximums],
        [("GPU", "AMD", None)],
    ),
    "cooling-maximum-entered": (
        lambda s: [q.message.fact for q in s.cooling_page().maximums],
        ["You entered 90 °C as the maximum of your GPU."],
    ),
    "cooling-limits": (
        lambda s: (s.cooling_page().title, len(s.cooling_page().levels)),
        ("Change your temperature limits", 3),
    ),
    "cooling-warm": (
        lambda s: s.cooling_page().next.note,
        "You can start once the CPU is below 75 °C.",
    ),
    "cooling-everyday": (
        lambda s: (s.cooling_page().title, s.cooling_page().can_skip),
        ("Use your PC as usual", True),
    ),
    "cooling-soon": (lambda s: s.cooling_page().starts_soon, True),
    "cooling-down": (lambda s: s.cooling_page().title, "Letting the PC cool down"),
    "cooling-running": (
        lambda s: (s.cooling_page().title, s.cooling_page().fans[0].message.text),
        ("Measuring Rear exhaust at 40%", "CPU 7 °C warmer at 40% than at 80%."),
    ),
    "cooling-check": (
        lambda s: (s.cooling_page().title, s.cooling_page().time_left != ""),
        ("Checking the new speeds together (round 2)", True),
    ),
    "cooling-stopping": (lambda s: s.cooling_page().stopping, True),
    "cooling-lost": (
        lambda s: (s.status().lamp, s.cooling_page().title),
        ("lost", "Your fans may still run at the speeds of the test"),
    ),
    "cooling-stopped": (
        lambda s: (s.cooling_page().title, s.cooling_page().next.label),
        ("You stopped the test", "Continue the test"),
    ),
    "cooling-hot": (
        lambda s: (
            "above its limit" in s.cooling_page().messages[0].fact,
            s.cooling_page().next.label,
        ),
        (True, "Change the limits"),
    ),
    "cooling-nothing": (lambda s: s.cooling_page().text, "Nothing was measured."),
    "cooling-not-back": (lambda s: s.fans_left is not None, True),
    "cooling-unchecked": (
        lambda s: s.cooling_page().next.label,
        "Check the new speeds",
    ),
    "cooling-check-failed": (
        lambda s: s.cooling_page().next.label,
        "Change the limits",
    ),
    "cooling-results": (lambda s: s.cooling_page().next.label, "Create curves"),
    "curves-none": (lambda s: s.curves_page().state, "none"),
    "curves-unchecked": (
        lambda s: getattr(s.curves_page().next, "label", ""),
        "Check them now",
    ),
    "curves": (
        lambda s: (s.curves_page().state, s.curves_page().heat[-1].reading),
        ("ready", "Not known"),
    ),
    "curves-saving": (lambda s: s.curves_page().state, "saving"),
    "curves-saved": (lambda s: s.curves_page().state, "saved"),
    "curves-in-use": (lambda s: s.curves_page().next, None),
    "curves-again": (
        lambda s: s.curves_page().messages[-1].fact,
        'FanControl is using "AcoustiCurve quiet (28 December)" from AcoustiCurve.',
    ),
    "curves-gpu-unseen": (
        lambda s: s.curves_page().title,
        "No curves from this test",
    ),
    "curves-other-fans": (
        lambda s: s.curves_page().title,
        "The curves of this test",
    ),
    "curves-same-fans": (
        lambda s: s.curves_page().same_fans is not None,
        True,
    ),
    "curves-said-same": (
        lambda s: s.curves_page().said_same,
        "You said today that Rear exhaust is still the same fan.",
    ),
    "cooling-same-fans": (
        lambda s: s.cooling_page().same_fans is not None,
        True,
    ),
    "saved-same-fans": (
        lambda s: (choice := s.saved_page().choice) and choice.use.enabled,
        False,
    ),
    "cooling-other-fan": (
        lambda s: s.cooling_page().next.label,
        "Check the new speeds",
    ),
    "cooling-earlier": (
        lambda s: (line := s.opened_line()) and "Window open, summer" in line.text,
        True,
    ),
    "saved": (
        lambda s: [row.marks for row in s.saved_page().rows],
        [
            ("Open now", "Matches your fans"),
            ("Open now",),
            ("Matches your fans",),
            ("Matches your fans",),
            (),
            ("Other fans",),
            ("Other fans",),
            ("Other fans",),
        ],
    ),
    "saved-none": (lambda s: s.saved_page().rows, ()),
    "saved-other-fans": (
        lambda s: (choice := s.saved_page().choice) and choice.use.enabled,
        False,
    ),
    "saved-use": (
        lambda s: (choice := s.saved_page().choice) and choice.asks,
        True,
    ),
    "saved-in-use": (lambda s: s.saved_page().go_back.enabled, True),
    "curves-impossible": (
        lambda s: s.curves_page().title,
        "The curves could not be created",
    ),
    "assistants": (
        lambda s: (s.page, s.desk.shown().connected),
        ("settings", 'the assistant "Claude Code"'),
    ),
    "request": (
        lambda s: (s.desk.shown().line, s.desk.shown().is_open),
        ('The assistant "Claude Code" asks to start a sound test.', False),
    ),
    "request-sound": (
        lambda s: getattr(s.desk.shown().request, "title", ""),
        "Start a sound test of Rear exhaust and Front intake",
    ),
    "request-cooling": (
        lambda s: getattr(s.desk.shown().request, "title", ""),
        "Start a cooling test of CPU cooler, Rear exhaust and Front intake",
    ),
    "request-save": (
        lambda s: getattr(s.desk.shown().request, "title", ""),
        "Save the new curves as a new config",
    ),
}
