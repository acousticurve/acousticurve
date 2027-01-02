"""An app in the middle of a test, and its safety helper, as real processes.

Only FanControl is pretended. Run with a folder for that and one for the app's work,
then either what the helper is started with or what the app does.
"""

import ctypes
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import override

import linux_processes
from fake_fancontrol import EXHAUST, FakeFanControl

from acousticurve.fancontrol import processes, restore, watchdog
from acousticurve.fancontrol.link import FanControlLink
from acousticurve.fancontrol.processes import Identity, Process
from acousticurve.fancontrol.startup import RunKey

restore._STANDS_S = 1.0  # nobody has to wait for fans that are pretended
if sys.platform != "win32":
    processes.current = linux_processes.current
    processes.identify = linux_processes.identify
    processes.open_process = linux_processes.open_process

theirs, work, *given = sys.argv[1:]
this_program = [sys.executable, __file__, theirs, work]
nothing = [str(Path(work, "no such program"))]


class NoStartup(RunKey):
    """Leaves the registry alone."""

    @override
    def add(self, command: str) -> None: ...

    @override
    def remove(self) -> None: ...

    @override
    def keep_config(self, test: str, config: str) -> None: ...

    @override
    def kept_config(self, test: str) -> str | None: ...

    @override
    def drop_config(self, test: str) -> None: ...


def say(*words: object) -> None:
    print(*words, flush=True)


def connect() -> FakeFanControl:
    return FakeFanControl(Path(theirs))


def share_a_job(limits: int) -> None:
    """Everything in it ends with this process, which has the only hold on it."""
    if sys.platform != "win32":
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, in which LimitFlags is the fifth.
    information = (ctypes.c_uint32 * 36)()
    information[4] = 0x2000 | limits  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    this = ctypes.c_void_p(kernel.GetCurrentProcess())
    if not (
        kernel.SetInformationJobObject(job, 9, information, ctypes.sizeof(information))
        and kernel.AssignProcessToJobObject(job, this)
    ):
        raise ctypes.WinError(ctypes.get_last_error())


def run_app(then: str) -> None:
    if then == "job":
        share_a_job(0x0800)  # JOB_OBJECT_LIMIT_BREAKAWAY_OK
    elif then == "strict job":
        share_a_job(0)
    open_process: Callable[[Identity], Process] = processes.open_process

    def tell_and_open(identity: Identity) -> Process:
        process = open_process(identity)
        say("helper", identity.pid, identity.started)
        return process

    processes.open_process = tell_and_open
    if then == "only a child":
        watchdog.helper_program = lambda: nothing
    fancontrol = connect()
    link = FanControlLink(fancontrol, Path(work), NoStartup())
    link.begin([EXHAUST], 25)
    if then == "no second helper":
        watchdog.program = watchdog.helper_program = lambda: nothing
    if then == "end":
        link.end()
    say("ready")
    if then == "closing":
        link.end()
    if then == "window":
        run_window(link)
    else:
        time.sleep(60)


def run_window(link: FanControlLink) -> None:
    """Closing it gives the fans back, but FanControl hangs just then."""
    import tkinter

    window = tkinter.Tk()
    window.title(Path(work).as_posix())
    window.withdraw()

    def close() -> None:
        say("closing")
        time.sleep(60)
        link.end()

    window.protocol("WM_DELETE_WINDOW", close)
    window.mainloop()


if __name__ == "__main__":
    watchdog.program = watchdog.helper_program = lambda: this_program
    watchdog.RunKey = NoStartup
    watchdog.connect_rpc = connect
    match given:
        case ["--launch", *rest]:
            sys.exit(watchdog.launch(rest))
        case ["--watchdog", *rest]:
            sys.exit(watchdog.main(rest))
        case _:
            run_app(given[0])
