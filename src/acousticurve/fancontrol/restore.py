"""Give the fans back to the user's own config, also after a crash.

While a test runs, a small file says which config to go back to. Whoever comes first
uses it: the app itself, the watchdog, the next sign-in, or the app's next start.
"""

import json
import logging
import math
import os
import re
import secrets
import shutil
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from pathlib import Path
from time import monotonic, sleep, time_ns

from .config import as_object, objects, text
from .model import FanControlError, FansStandStillError, OwnConfigError, StoppedFan
from .options import is_graphics
from .rpc import Rpc
from .startup import Startup
from .turn import lock_path, our_turn

_KEEP_TRYING_S = 120.0
"""Longer than FanControl is known to stand still when a graphics driver hangs."""
_MAKE_SURE_S = 20.0
"""The same once the user's config was loaded: FanControl starts with that one again."""
_START_S = 3.0
"""At full speed, for fans that stood still. Many turn at speeds at which they do not
start, and the user's config may ask for one of those."""
_SECOND_START_S = 6.0
_STANDS_S = 10.0
"""A fan at 0 rpm for this long does not turn. It is also how long FanControl may show
the same values before they count as old."""
_NOTE_AGAIN_AFTER_S = (0.0, 2.0, 5.0)
"""Another program has FanControl's file open only for a moment."""
_TEST_NAME = "acousticurve-test-"
_TEST_FOLDER = re.compile(r"test-([0-9A-Za-z]+)")
_SWITCH_CHECKS = 20
_SWITCH_CHECK_S = 0.25

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TestedFan:
    """As it was before the test."""

    name: str
    control: str
    speed_sensor: str | None
    turned: bool
    stands_still_below: float = 0.0
    """Percent, from FanControl's calibration."""
    turns_from: float | None = None
    """The percent from which it has to turn. None where nothing tells."""


@dataclass(frozen=True)
class _Still:
    """The fans that stand still, by name."""

    faulty: tuple[str, ...] = ()
    """FanControl asks them to turn."""
    unsure: tuple[StoppedFan, ...] = ()

    @property
    def any(self) -> bool:
        return bool(self.faulty or self.unsure)


@dataclass(frozen=True)
class Session:
    user_config: Path
    test_config: Path
    """Its name is unique, so it cannot be mistaken for another config."""
    fans: tuple[TestedFan, ...] = ()
    is_known: bool = field(default=True, compare=False)
    """Whether user_config is the user's for sure. The file alone is no proof."""


def test_config(work_folder: Path) -> Path:
    """Of a new test, which does not exist yet."""
    token = secrets.token_hex(4)
    return work_folder / f"test-{token}" / f"{_TEST_NAME}{token}.json"


def is_test_config(path: Path) -> bool:
    return path.name.startswith(_TEST_NAME)


def state_path(work_folder: Path) -> Path:
    return work_folder / "restore.json"


def _is_ours(state_file: Path, test_config: Path) -> bool:
    """Whether it is in the folder of a test, in our own folder.

    Only there may anything be written. The note of a test is a plain file: it can be
    damaged, from a folder that was moved, or written by somebody else, and then its
    paths can lead to any file of the user's.
    """
    folder = test_config.parent
    return (
        _TEST_FOLDER.fullmatch(folder.name) is not None  # so it is not ".." either
        and _same(folder.parent, state_file.parent)
        and not (folder.is_junction() or folder.is_symlink())
        and not _leads_elsewhere(test_config)
    )


def _leads_elsewhere(path: Path) -> bool:
    """Whether writing to this file could change one in another folder. The app itself
    makes neither links nor second names."""
    try:
        return path.is_symlink() or path.stat().st_nlink > 1
    except OSError:  # there is none, or the writing will say so
        return False


