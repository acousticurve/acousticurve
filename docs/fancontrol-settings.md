# FanControl settings that affect the test

AcoustiCurve reads your fans and temperatures through FanControl. If FanControl doesn't show a fan, it can't be tested.
If it doesn't show a temperature, that part can't be protected from overheating.

FanControl's default settings work for most PCs. You only need this page if a fan is missing or if AcoustiCurve sent you
here. AcoustiCurve reads these settings but never changes them.

**The CPU source must be on. Without it, no test starts**, because AcoustiCurve couldn't monitor the CPU temperature
while the fans run slowly. It is on by default. **If your PC has a separate GPU, the cooling test also needs a source
that shows its temperature.** All other sources are optional.

This page also mentions the [cooling test and new curves](cooling-and-curves.md).

## Sources for fans and temperatures

FanControl's settings have a list of sources. You can turn each one on or off.

| Source | What it provides | If it is off |
| --- | --- | --- |
| CPU | CPU temperature, and its power draw on some PCs. For the cooling test, the app can also read the power draw from Windows | No test can start |
| Motherboard, Controller, Embedded EC | Fans connected to your motherboard or a fan controller | Those fans are missing |
| GPU, NvAPI, ADLX | GPU temperature and fans | No cooling test and no new curves if your PC has a separate GPU. See the next section. |
| Memory | RAM temperature, if your modules have a sensor | The tests can't monitor your RAM, and the new curves can't take it into account |
| Storage | Drive temperatures | The tests can't monitor your drives, and the new curves can't take them into account |

After you change a source, check in FanControl that your fans and curves are still there. The same fan can have a
different name in another source, and a curve that used the old one has to be assigned again.

## GPUs

FanControl can read a GPU in several ways. **GPU** works for most cards, **NvAPI** is NVIDIA's own interface and
**ADLX** is AMD's. You only need one that works.

If all of them are off, the Fans page shows: "Your GPU fans are not listed because FanControl does not control them. All of
its GPU sources are turned off." That is also the case if the GPU's temperature comes from a plugin. The sound test still
works for all other fans.

**With a separate GPU, there is no cooling test without its temperature.** Nobody could tell which fans the GPU needs,
and new curves could let it get too hot in a game. To turn a source on:

1. In FanControl's settings, turn on **GPU**. If it shows nothing for your card, turn on **NvAPI** for NVIDIA or
   **ADLX** for AMD.
2. Close FanControl completely, then start it again.
3. Check that the GPU temperature shows, and that your fans and curves are still there.
4. Save the config in FanControl.
5. Press **Check again** on the Cooling test page.

A separate GPU is a graphics card, or an NVIDIA or AMD chip of its own in a laptop. An integrated GPU is a part of the
CPU, whose temperature is always monitored, so it needs no source. AcoustiCurve asks Windows which one your PC has. If
Windows doesn't tell, the page asks you.

### Why some people turn them off

- On some PCs, the GPU driver responds slowly while the GPU is under load. FanControl waits for the response, and until
  then no fan changes speed.
- Some people control the GPU fans with another program. Two programs that control the same fan interfere with each
  other.
- On AMD cards, setting any fan speed in FanControl resets the overclocking settings in AMD Adrenalin to their defaults.
  Only reading the temperature doesn't do that.

You can leave them off for the sound test. For the cooling test and the new curves, FanControl only has to read the
temperature. It doesn't have to control the GPU fans, so they don't need a curve in FanControl.

**Keep the source turned on as long as you use the new curves.** Without it, your fans may not speed up when the GPU
gets hot. If you want to turn it off again, load your own config first.

### If another program reads your GPU

You can leave FanControl's GPU sources off if another program or a FanControl plugin already gives FanControl your GPU
temperature. The Cooling test page then asks **Which sensor shows your GPU temperature?** Select it there. It has to show
the temperature of the GPU chip, not of the case or the motherboard. Sensors that FanControl reads from a file are not
listed.

- At the start, the test runs a short GPU load. If the sensor doesn't get warmer, the test doesn't start.
- The test stops if the sensor doesn't change for 5 minutes under GPU load. With an NVIDIA GPU, it compares the sensor
  with the driver instead, and stops if they are 15 °C apart for 45 seconds.
- **Keep that program running as long as you use the new curves.** If it stops, FanControl can go on showing the last
  value, and your fans then don't speed up when the GPU gets hot.

### If the GPU shows no temperature

Many laptops and some PCs turn the GPU off when it isn't needed. It then shows no temperature. You can still start a
sound test as long as there is a CPU temperature. If the GPU wakes up during the test and is too hot, the test stops and
your fan settings are restored. The cooling test wakes the GPU up first.

If it never shows a temperature, try another of the three sources, or update the GPU driver. The driver also helps if
the page says that your GPU can't be put under load.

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

You usually don't have to pair the fans of a graphics card. If nobody has paired them in FanControl 289 or later,
AcoustiCurve uses the card's own speed sensors. If you remove the pairing in FanControl, it doesn't use them.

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

## Hidden curves and sensors

FanControl can hide a card. What it stands for goes on working. AcoustiCurve hides the new curves and sensors that only feed
another curve, so you see one new curve for each fan. To see all of them, turn on **Show hidden cards** in FanControl.
Don't delete a hidden card: the curve of a fan may need it.

## More about FanControl

- [FanControl documentation](https://getfancontrol.com/docs/)
- [Nvidia 30% and 0 RPM](https://github.com/Rem0o/FanControl.Releases/wiki/Nvidia-30%25-and-0-RPM) in the FanControl
  wiki
