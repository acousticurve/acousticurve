from pathlib import Path

import numpy as np
import pytest
from scipy.io import wavfile
from synth import RATE, fan_audio

from acousticurve.cli import main
from acousticurve.dsp.arrays import Floats
from acousticurve.profile.store import load_profile
from acousticurve.recordings import read_wav

HEADER = "fan,role,percent,rpm,wav"


def write_wav(path: Path, samples: Floats, rate: int = RATE) -> None:
    wavfile.write(path, rate, np.round(samples * 32767).astype(np.int16))


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Room noise and a sweep that hums at 50 and 55 %."""
    folder = tmp_path_factory.mktemp("sweep")
    write_wav(folder / "room.wav", fan_audio(2, seed=99))
    rows = [HEADER, ",room,,,room.wav"]
    for i, percent in enumerate(range(10, 101, 10)):
        rows.append(add_step(folder, percent, i, bump=0))
    for i, percent in enumerate((45, 50, 55, 65)):
        if percent != 50:
            rows.append(add_step(folder, percent, 20 + i, bump=15 * (percent == 55)))
    add_step(folder, 50, 30, bump=15)
    (folder / "sweep.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return folder


def add_step(folder: Path, percent: int, seed: int, bump: float) -> str:
    audio = fan_audio(percent * 15, seed=seed, bumps={1: bump})
    write_wav(folder / f"{percent}.wav", audio)
    return f"Exhaust,step,{percent},{percent * 15},{percent}.wav"


def analyse(csv: Path, out: Path) -> int:
    return main(["analyse", str(csv), "--out", str(out)])


def test_full_run(
    folder: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "result.json"
    assert analyse(folder / "sweep.csv", out) == 0
    assert "Exhaust: hums at 50-55 %" in capsys.readouterr().out
    (fan,) = load_profile(out).fans
    assert [s.percent for s in fan.steps] == sorted(s.percent for s in fan.steps)


def test_csv_from_a_spreadsheet(folder: Path, tmp_path: Path) -> None:
    text = (folder / "sweep.csv").read_text(encoding="utf-8")
    csv = folder / "excel.csv"
    csv.write_text(text.replace("\n", "\r\n\r\n"), encoding="utf-8-sig", newline="")
    assert analyse(csv, tmp_path / "result.json") == 0


def fails(folder: Path, rows: list[str], capsys: pytest.CaptureFixture[str]) -> str:
    csv = folder / "bad.csv"
    csv.write_text("\n".join([HEADER, *rows]), encoding="utf-8")
    assert analyse(csv, folder / "bad.json") == 2
    error = capsys.readouterr().err
    assert error.count("\n") == 1
    return error


ROOM = ",room,,,room.wav"


def test_missing_file(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    error = fails(folder, [ROOM, "Exhaust,step,50,750,gone.wav"], capsys)
    assert "row 3" in error and "gone.wav" in error


@pytest.mark.parametrize(("wav", "message"), [("", "wav is missing"), (".", "'.'")])
def test_a_cell_that_names_no_file(
    folder: Path, capsys: pytest.CaptureFixture[str], wav: str, message: str
) -> None:
    error = fails(folder, [ROOM, f"Exhaust,step,50,750,{wav}"], capsys)
    assert "row 3" in error and message in error


def test_short_file(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_wav(folder / "short.wav", fan_audio(750, seed=1)[:RATE])
    error = fails(folder, [ROOM, "Exhaust,step,50,750,short.wav"], capsys)
    assert "short.wav" in error and "shorter than 2 seconds" in error


def test_other_sample_rate(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_wav(folder / "slow.wav", fan_audio(750, seed=1), rate=44100)
    error = fails(folder, [ROOM, "Exhaust,step,50,750,slow.wav"], capsys)
    assert "slow.wav" in error and "44100" in error and "48000" in error


def test_no_room_row(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert "room" in fails(folder, ["Exhaust,step,50,750,50.wav"], capsys)


@pytest.mark.parametrize(
    "row", ["Exhaust,step,fast,750,50.wav", "Exhaust,stop,50,750,50.wav"]
)
def test_wrong_value(
    folder: Path, row: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "row 3" in fails(folder, [ROOM, row], capsys)


@pytest.mark.parametrize(
    ("arguments", "helper", "passed"),
    [
        (["--watchdog", "state.json"], "fancontrol.watchdog.main", ["state.json"]),
        (["--launch", "state.json"], "fancontrol.watchdog.launch", ["state.json"]),
        (["--restore", "state.json"], "fancontrol.restart.main", ["state.json"]),
        (["--load", "cpu", "1", "5"], "measure.loads.load_main", ["cpu", "1", "5"]),
        (["self-check"], "selfcheck.self_check", None),
    ],
)
def test_starts_a_helper(
    monkeypatch: pytest.MonkeyPatch,
    arguments: list[str],
    helper: str,
    passed: list[str] | None,
) -> None:
    calls: list[list[str] | None] = []

    def run(argv: list[str] | None = None) -> int:
        calls.append(argv)
        return 7

    monkeypatch.setattr(f"acousticurve.{helper}", run)
    assert main(arguments) == 7
    assert calls == [passed]


def test_opens_the_window_without_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("acousticurve.ui.real.open_window", lambda: 5)
    assert main([]) == 5


def test_missing_csv(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert analyse(tmp_path / "none.csv", tmp_path / "out.json") == 2
    assert "none.csv" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("dtype", "scale"), [("int16", 2**15 - 1), ("int32", 2**31 - 1), ("float32", 1)]
)
def test_wav_formats(tmp_path: Path, dtype: str, scale: float) -> None:
    left = np.array([0, 0.5, -0.5, 0.25])
    stereo = (np.stack([left, left * 0], axis=1) * scale).astype(np.dtype(dtype))
    wavfile.write(tmp_path / "a.wav", RATE, stereo)
    samples, rate = read_wav(tmp_path / "a.wav")
    assert rate == RATE and samples == pytest.approx(left, abs=1e-4)
