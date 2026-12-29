"""The command line."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from . import selfcheck
from .analysis import FanResult, analyse_fan
from .dsp.badspeeds import BadRange
from .dsp.spectrum import Spectrum
from .dsp.thresholds import Thresholds
from .fancontrol import restart, watchdog
from .measure import loads
from .profile.store import Profile, save_profile
from .recordings import read_sweeps
from .ui import real


def main(argv: Sequence[str] | None = None) -> int:
    given = list(sys.argv[1:] if argv is None else argv)
    # The app starts itself again as its own helper; that is not for people to use.
    if given[:1] == ["--watchdog"]:
        return watchdog.main(given[1:])
    if given[:1] == ["--launch"]:
        return watchdog.launch(given[1:])
    if given[:1] == ["--restore"]:
        return restart.main(given[1:])
    if given[:1] == ["--load"]:
        return loads.load_main(given[1:])
    if given[:1] == ["mcp"]:
        # The packaged program comes here by a shorter way; see entry_cli.py.
        from .assistant import server

        return server.main(given[1:])
    if not given:
        return real.open_window()
    parser = argparse.ArgumentParser(
        prog="acousticurve",
        description=("Finds the fan speeds that hum in your PC, using a microphone."),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    analyse = commands.add_parser(
        "analyse", help="analyse recordings of fans at known speeds"
    )
    analyse.add_argument(
        "csv", type=Path, help="CSV file that describes each recording"
    )
    analyse.add_argument(
        "--out", type=Path, required=True, help="JSON file to write the results to"
    )
    commands.add_parser("self-check", help="check that this copy of the app works")
    commands.add_parser(
        "mcp", help="let AI assistants on this PC use the app; they start this"
    )
    arguments = parser.parse_args(given)
    if arguments.command == "self-check":
        return selfcheck.self_check()
    csv: Path = arguments.csv
    out: Path = arguments.out
    try:
        _analyse(csv, out)
    except (OSError, ValueError) as error:
        print(f"acousticurve: {error}", file=sys.stderr)
        return 2
    return 0


def _analyse(csv: Path, out: Path) -> None:
    th = Thresholds()
    room, sweeps = read_sweeps(csv, th)
    spectra: dict[str, Spectrum] = {"room": room.spectrum}
    fans: list[FanResult] = []
    for sweep in sweeps:
        fan = analyse_fan(sweep.name, None, sweep.steps, room, sweep.reference, th)
        fans.append(fan)
        spectra[f"{sweep.name}/reference"] = sweep.reference.spectrum
        for step in sweep.steps:
            spectra[f"{sweep.name}/{step.percent:g}"] = step.recording.spectrum
    save_profile(Profile("recordings", "unknown", "file", None, fans), spectra, out)
    for fan in fans:
        print(describe(fan))


def describe(fan: FanResult) -> str:
    """What was found, for a person to read."""
    if fan.bad:
        found = f"hums at {' and '.join(_range(b) for b in fan.bad)}"
    else:
        found = "no humming speeds found"
    lines = [f"{fan.name}: {found}"]
    lines += [f"  {note}" for note in fan.notes]
    lines += [
        (f"  Unconfirmed tone at {tone.freq_hz:.0f} Hz; it may be background noise")
        for tone in fan.fixed
        if not tone.confirmed
    ]
    lines += [
        (f"  Tone at {tone.freq_hz:.0f} Hz at most speeds, so no fan speed avoids it")
        for tone in fan.unavoidable
    ]
    pulsing = [s.percent for s in fan.steps if s.pulses]
    if pulsing:
        speeds = ", ".join(f"{p:g}" for p in pulsing)
        lines.append(f"  Two fans cause a pulsing sound at {speeds}%")
    return "\n".join(lines)


def _range(bad: BadRange) -> str:
    if bad.low_percent == bad.high_percent:
        return f"{bad.low_percent:g}%"
    return f"{bad.low_percent:g}-{bad.high_percent:g}%"
