# FanControl settings that affect the test

AcoustiCurve reads your fans and temperatures through FanControl. If FanControl doesn't show a fan, it can't be tested.
If it doesn't show a temperature, that part can't be protected from overheating.

FanControl's default settings work for most PCs. You only need this page if a fan is missing or if AcoustiCurve sent you
here. AcoustiCurve reads these settings but never changes them.

**The CPU source must be on. Without it, no test starts**, because AcoustiCurve couldn't monitor the CPU temperature
while the fans run slowly. It is on by default. All other sources are optional.

This page also mentions the [cooling test and new curves](cooling-and-curves.md).

## Sources for fans and temperatures

FanControl's settings have a list of sources. You can turn each one on or off.

| Source | What it provides | If it is off |
| --- | --- | --- |
| CPU | CPU temperature and power draw | No test can start |
| Motherboard, Controller, Embedded EC | Fans connected to your motherboard or a fan controller | Those fans are missing |
| GPU, NvAPI, ADLX | GPU temperature and fans | See the next section |
| Memory | RAM temperature, if your modules have a sensor | The tests can't monitor your RAM |
| Storage | Drive temperatures | The tests can't monitor your drives |

After you change a source, check in FanControl that your fans and curves are still there. The same fan can have a
different name in another source, and a curve that used the old one has to be assigned again.

## GPUs

FanControl can read a GPU in several ways. **GPU** works for most cards, **NvAPI** is NVIDIA's own interface and
**ADLX** is AMD's. You only need one that works.

If all of them are off, the Fans page shows: "Your GPU fans are not listed because FanControl is not set to read your
GPU." You can still test all other fans. The cooling test will skip the GPU load, because the GPU temperature couldn't
be monitored, and the new curves won't take the GPU into account. The Cooling test page and the Curves page say so too.
To change that, turn on one of the sources and restart FanControl.

### Why some people turn them off

- On some PCs, the GPU driver responds slowly while the GPU is under load. FanControl waits for the response, and until
  then no fan changes speed.
- Some people control the GPU fans with another program. Two programs that control the same fan interfere with each
  other.
- On AMD cards, setting any fan speed in FanControl resets the overclocking settings in AMD Adrenalin to their defaults.
  Only reading the temperature doesn't do that.

You can leave them off. The sound test works for all other fans.

### If the GPU shows no temperature

Many laptops and some PCs turn the GPU off when it isn't needed. It then shows no temperature. You can still start a
test as long as there is a CPU temperature. If the GPU wakes up during the test and is too hot, the test stops and your
fan settings are restored.

## 30% and 0% on GPUs

Newer NVIDIA cards don't let other programs run their fans slower than 30%. AcoustiCurve skips those speeds in the test,
and its curves never use them.

A GPU can stop its fans completely, but only by itself. FanControl has a setting for this, **0% hardware curve
override**. When it is on, a curve at 0% hands control of the fans back to the card. The card stops them when it is cool
enough, usually below 35 to 45 °C, and uses little power. With two or more monitors, some cards use too much power for
that, so their fans keep running.

When the setting is off, the fans of an NVIDIA card never run slower than 30% while FanControl controls them.

GPU fans aren't selected by default. In the sound test, all selected fans have to stop, but a GPU may keep its fans
running or start them by itself. Their noise is then part of the other recordings and can mask another fan's hum. To
test the GPU fans, select them and leave out the others to save time.

If you create your own curve that includes 0%, set both **Start %** and **Stop %** of that fan to 30. The fan then goes
straight from 30% to 0%. When the setting is on, AcoustiCurve does this for you in the config it creates.

Most AMD cards also have a minimum speed, usually 30%. They too only stop their fans below a certain temperature.

## Speed sensors

Each motherboard fan has a control, which sets its speed, and a speed sensor, which measures its RPM. FanControl has to
know which sensor belongs to which control. This is called pairing.

If a fan isn't paired, AcoustiCurve can't check whether it is spinning or how fast. The sound test still works, but it
waits longer after each change and can't tell a stopped fan from a quiet one.

To pair a fan, open its card in FanControl and choose its speed sensor. If you don't know which one it is, change the
fan's speed and see which RPM value changes. Fans with only two wires don't report RPM, so they can't be paired.

## Calibration

FanControl can calibrate a paired fan. It runs the fan through its speeds and records the percentage at which it stops
and starts again.

AcoustiCurve uses this. If your fan stops below 25%, the sound test doesn't record it at 20%, and the results show that
speed as silent. Calibrate again after you replace a fan.

## How often drives are read

FanControl reads drives once a minute by default. The cooling test waits for new readings, so drives make each step a
little longer. If you set **Storage update interval** to more than a few minutes, many steps will end before the drive
temperature has stabilised, and the drive results will be less reliable.

## Settings that change a curve's output

Offset, minimum, maximum, step up and step down all change the speed that a curve sets. During a test, AcoustiCurve uses
a copy of your config without them. The curves it creates don't use an offset, minimum or maximum either, and it tells
you if one of yours was left out.

## More about FanControl

- [FanControl documentation](https://getfancontrol.com/docs/)
- [Nvidia 30% and 0 RPM](https://github.com/Rem0o/FanControl.Releases/wiki/Nvidia-30%25-and-0-RPM) in the FanControl
  wiki
