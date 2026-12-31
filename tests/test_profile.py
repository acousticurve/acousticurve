import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from acousticurve.analysis import FanResult, StepResult
from acousticurve.dsp.badspeeds import BadRange, FixedTone
from acousticurve.dsp.pulsing import Pulse
from acousticurve.dsp.spectrum import Spectrum
from acousticurve.dsp.tones import Series, Tone
from acousticurve.fancontrol.model import Readings, Temperature
from acousticurve.measure.disturbance import Spread, Surroundings
from acousticurve.measure.heat_history import (
    HeatHistory,
    HeatLog,
    HeatPhase,
    PartHeat,
)
from acousticurve.pairs import ListenedPair
from acousticurve.profile.store import (
    FanToTest,
    HeatAtEnd,
    Profile,
    load_profile,
    load_spectra,
    save_profile,
)

FAN = FanResult(
    name="Exhaust",
    identifier="/lpc/it87952e/control/2",
    steps=[
        StepResult(
            45,
            700,
            -60.5,
            1.5,
            False,
            True,
            [Tone(105.2, -70, 12.5)],
            [Pulse(105, 2, 9)],
        ),
        StepResult(50, None, -58, 9, True, False, [], []),
    ],
    series=[Series(9.02, 14)],
    bad=[BadRange(45, 50, 700, None)],
    fixed=[FixedTone(700, (0, 1), False)],
    unavoidable=[FixedTone(440, (0,), True)],
    notes=["The recording at 50% was unsteady"],
    followed=False,
    silent=[20.0, 25.0],
)
PROFILE = Profile("Desktop Microphone", "webcam", "exclusive", None, [FAN])
SPECTRA = {"Exhaust/45": Spectrum(np.arange(3.0), np.array([-90.0, -80.0, -85.0]))}


def test_profile_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    save_profile(PROFILE, SPECTRA, path)
    assert load_profile(path) == PROFILE


def test_what_a_later_part_of_the_test_needs_is_kept(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    unfinished = replace(
        PROFILE,
        measured="2026-12-28T14:32",
        room_db=-82.5,
        full_speed_db=-51.0,
        dba_offset_db=120.0,
        remaining=[FanToTest("/fan/2", "Intake")],
        loudness_compares=False,
        surroundings={
            "room": Surroundings({"Card fan": Spread(890, 900, 905)}, {}, {}),
            "Exhaust/45": Surroundings(
                {}, {"cpu": Spread(1, 3, 9)}, {"gpu": Spread(20, 21.5, 30)}
            ),
        },
    )
    save_profile(unfinished, SPECTRA, path)
    assert load_profile(path) == unfinished
    (spectrum,) = load_spectra(path).values()
    assert spectrum.level_db.tolist() == [-90, -80, -85]


def test_the_pairs_that_were_listened_to_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    pairs = [
        ListenedPair(("/fan/1", "/fan/2"), (80, 77.5), 183.2, 2.4, 14.5),
        ListenedPair(("/fan/1", "/fan/3"), (60, 65), 140, None, None),
    ]
    undecided = [("/fan/2", "/fan/3")]
    listened = replace(PROFILE, pairs=pairs, undecided_pairs=undecided)
    save_profile(listened, SPECTRA, path)
    assert load_profile(path) == listened


def test_why_a_test_ended_is_kept(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    ended = replace(
        PROFILE,
        ended="The test ended, because the CPU got too warm. Wait.",
        ended_by="heat",
        unfinished=replace(FAN, name="Intake", bad=[], fixed=[]),
        heat=[HeatAtEnd("/amdcpu/0/temperature/0", "Some CPU", 86.5, 90)],
    )
    save_profile(ended, SPECTRA, path)
    assert load_profile(path) == ended


def test_the_temperatures_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    history = HeatHistory(
        (0.0, 1.1, 2.2),
        (PartHeat("CPU", 75, (45.5, None, 46)), PartHeat("Drive", 70, (38, 38, 39))),
        (HeatPhase("off", 0.4, 1.5), HeatPhase("fan", 1.5, 2.2, "Exhaust")),
        (1.9,),
    )
    kept = replace(PROFILE, temperatures=history)
    save_profile(kept, SPECTRA, path)
    assert load_profile(path) == kept


def test_a_damaged_chart_does_not_cost_the_result(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    history = HeatHistory((0.0,), (PartHeat("CPU", 75, (45.5,)),), (), ())
    save_profile(replace(PROFILE, temperatures=history), SPECTRA, path)
    fields = json.loads(path.read_text(encoding="utf-8"))
    del fields["temperatures"]["phases"]
    path.write_text(json.dumps(fields), encoding="utf-8")
    assert load_profile(path) == replace(PROFILE, temperatures=None)


def test_an_hour_of_temperatures_is_a_small_file(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    cpu, memory = "/amdcpu/0/temperature/0", "/memory/dimm/0/temperature/0"
    now = [0.0]
    sensors = [Temperature(cpu, "Chip", 90), Temperature(memory, "Module", 70)]
    log = HeatLog(sensors, lambda: now[0])
    for second in range(3600):
        now[0] = float(second)
        log.add(Readings({}, {}, {cpu: 45.5 + second % 30, memory: 41.5}))
    save_profile(replace(PROFILE, temperatures=log.history()), SPECTRA, path)
    assert path.stat().st_size < 50_000


def test_an_older_file_has_no_room(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    save_profile(PROFILE, SPECTRA, path)
    fields = json.loads(path.read_text(encoding="utf-8"))
    for added in ("measured", "room_db", "full_speed_db", "dba_offset_db"):
        del fields[added]
    del fields["remaining"], fields["loudness_compares"], fields["surroundings"]
    for added in ("ended", "ended_by", "unfinished", "heat", "temperatures", "pairs"):
        del fields[added]
    for added in ("silent", "followed", "alone"):
        del fields["fans"][0][added]
    path.write_text(json.dumps(fields), encoding="utf-8")
    assert load_profile(path) == replace(
        PROFILE, fans=[replace(FAN, followed=True, silent=[])]
    )


def test_a_crash_while_saving_leaves_the_earlier_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "result.json"
    save_profile(PROFILE, SPECTRA, path)

    def crash(file: int) -> None:
        raise OSError("the power went")

    monkeypatch.setattr("os.fsync", crash)
    with pytest.raises(OSError, match="power"):
        save_profile(replace(PROFILE, microphone="Other"), {}, path)
    assert load_profile(path) == PROFILE
    assert list(load_spectra(path)) == ["Exhaust/45"]


def test_only_spectra_are_kept(tmp_path: Path) -> None:
    save_profile(PROFILE, SPECTRA, tmp_path / "result.json")
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["result.json", "result.spectra.npz"]
    with np.load(tmp_path / "result.spectra.npz") as saved:
        assert sorted(saved.files) == ["Exhaust/45/freqs", "Exhaust/45/level_db"]


def test_other_version_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    path.write_text(json.dumps({"format_version": 2}), encoding="utf-8")
    with pytest.raises(ValueError, match="version 2"):
        load_profile(path)


def test_damaged_profile_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    path.write_text('{"format_version": 1, "fans": 3}', encoding="utf-8")
    with pytest.raises(ValueError, match=r"result\.json"):
        load_profile(path)