def _is_left_over(rpc: Rpc, test_config: Path) -> bool:
    """Whether it is the config of a test in another folder, such as the one that ours
    was copied from. It may be deleted: no file of the user's has such a name in such a
    folder. Every version has made them in the same way."""
    number = _TEST_FOLDER.fullmatch(test_config.parent.name)
    if (
        number is None
        or re.fullmatch(r"[0-9a-f]{8}", number[1]) is None
        or test_config.name != f"{_TEST_NAME}{number[1]}.json"
    ):
        return False
    if not os.fspath(test_config).startswith(("\\\\", "//", "\\??\\")):
        return True
    # Windows would sign in to that server, which somebody else may have chosen. But if
    # FanControl starts with this file, it does so too.
    with suppress(FanControlError):
        noted = rpc.remembered_config()
        return noted is not None and _same(noted, test_config)
    return False


def keep_own_config(session: Session, startup: Startup) -> None:
    """Outside of our folder, which may be a copy or come from somebody else. Before the
    test's config is loaded."""
    try:
        startup.keep_config(session.test_config.parent.name, str(session.user_config))
    except OSError:
        _logger.warning("The user's config is only in our own note", exc_info=True)


def _drop_own_config(session: Session, startup: Startup) -> None:
    try:
        startup.drop_config(session.test_config.parent.name)
    except OSError:
        _logger.warning("The user's config stays in the registry", exc_info=True)


def kept_own_config(session: Session, startup: Startup) -> Path | None:
    with suppress(OSError):
        kept = startup.kept_config(session.test_config.parent.name)
        return None if kept is None else Path(kept)
    return None


def _with_own_config(rpc: Rpc, session: Session, startup: Startup) -> Session:
    """With the user's config, if that is known and there."""
    if session.is_known:
        return session
    kept = kept_own_config(session, startup)
    if kept is not None:
        session = replace(session, user_config=kept)
    elif not _same(session.user_config.parent, rpc.config_folder()):
        # A test of version 0.1.4 or older. The folder that people can choose instead is
        # no proof: FanControl's file names it, and while a config of ours is in use,
        # that is the folder of the test, an old one, or one just being switched to.
        # Compared as text: a look could make Windows sign in to a server.
        return session
    if not session.user_config.is_file():
        return session
    session = replace(session, is_known=True)
    if kept is None:
        keep_own_config(session, startup)
    return session


def save_session(state_file: Path, session: Session) -> None:
    partial = state_file.with_suffix(".tmp")
    fields = {
        "user_config": str(session.user_config),
        "test_config": str(session.test_config),
        "fans": [asdict(fan) for fan in session.fans],
    }
    with partial.open("w", encoding="utf-8") as file:
        json.dump(fields, file, ensure_ascii=False)
        file.flush()
        os.fsync(file.fileno())
    os.replace(partial, state_file)


