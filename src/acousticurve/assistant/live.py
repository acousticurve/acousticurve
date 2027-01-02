"""What the window knows now, as short facts for an assistant. It changes nothing.

Every number says in its key what it is and in which unit. Temperatures are in Celsius,
whatever the window shows.
"""

from collections.abc import Mapping, Sequence
from importlib.metadata import version
from typing import TYPE_CHECKING

from ..fancontrol.warmth import part_of
from ..ui.cooling_results import is_whole
from ..ui.pages import FanRow, Message, PartOfTest
from ..ui.services import ProposedCurves

if TYPE_CHECKING:
    from ..ui.session import Session

type Facts = dict[str, object]

_POSITION = "position check"
_PERSON = "Only the person at this PC can answer, in the window of AcoustiCurve."
_PREDICTED = (
    "Calculated from the tests, not measured. A heavier load or a warmer room gives "
    "other temperatures."
)
_LIMITS = (
    "Under full load, parts can get as warm as their limits. Above a limit, the fans "
    "that cool this part speed up to 100%. If that is not enough, all fans do. For "
    "cooler parts, only the person can set lower limits."
)


def status(session: Session) -> Facts:
    session.calculate_curves()  # nobody may have opened their page yet
    shown = session.status()
    left = session.fans_left
    following = _button(session)
    return {
        "version": version("acousticurve"),
        "window_open": True,
        "fancontrol": {
            "state": {"own": "connected", "looking": "connecting"}.get(
                shown.lamp, "under test" if shown.lamp == "test" else "not connected"
            ),
            "text": shown.text,
            "waits_for": session.fancontrol_waits_for(),
        },
        "urgent": "" if left is None else said(left),
        "test_running": _running(session),
        "page_in_window": session.page,
        "main_button_in_window": following,
        "sound_test": _sound(session),
        "cooling_test": _cooling(session),
        "curves": _curves(session),
        "sensor_recording": _recording(session),
        "open_questions": open_questions(session),
    }


def _recording(session: Session) -> Facts:
    """Only whether it works. Nothing that was recorded."""
    page = session.recording_page()
    return {
        "on": page.on,
        "text": "" if page.message is None else said(page.message),
    }


def open_questions(session: Session) -> list[Facts]:
    """An assistant sees them and has no way to answer."""
    questions: list[tuple[str, str]] = []
    fans, microphone = session.fans_page(), session.microphone_page()
    if fans.water == "ask":
        questions.append(("Does the PC have water cooling?", "Fans"))
    cooling = session.cooling_page()
    if cooling.gpu == "ask":
        questions.append(("Does the PC have a separate GPU?", "Cooling test"))
    if cooling.sensors and not any(option.chosen for option in cooling.sensors):
        questions.append(("Which sensor shows the GPU temperature?", "Cooling test"))
    if microphone.calibration is not None and not microphone.volume_confirmed:
        questions.append(
            ("Is the input volume in Windows set to 100%?", "Microphone or Settings")
        )
    if session.test_page().place is not None:
        questions.append(
            (
                "The microphone barely picks up the fans. Move it?",
                "Sound test",
            )
        )
    if (same_place := session.test_page().same_place) is not None:
        questions.append((same_place.fact, "Sound test"))
    if microphone.check is not None and microphone.check.place is not None:
        questions.append(("Is there a better microphone position?", "Microphone"))
    return [
        {"question": question, "page": page, "who_answers": _PERSON}
        for question, page in questions
    ]


def fans(session: Session) -> Facts:
    found, now = session.found, session.readings
    if found is None:
        return {"fans": [], "why_none": session.fancontrol_waits_for()}
    chosen = {row.identifier for row in _rows(session) if row.ticked}
    pumps = {row.identifier for row in session.fans_page().maybe_pumps}
    listed: list[Facts] = []
    for fan in found.fans:
        listed.append(
            {
                "id": fan.identifier,
                "name": fan.name,
                "speed_percent": None
                if now is None
                else now.percent.get(fan.identifier),
                "speed_rpm": None if now is None else now.rpm.get(fan.identifier),
                "selected_in_window": fan.identifier in chosen,
                "may_be_a_pump": fan.identifier in pumps,
                "can_be_requested": session.may_be_tested(fan.identifier),
                "in_cooling_test": fan.identifier in session.cooling_fans(),
            }
        )
    return {
        "fans": listed,
        "note": session.fans_page().unused,
        "question": session.why_not_select()
        if session.fans_page().water == "ask"
        else "",
    }


