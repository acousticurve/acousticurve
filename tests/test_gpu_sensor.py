"""People who read their GPU another way than with FanControl's own sources say which
sensor shows it."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import override

import pytest
from cooling_pc import PARTS, FakeMeter, Part, SimulatedPC
from cooling_rig import GPU, CoolingRig
from test_cooling_gpu import LIMITS, PLAN

from acousticurve.curves.sensors import gpu_was_seen, group_alike, part_name
from acousticurve.fancontrol.guards import list_temperatures
from acousticurve.fancontrol.model import Finding, Temperature
from acousticurve.fancontrol.rpc import Sensor
from acousticurve.fancontrol.warmth import part_of, separate_gpus
from acousticurve.measure.cooling import CoolingProgress, CoolingTest, CoolingTestError
from acousticurve.measure.cooling_model import CoolingResult
from acousticurve.measure.cooling_store import load_cooling, save_cooling
from acousticurve.measure.gpu_sensor import GpuSensor
from acousticurve.settings import Settings, load_settings, save_settings
from acousticurve.ui.pages import CoolingPage

PLUGIN = "Plugin/some-program/1"
OFF = Finding("card-temperature", "protect", "It is off.", ("GPU", "NvAPI", "ADLX"))


# What FanControl shows


def test_the_sensor_that_people_name_is_guarded_as_a_gpu() -> None:
    shown = [
        Sensor("/amdcpu/0/temperature/2", "Temperature", "Core (Tctl/Tdie)", "CPU", 50),
        Sensor(PLUGIN, "Temperature", "Virtual 1", "Some program", 45),
        Sensor("/lpc/x/temperature/1", "Temperature", "System", "Board", 35),
    ]
    before = {t.identifier: t for t in list_temperatures({}, shown)}
    assert not before[PLUGIN].guarded and not separate_gpus([*before.values()])
    after = {t.identifier: t for t in list_temperatures({}, shown, PLUGIN)}
    assert after[PLUGIN].guarded and after[PLUGIN].limit_c == 85
    assert part_of(after[PLUGIN]).name == "GPU"
    assert [t.identifier for t in separate_gpus([*after.values()])] == [PLUGIN]
    assert after["/lpc/x/temperature/1"] == before["/lpc/x/temperature/1"]


def test_a_named_sensor_that_is_gone_is_no_gpu() -> None:
    shown = [Sensor("/lpc/x/temperature/1", "Temperature", "System", "Board", 35)]
    assert not separate_gpus(list_temperatures({}, shown, PLUGIN))


# The test


class PluginPC(SimulatedPC):
    """Its GPU is only shown by a sensor that has nothing of a GPU in its name."""

    @override
    def temperatures(self) -> list[Temperature]:
        return [
            replace(t, shows_gpu=True) if t.identifier == PLUGIN else t
            for t in super().temperatures()
        ]


def plugin_pc(part: Part = PARTS["gpu"]) -> PluginPC:
    others = {key: other for key, other in PARTS.items() if key != "gpu"}
    return PluginPC(parts={**others, PLUGIN: replace(part, name="Virtual 1")})


class CardMeter(FakeMeter):
    def __init__(self, celsius: Callable[[], float | None]) -> None:
        super().__init__()
        self._celsius = celsius

    @override
    def temperature_c(self) -> float | None:
        return self._celsius()


def run(
    pc: SimulatedPC,
    *,
    meter: FakeMeter | None = None,
    earlier: CoolingResult | None = None,
    tell: Callable[[CoolingProgress], None] = lambda now: None,
) -> CoolingResult:
    limits = {**LIMITS, PLUGIN: 85.0}
    return CoolingTest(
        pc,
        pc,
        PLAN,
        {sensor: limit for sensor, limit in limits.items() if sensor in pc.parts},
        pc.clock,
        pc.sleep,
        meter or FakeMeter(),
        earlier=earlier,
        has_gpu=True,
    ).run(tell, lambda: False)


def test_the_whole_test_with_such_a_sensor(tmp_path: Path) -> None:
    result = run(plugin_pc())
    assert result.gpu_sensor == PLUGIN
    assert part_name(PLUGIN, result).name == "GPU" and gpu_was_seen(result)
    save_cooling(result, tmp_path / "it.json")
    loaded = load_cooling(tmp_path / "it.json")
    assert loaded.gpu_sensor == PLUGIN and gpu_was_seen(loaded)


def test_people_are_told_about_their_gpu_not_about_a_plugin() -> None:
    hot = replace(PARTS["gpu"], chip={"gpu": 45}, cooler={"gpu": 20})
    seen: list[str] = []
    run(plugin_pc(hot), tell=lambda now: seen.append(now.message))
    assert any(". Your GPU came close to its limit" in message for message in seen)
    assert not any("Virtual 1" in message for message in seen)


def test_results_from_before_have_no_such_sensor(tmp_path: Path) -> None:
    path = tmp_path / "it.json"
    save_cooling(run(SimulatedPC()), path)
    text = path.read_text(encoding="utf-8").replace('"gpu_sensor": ""', '"other": ""')
    path.write_text(text, encoding="utf-8")
    assert load_cooling(path).gpu_sensor == ""


def test_another_sensor_does_not_share_a_curve_with_it() -> None:
    result = run(plugin_pc())
    second = "Plugin/some-program/2"
    result = replace(
        result,
        names={**result.names, second: "Virtual 2"},
        limits={**result.limits, second: result.limits[PLUGIN]},
    )
    assert group_alike([PLUGIN, second], result, set()) == [(PLUGIN,), (second,)]


def test_a_sensor_that_the_gpu_load_does_not_warm_is_the_wrong_one() -> None:
    """It shows the case: the short GPU load at the start leaves it as it is."""
    pc = plugin_pc(Part("Case", {}, {"cpu": 9, "gpu": 9}, {"front": 0.5}))
    with pytest.raises(CoolingTestError, match="Virtual 1 did not get warmer") as error:
        run(pc)
    assert (error.value.ended_by, error.value.gpu) == ("gpu", "wrong-sensor")
    assert not [event for event in pc.events if event.startswith("begin")]


def test_a_sensor_that_shows_something_else_than_the_card_says() -> None:
    pc = plugin_pc()
    meter = CardMeter(lambda: pc.read().temperatures[PLUGIN])
    assert run(pc, meter=meter).gpu_sensor == PLUGIN

    pc = plugin_pc()
    colder = CardMeter(lambda: (pc.read().temperatures[PLUGIN] or 0) + 25)
    with pytest.raises(CoolingTestError, match="does not match") as error:
        run(pc, meter=colder)
    assert (error.value.ended_by, error.value.gpu) == ("gpu", "wrong-sensor")
    assert error.value.fans_back


def test_a_sensor_that_stands_still_under_load() -> None:
    pc = plugin_pc()

    def stop_the_program(now: CoolingProgress) -> None:
        if now.stage == "step" and PLUGIN not in pc.stuck:
            pc.stuck = {PLUGIN: 60.0}

    with pytest.raises(CoolingTestError, match="has not changed") as error:
        run(pc, tell=stop_the_program)
    assert (error.value.ended_by, error.value.gpu) == ("gpu", "lost")
    assert error.value.fans_back


def test_an_earlier_test_with_another_sensor_cannot_go_on() -> None:
    earlier = replace(run(SimulatedPC()), checks=(), checked={})
    with pytest.raises(CoolingTestError) as error:
        run(plugin_pc(), earlier=earlier)
    assert error.value.gpu == "not-in-test"


def test_a_steady_temperature_is_no_fault_while_the_card_says_the_same() -> None:
    watch = GpuSensor(PLUGIN, "Virtual 1")
    for second in range(900):
        assert watch.look(70.0, 71.0, second, loaded=True) is None
    for second in range(900, 1300):
        assert watch.look(70.0, None, second, loaded=False) is None


def test_a_card_that_is_slow_to_answer_is_no_fault() -> None:
    """One value for a few seconds, while the chip already warms."""
    watch = GpuSensor(PLUGIN, "Virtual 1")
    assert watch.look(45.0, 45.0, 0, loaded=True) is None
    for second in range(1, 15):
        assert watch.look(45.0, 62.0, second, loaded=True) is None
    assert watch.look(62.0, 63.0, 15, loaded=True) is None


# The window


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[CoolingRig]:
    rig = CoolingRig(tmp_path)
    yield rig
    rig.let_go.set()
    rig.session.close()


def show_plugin(rig: CoolingRig) -> None:
    usual = [t for t in rig.link.temperatures() if t.identifier != GPU]
    board = Temperature("/lpc/x/temperature/1", "System", 80, guarded=False)
    file = Temperature("File/gpu.sensor", "From a file", 80, guarded=False)

    def temperatures() -> list[Temperature]:
        said = rig.told.gpu_sensor == PLUGIN
        own = Temperature(PLUGIN, "Virtual 1", 85, guarded=said, shows_gpu=said)
        return [*usual, own, board, file]

    vars(rig.link)["temperatures"] = temperatures


def before(rig: CoolingRig) -> CoolingPage:
    rig.with_sound()
    rig.session.show("cooling")
    return rig.session.cooling_page()


@pytest.mark.parametrize("gaps", [[OFF], []])
def test_people_can_say_which_sensor_shows_their_gpu(
    rig: CoolingRig, gaps: list[Finding]
) -> None:
    show_plugin(rig)
    rig.link.gaps = gaps
    page = before(rig)
    assert page.next.label == "Check again"
    assert [s.name for s in page.sensors] == ["Board", "Virtual 1", "System"]
    assert not any(s.chosen for s in page.sensors)
    rig.session.choose_gpu_sensor("made up")
    assert not any(s.chosen for s in rig.session.cooling_page().sensors)
    rig.session.choose_gpu_sensor(PLUGIN)
    rig.link.gaps = []
    rig.until(lambda: rig.session.cooling_page().next.enabled)
    page = rig.session.cooling_page()
    assert page.next.label == "Start the cooling test"
    assert [s.name for s in page.sensors if s.chosen] == ["Virtual 1"]
    assert "GPU" in [row.part for row in page.limits]
    settings = load_settings(rig.folder / "settings.json")
    assert settings.gpu_sensor == PLUGIN

    rig.session.choose_gpu_sensor("")
    rig.link.gaps = gaps
    rig.until(lambda: rig.session.cooling_page().next.label == "Check again")
    assert load_settings(rig.folder / "settings.json").gpu_sensor == ""


def test_with_a_source_of_fancontrol_nobody_is_asked(rig: CoolingRig) -> None:
    assert before(rig).sensors == ()


def test_the_choice_stays(rig: CoolingRig) -> None:
    path = rig.folder / "settings.json"
    save_settings(Settings(gpu_sensor=PLUGIN), path)
    show_plugin(rig)
    assert before(rig).next.label == "Start the cooling test"
    assert rig.told.gpu_sensor == PLUGIN


def test_the_wrong_sensor_is_asked_for_again(rig: CoolingRig) -> None:
    show_plugin(rig)
    before(rig)
    rig.session.choose_gpu_sensor(PLUGIN)
    rig.until(lambda: rig.session.cooling_page().next.enabled)
    rig.gpu_trouble, rig.why = "wrong-sensor", "Virtual 1 did not get warmer."
    rig.session.show_next()
    rig.until(lambda: rig.session.testing)
    rig.let_go.set()
    rig.until(lambda: not rig.session.testing)
    rig.session.begin_cooling_afresh()
    page = rig.session.cooling_page()
    assert page.title == "The selected sensor does not show your GPU"
    names = [s.name for s in page.sensors]
    assert names == ["Virtual 1", "Board", "System", "None of these"]