def load_session(state_file: Path) -> Session | None:
    """None when no test is running, or its fans have been given back."""
    fields: dict[str, object] = {}
    try:
        fields = as_object(json.loads(state_file.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except OSError, ValueError:
        pass  # reported below
    user, test = text(fields, "user_config"), text(fields, "test_config")
    if user is None or test is None:
        raise FanControlError(
            "The last test did not end properly. Load your own config in "
            f"FanControl, then delete {state_file}."
        )
    fans = [_tested_fan(entry) for entry in objects(fields.get("fans"))]
    return Session(Path(user), Path(test), tuple(fans), is_known=False)


def _tested_fan(entry: Mapping[str, object]) -> TestedFan:
    below, turns_from = entry.get("stands_still_below"), entry.get("turns_from")
    return TestedFan(
        text(entry, "name") or "A fan",
        text(entry, "control") or "",
        text(entry, "speed_sensor"),
        turned=entry.get("turned") is True,
        stands_still_below=float(below) if isinstance(below, int | float) else 0.0,
        turns_from=float(turns_from) if isinstance(turns_from, int | float) else None,
    )


def beat(state_file: Path) -> None:
    """Tell the watchdog that the test is going on."""
    now = time_ns()
    try:
        when_free(lambda: os.utime(state_file, ns=(now, now)))
    except FileNotFoundError:
        raise FanControlError(
            "The test stopped and your fan settings were restored."
        ) from None


def last_beat(state_file: Path) -> int | None:
    """Changes with every beat; None once the fans have been given back."""
    try:
        return state_file.stat().st_mtime_ns
    except FileNotFoundError:
        return None
    except OSError:
        return 0


def when_free(action: Callable[[], None]) -> None:
    """Windows refuses while another program has the file open for a moment."""
    for _ in range(20):
        try:
            return action()
        except PermissionError:
            sleep(0.05)
    return action()


def switched_to(rpc: Rpc, path: Path) -> bool:
    """Wait for FanControl to use this config."""
    for _ in range(_SWITCH_CHECKS):
        if _same(rpc.current_config(), path):
            return True
        sleep(_SWITCH_CHECK_S)
    return False


def speed(percent: float) -> bytes:
    """Whole percent, as FanControl reads the file in its own language: a point means
    thousands in German, and in French it is no number. Always three characters, so that
    it never reads a half-written one. Rounded up from a tenth of a percent, so that no
    fan is noticeably slower than asked.
    """
    if not 0 <= percent <= 100:
        raise ValueError(f"{percent} is not a percent")
    return f"{max(math.ceil(round(percent - 0.1, 6)), 0):03d}".encode("ascii")


def overwrite(path: Path, content: bytes) -> None:
    with path.open("r+b", buffering=0) as file:
        file.write(content)


def run_at_full_speed(state_file: Path, session: Session) -> None:
    """Tell FanControl so through the files that set the speed of the tested fans.

    It reads them whenever it runs with the test's config, so this helps also when it
    does not answer now and is started later.
    """
    if not _is_ours(state_file, session.test_config):
        return
    for path in session.test_config.parent.glob("fan-*.sensor"):
        if _leads_elsewhere(path):
            continue
        try:
            when_free(partial(overwrite, path, speed(100)))
        except OSError:  # give_back tries again
            _logger.warning("%s could not be written", path, exc_info=True)


def give_back(
    rpc: Rpc,
    state_file: Path,
    session: Session,
    startup: Startup,
    *,
    reload: bool = False,
    slowed: bool = True,
    nobody_looks: bool = False,
    on_trouble: Callable[[], None] | None = None,
) -> None:
    """Load the user's config, unless FanControl has left the test config already. The
    tested fans get full speed first, so that they start, and are looked at afterwards.

    Raises FansStandStillError if one that turned before the test does not turn.
    reload: for a load that failed and may yet take effect.
    slowed: False if the test's config was never loaded, so there is nothing to look at.
    nobody_looks: nobody sees what this raises. What a further try needs then stays for
    the app's next start.
    This may take two minutes before it raises, so on_trouble is called once, when the
    first attempt fails.
    """
    trouble = _Once(on_trouble)
    run_at_full_speed(state_file, session)
    with our_turn(
        lock_path(state_file),
        lambda: last_beat(state_file),
        lambda: trouble.tell("another process restores them"),
    ):
        if _is_over(state_file, session, nobody_looks=nobody_looks):
            return
        _give_back(
            rpc,
            state_file,
            _with_own_config(rpc, session, startup),
            startup,
            trouble,
            reload=reload,
            slowed=slowed,
            nobody_looks=nobody_looks,
        )


def _is_over(state_file: Path, session: Session, *, nobody_looks: bool) -> bool:
    """While this one waited for its turn. The app looks again all the same: its user
    has to hear if a fan does not turn."""
    try:
        latest = load_session(state_file)
    except FanControlError:
        return False
    if latest is None:
        return nobody_looks
    return latest.test_config != session.test_config


def _give_back(
    rpc: Rpc,
    state_file: Path,
    session: Session,
    startup: Startup,
    trouble: _Once,
    *,
    reload: bool,
    slowed: bool,
    nobody_looks: bool,
) -> None:
    _load_own(rpc, state_file, session, _START_S, trouble, reload=reload)
    still = _standing(rpc, state_file, session, trouble) if slowed else _Still()
    if still.faulty and _can_start_again(rpc, state_file, session):
        _logger.warning("%s: full speed again", ", ".join(still.faulty))
        with suppress(FanControlError):
            rpc.load_config(session.test_config)
            switched_to(rpc, session.test_config)
        _load_own(rpc, state_file, session, _SECOND_START_S, trouble, reload=True)
        still = _standing(rpc, state_file, session, trouble)
    if still.faulty:
        names = ", ".join(still.faulty)
        _logger.warning("%s: 0 RPM, although it should be spinning", names)
    for fan in still.unsure:
        asked = "not controlled" if fan.percent is None else f"set to {fan.percent:g}%"
        _logger.info("%s: 0 RPM, %s", fan.name, asked)
    if not (still.any and nobody_looks):
        _make_sure(rpc, state_file, session, startup, trouble)
        forget(state_file, session, startup)
    if still.any:
        raise FansStandStillError(still.faulty, still.unsure)


def _make_sure(
    rpc: Rpc, state_file: Path, session: Session, startup: Startup, trouble: _Once
) -> None:
    """That no fan depends on the test's files any more. One that is on a config whose
    files are gone has no speed, and nobody would know which config to go back to."""

    def load_own() -> None:
        _load_own(
            rpc,
            state_file,
            session,
            _START_S,
            trouble,
            reload=False,
            most_s=_MAKE_SURE_S,
        )

    load_own()
    old, copy = session.test_config, session.test_config
    if not _is_ours(state_file, old):
        _logger.warning("The note of the last test names a config outside our folder")
        copy = test_config(state_file.parent)
    _make_it_note(rpc, state_file, session, startup, trouble, copy)
    with suppress(OSError):
        copy.unlink(missing_ok=True)
        if copy != old:
            copy.parent.rmdir()
    with suppress(OSError):
        if copy != old and _is_left_over(rpc, old):
            old.unlink(missing_ok=True)
    # Now nobody can load it any more, and this finds out if somebody just has.
    load_own()


def _make_it_note(
    rpc: Rpc,
    state_file: Path,
    session: Session,
    startup: Startup,
    trouble: _Once,
    copy: Path,
) -> None:
    """That FanControl starts with the config that it uses now.

    It notes that in a file whenever it loads another one. But while some program has
    this file open, such as a virus scanner, it goes without, says nothing, and does not
    try again. After a restart it would look for the test's config, which is gone, and
    control no fan. So it loads the same config under the name of copy, and then again
    under its own."""
    for wait_s in _NOTE_AGAIN_AFTER_S:
        sleep(wait_s)
        try:
            current = _current(rpc)
            if _notes(rpc, current):
                return
            _logger.warning("FanControl would start with another config: once more")
            if current != session.user_config or not session.is_known:
                # People chose it during the test. Whoever goes on has to know.
                session = replace(session, user_config=current, is_known=True)
                keep_own_config(session, startup)
                save_session(state_file, session)
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(current, copy)
        except (FanControlError, OSError) as error:
            _logger.warning("FanControl's note could not be renewed: %s", error)
            continue
        with suppress(FanControlError):
            rpc.load_config(copy)
            switched_to(rpc, copy)
        _load_own(
            rpc,
            state_file,
            session,
            0.0,  # no fan has to start: the curves are the same
            trouble,
            reload=False,
            most_s=_MAKE_SURE_S,
        )
    with suppress(FanControlError):
        if not _notes(rpc, _current(rpc)):
            _logger.warning("FanControl would still start with another config")


def _notes(rpc: Rpc, current: Path) -> bool:
    """It notes the name and the folder apart, so one of them can be old. Two ways to
    write the same folder are no difference."""
    noted = rpc.remembered_config()
    if noted is None:
        return True
    return _same(Path(noted.name), Path(current.name)) and noted.is_file()


class _Once:
    def __init__(self, on_trouble: Callable[[], None] | None) -> None:
        self._on_trouble = on_trouble

    def tell(self, what: object) -> None:
        if self._on_trouble is not None:
            _logger.warning("The fan settings are not restored yet: %s", what)
            tell, self._on_trouble = self._on_trouble, None
            try:
                tell()
            except Exception:  # only the window's, and the fans cannot wait for it
                _logger.exception("the trouble could not be told")


def _load_own(
    rpc: Rpc,
    state_file: Path,
    session: Session,
    start_s: float,
    trouble: _Once,
    *,
    reload: bool,
    most_s: float = _KEEP_TRYING_S,
) -> None:
    failure: FanControlError | None = None
    now = ""
    until = monotonic() + most_s
    while monotonic() < until:
        _show_life(state_file)
        try:
            current = _current(rpc)
            testing = _is_testing(current, state_file, session)
            # Started without the test's, it goes on with one that does not exist.
            needs_own = testing or reload or not current.is_file()
            if needs_own and not session.is_known:
                raise OwnConfigError(
                    [fan.name for fan in session.fans], session.user_config
                )
            if testing:
                _let_them_start(rpc, session, start_s)
                _show_life(state_file)
                if not reload and not _is_testing(_current(rpc), state_file, session):
                    continue  # people have loaded one meanwhile
            if needs_own:
                rpc.load_config(session.user_config)
                done = switched_to(rpc, session.user_config)
                now = f"The user's config {session.user_config.name} is loaded again"
            else:
                done = True
                now = "FanControl no longer uses the test config"
        except OwnConfigError:
            raise  # only people can help, and whoever called this tries again
        except FanControlError as error:
            failure, done = error, False
        if done:
            _logger.info(now)
            return
        trouble.tell(failure or "no switch")
        sleep(1)
        run_at_full_speed(state_file, session)
    _logger.warning("The user's config could not be loaded: %s", failure or "no switch")
    raise FanControlError(
        "Your fans are still using the test config and may be "
        "stopped. Start FanControl now, or load your config "
        f"{session.user_config.name} in FanControl."
    ) from failure


def _is_testing(current: Path, state_file: Path, session: Session) -> bool:
    """Whether FanControl uses the config of a test, this one or an earlier one. Any
    other name has to be that of a file of ours: a note that somebody else wrote could
    name the user's own config, to have it replaced."""
    test = session.test_config
    return is_test_config(current) or (
        _is_ours(state_file, test) and _same(current, test)
    )


def _show_life(state_file: Path) -> None:
    """To whoever waits for the turn."""
    with suppress(FanControlError, OSError):
        beat(state_file)


def _let_them_start(rpc: Rpc, session: Session, most_s: float) -> None:
    """Less than that if FanControl shows that all turn, and none slows down."""
    sensors = [fan.speed_sensor for fan in session.fans if fan.speed_sensor is not None]
    all_send = len(sensors) == len(session.fans) > 0
    before: list[float] = []
    until = monotonic() + most_s
    while monotonic() < until:
        sleep(1)
        values = rpc.values(sensors)  # raises if FanControl is gone again
        now = [values.get(sensor) or 0.0 for sensor in sensors]
        if (
            all_send
            and before
            and all(
                last > 0 and rpm >= 0.95 * last
                for rpm, last in zip(now, before, strict=True)
            )
        ):
            return
        before = now


def _standing(rpc: Rpc, state_file: Path, session: Session, trouble: _Once) -> _Still:
    """Those that turned before the test and could turn now, but have stood still for
    10 s. When FanControl shows only old values, this waits for new ones."""
    watched = [fan for fan in session.fans if fan.turned]
    if not watched:
        return _Still()
    began = updated = monotonic()
    shown: dict[str, float | None] = {}
    since: dict[str, float] = {}
    while True:
        sleep(1)
        _show_life(state_file)
        now = monotonic()
        with suppress(FanControlError):
            latest = {s.identifier: s.value for s in rpc.sensors()}
            # As text, in which a value that is no number is equal to itself.
            if repr(latest) != repr(shown):
                shown, updated = latest, now
        for fan in watched:
            if _stands(fan, shown):
                since.setdefault(fan.control, now)
            else:
                since.pop(fan.control, None)
        still = [f for f in watched if now - since.get(f.control, now) >= _STANDS_S]
        is_old = now - updated >= _STANDS_S
        if is_old:
            trouble.tell("FanControl has stopped updating")
        if now - began >= _KEEP_TRYING_S:
            old = [f for f in watched if shown.get(f.speed_sensor or "") == 0]
            return _told_apart([*still, *(old if is_old else ())], shown)
        if now - began >= _STANDS_S and not is_old and len(still) == len(since):
            return _told_apart(still, shown)


def _stands(fan: TestedFan, shown: Mapping[str, float | None]) -> bool:
    """Whether it stands still, and nothing says that it should."""
    if shown.get(fan.speed_sensor or "") != 0:
        return False
    percent = shown.get(fan.control)
    if percent is None:  # nothing asks for a stop, unless a card rests by itself
        return not is_graphics(fan.control)
    return percent > 0 and percent >= fan.stands_still_below


def _told_apart(
    still: Sequence[TestedFan], shown: Mapping[str, float | None]
) -> _Still:
    def is_faulty(fan: TestedFan) -> bool:
        percent = shown.get(fan.control) or 0.0
        return fan.turns_from is not None and percent >= fan.turns_from

    def unsure(fan: TestedFan) -> StoppedFan:
        is_controlled = fan.turns_from is not None
        return StoppedFan(fan.name, shown.get(fan.control) if is_controlled else None)

    fans = {fan.name: fan for fan in still}.values()
    return _Still(
        tuple(fan.name for fan in fans if is_faulty(fan)),
        tuple(unsure(fan) for fan in fans if not is_faulty(fan)),
    )


def _can_start_again(rpc: Rpc, state_file: Path, session: Session) -> bool:
    """Not when people have chosen another config meanwhile."""
    if not (session.is_known and _is_ours(state_file, session.test_config)):
        return False
    try:
        current = rpc.current_config()
    except FanControlError:
        return False
    return _same(current, session.user_config) and session.test_config.exists()


def _current(rpc: Rpc) -> Path:
    """One that is still starting has none yet, and then takes up its last one, which
    is the test's."""
    current = rpc.current_config()
    if not current.name or current.is_dir():
        raise FanControlError("FanControl has not loaded a config yet.")
    return current


def forget(state_file: Path, session: Session, startup: Startup) -> None:
    """Remove what the test needed."""
    folder = session.test_config.parent
    if _is_ours(state_file, session.test_config):
        with suppress(OSError):
            for file in [session.test_config, *folder.glob("*.sensor")]:
                file.unlink(missing_ok=True)
            folder.rmdir()
    with suppress(FanControlError):
        latest = load_session(state_file)
        if latest is not None and latest.test_config != session.test_config:
            _drop_own_config(session, startup)
            return  # the next test has begun, and needs the rest
    try:
        startup.remove()
    except OSError:  # at the next sign-in it finds nothing to do and goes
        _logger.warning("the restore at sign-in could not be removed", exc_info=True)
    try:
        when_free(lambda: state_file.unlink(missing_ok=True))
    except OSError:  # whoever finds it sees that the fans are back, and tries again
        _logger.warning("%s could not be removed", state_file, exc_info=True)
        return
    _drop_own_config(session, startup)  # last: while there is a note, it may be needed


def _same(one: Path, other: Path) -> bool:
    return os.path.normcase(one) == os.path.normcase(other)