def temperatures(session: Session) -> Facts:
    found, now = session.found, session.readings
    if found is None:
        return {"temperatures": [], "why_none": session.fancontrol_waits_for()}
    listed: list[Facts] = [
        {
            "id": one.identifier,
            "name": one.name,
            "part": part_of(one).name,
            "now_c": None if now is None else now.temperatures.get(one.identifier),
            "overheat_protection_limit_in_sound_test_c": one.limit_c,
        }
        for one in found.with_board
    ]
    return {"temperatures": listed, "cooling_test_limits": limits(session)}


def limits(session: Session) -> list[Facts]:
    return [
        {
            "part": row.part,
            "limit_c": row.degrees or None,
            "lowest_c": row.lowest,
            "highest_you_can_request_c": row.degrees or row.highest,
            "maximum_c": row.maximum_c,
        }
        for row in session.limits
    ]


def curves(session: Session, *, points: bool) -> Facts:
    """points: with every curve, for a chart."""
    session.calculate_curves()
    proposed = session.proposed_curves()
    page = session.curves_page()
    plan: Facts | None = None
    if isinstance(proposed, str):
        plan = {"possible": False, "why_not": proposed}
    elif proposed is not None:
        plan = _plan(proposed, points=points)
    saved = session.saved_curves()
    return {
        "state": page.state,
        "text": f"{page.title}. {page.text}".strip(),
        "messages": [said(m) for m in page.messages],
        "new_curves": plan,
        "about_limits": _LIMITS,
        "saved_as": None if saved is None else saved.name,
        "own_config_to_go_back_to": session.own_config or None,
        "notes": list(page.notes),
    }


def _plan(one: ProposedCurves, *, points: bool) -> Facts:
    expected: list[Facts] = [
        {
            "part": heat.name,
            "limit_c": heat.limit_c,
            "predicted_c_under_load": heat.celsius if heat.heated else None,
            "why_not_known": ""
            if heat.heated and heat.celsius is not None
            else "The test did not measure it."
            if heat.celsius is None
            else "The test did not heat it.",
        }
        for heat in one.expected
    ]
    fans: list[Facts] = []
    for fan in one.fans:
        about: Facts = {
            "name": fan.name,
            "why": fan.text,
            "skips_percent": [list(gap) for gap in fan.skips],
        }
        if points:
            about["over_temperature_of"] = fan.part
            about["new_curve_c_percent"] = [list(p) for p in fan.new]
            about["current_curve_c_percent"] = [list(p) for p in fan.now]
        fans.append(about)
    return {
        "possible": True,
        "tried_together_under_load": one.checked,
        "calculated_change_db_against_full_speed": round(one.change_db, 1),
        "expected": expected,
        "about_expected": _PREDICTED,
        "fans": fans,
        "notes": list(one.notes),
    }


def progress(session: Session) -> Facts:
    """Of the test that runs, or how the last one ended."""
    kind = _running(session)
    left = session.fans_left
    urgent = "" if left is None else said(left)
    if kind == "none":
        page = session.results_page()
        cooling = session.cooling_page()
        return {
            "test_running": kind,
            "urgent": urgent,
            "sound_test": f"{page.title}. {page.text}".strip(),
            "cooling_test": f"{cooling.title}. {cooling.text}".strip()
            if cooling.state == "after"
            else "",
            # Such as why a test has ended by itself.
            "sound_test_messages": [said(m) for m in page.messages],
            "cooling_test_messages": [said(m) for m in cooling.messages]
            if cooling.state == "after"
            else [],
        }
    heat = _temperatures_now(session)
    if kind == "cooling test":
        page = session.cooling_page()
        return {
            "test_running": kind,
            "urgent": urgent,
            "now": page.title,
            "text": page.text,
            "messages": [said(m) for m in page.messages],
            "time_left": f"{page.time_left} {page.time_unit}".strip(),
            "done_percent": _done(page.parts),
            "stopping": page.stopping,
            "fans": [
                {"name": fan.name, "found": said(fan.message)} for fan in page.fans
            ],
            "temperatures": heat,
            "open_questions": open_questions(session),
        }
    if kind == _POSITION:
        return {
            "test_running": kind,
            "urgent": urgent,
            **_position(session),
            "temperatures": heat,
            "open_questions": open_questions(session),
        }
    page = session.test_page()
    place = page.place
    return {
        "test_running": kind,
        "urgent": urgent,
        "now": page.title,
        "text": page.text,
        "messages": [] if place is None else [place.advice, place.waits],
        "time_left": ""
        if page.minutes_left is None
        else f"about {page.minutes_left} minutes",
        "done_percent": _done(page.parts),
        "stopping": page.stopping,
        "fans": [{"name": fan.name, "found": said(fan.message)} for fan in page.fans],
        "temperatures": heat,
        "open_questions": open_questions(session),
    }


def said(message: Message) -> str:
    return f"{message.fact} {message.text}".strip()


def _temperatures_now(session: Session) -> list[Facts]:
    found, now = session.found, session.readings
    if found is None or now is None:
        return []
    return [
        {"name": one.name, "now_c": now.temperatures.get(one.identifier)}
        for one in found.with_board
    ]


def _done(parts: Sequence[PartOfTest]) -> int:
    return round(100 * sum(part.share * part.done for part in parts))


def _position(session: Session) -> Facts:
    check = session.microphone_page().check
    if check is None:
        return {}
    place = check.place
    return {
        "now": check.title,
        "text": check.text,
        "messages": [] if place is None else [place.advice, place.waits],
        "stopping": check.stopping,
        "about": "Only the first part of a sound test. It tells how good the "
        "microphone's position is, and there is no result of it.",
    }


def _running(session: Session) -> str:
    if not session.testing:
        return "none"
    check = session.microphone_page().check
    if check is not None and check.running:
        return _POSITION
    return "cooling test" if session.cooling_page().state == "running" else "sound test"


def _rows(session: Session) -> Sequence[FanRow]:
    page = session.fans_page()
    return (*page.fans, *page.maybe_pumps)


def _button(session: Session) -> Mapping[str, object] | None:
    """Of the open page: what a person would press next."""
    match session.page:
        case "start":
            following = session.start_page().next
        case "microphone":
            following = session.microphone_page().next
        case "fans":
            following = session.fans_page().next
        case "test":
            following = session.test_page().next
        case "results":
            page = session.results_page()
            following = page.next
            if following is None and page.onward:
                return {"label": page.onward, "note": "", "can_be_pressed": True}
        case "cooling":
            following = session.cooling_page().next
        case "curves":
            following = session.curves_page().next
        case _:
            following = None
    if following is None or not following.label:
        return None
    return {
        "label": following.label,
        "note": following.note,
        "can_be_pressed": following.enabled,
    }


def _sound(session: Session) -> Facts:
    sound = session.sound
    following = session.test_page().next
    complete = sound is not None and bool(sound.fans) and not sound.remaining
    return {
        "has_result": sound is not None and bool(sound.fans),
        # People can open an earlier one than the newest.
        "name_of_result_in_window": session.open_results()[0],
        "result_is_complete": complete,
        "fans_left_to_test": list(session.left_to_test()),
        # Only another test would need the microphone again.
        "waits_for": "" if complete or following.enabled else following.note,
    }


def _cooling(session: Session) -> Facts:
    result = session.cooling_result
    fans = session.cooling_fans()
    setup = session.cooling_test_of(fans, {}, full=False)
    about_fans = session.about_other_fans()
    return {
        "has_result": result is not None,
        "name_of_result_in_window": session.open_results()[1],
        "result_is_complete": result is not None and is_whole(result),
        "new_speeds_tried_together": result is not None and bool(result.checked),
        "fans_since_this_test": "" if about_fans is None else said(about_fans),
        "waits_for": session.why_not_cool(setup) if not session.testing else "",
    }


def _curves(session: Session) -> Facts:
    saved = session.saved_curves()
    return {
        "saved_as": None if saved is None else saved.name,
        "waits_for_before_saving": session.why_not_save(),
        "own_config_to_go_back_to": session.own_config or None,
    }
