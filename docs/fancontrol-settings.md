# FanControl's settings and your test

AcoustiCurve reads your fans and temperatures through FanControl. A fan that FanControl does not show cannot be tested, and
a temperature that it does not show cannot be protected.

FanControl's standard settings work for most PCs. You only need this page if a fan is missing, or if AcoustiCurve sent you
here. AcoustiCurve reads these settings and never changes them.

**The source CPU has to be on. Without it, no test starts**, because AcoustiCurve could not see whether your processor stays
cool while the fans are slow. It is on unless somebody turned it off. All other sources are your choice.

This page also mentions a cooling test and new curves. Both are still to come.

## Where FanControl gets its fans and temperatures

FanControl's settings have a list of sources. Each one can be turned on or off.

| Source | What it shows | If it is off |
| --- | --- | --- |
| CPU | The processor's temperature and power | No test can start |
| Motherboard, Controller, Embedded EC | The fans that are plugged into your motherboard or a fan controller | Those fans are missing |
| GPU, NvAPI, ADLX | Your graphics card's temperature and fans | See the next section |
| Memory | The temperature of your memory modules, if they have a sensor | The tests cannot watch your memory |
| Storage | The temperature of your drives | The tests cannot watch your drives |

After you change a source, check in FanControl that your fans and curves are still there. The same fan can have another name
in another source, and a curve that used the old one then has to be set again.

## Graphics cards

FanControl can read a graphics card in more than one way. **GPU** works for most cards. **NvAPI** is NVIDIA's own way in, and
**ADLX** is AMD's. One that works is enough.

If all of them are off, you see this on the Fans page: "Your graphics card's fans are not shown, because FanControl does not
read the card." You can still test all your other fans. The cooling test leaves out the graphics load, because nobody would
see how warm the card gets. The new curves then do not look after the card either.

### Why some people turn them off

- On some PCs, the graphics driver answers slowly while the card is busy. FanControl waits for the answer, and until it
  comes, every fan keeps the speed it had.
- Some people let another program set the card's fans. Two programs that set the same fan get in each other's way.
- On AMD cards, any fan speed that FanControl sets puts the overclocking settings in AMD's Adrenalin software back to their
  defaults. Reading the temperature alone does not.

You can leave them off. The sound test works for all your other fans.

### A card that shows no temperature

Many laptops, and some PCs, switch the graphics card off while nothing needs it. It then shows no temperature. You can still
start a test as long as the processor shows its temperature. If the card wakes up during the test and is too warm, the test
ends and you get your fans back.

## 30 % and 0 % on graphics cards

Newer NVIDIA cards do not let another program run their fans slower than 30 %. AcoustiCurve leaves those speeds out of the
test, and its curves never ask for them.

A card can stop its fans completely, but only by itself. For that, FanControl has the setting **0% hardware curve override**.
With it on, a curve that says 0 % gives the fans back to the card. The card stops them when it is cool enough, usually below
35 to 45 °C, and when it uses little power. With two or more monitors, some cards use too much power for that, so their fans
keep turning.

With the setting off, the fans of an NVIDIA card run at 30 % or faster whenever FanControl sets them.

AcoustiCurve does not tick a graphics card's fans at first. In the sound test all ticked fans have to stop for a moment, and a card
may keep its fans running or start them by itself. Their sound is then in the other recordings and can hide the hum of
another fan. To test the card's fans, tick them, and leave out the others to save time.

If you make your own curve with 0 % in it, set both **Start %** and **Stop %** of that fan to 30. The fan then goes from 30 %
to 0 % without trying the speeds in between. When the setting is on, AcoustiCurve does this for you in
the config it makes.

Most AMD cards also have a slowest speed, usually 30 %. They too stop their fans only below a temperature of their own.

## Speed sensors

A motherboard fan has a control, which sets its speed, and a speed sensor, which counts its turns. FanControl has to know
which sensor belongs to which control. It calls this pairing.

Without a pair, AcoustiCurve cannot see whether a fan turns or how fast. The sound test still works, but it waits longer
after each change and cannot tell a stopped fan from a quiet one.

To pair a fan, open its card in FanControl and choose its speed sensor. If you do not know which one it is, change the fan's
speed and see which number follows. A fan with only two wires has no speed signal, so there is nothing to pair.

## Calibration

FanControl can calibrate a paired fan. It runs the fan through its speeds and remembers at which percent it stops and starts
again.

AcoustiCurve uses this. If your fan stands still below 25 %, the sound test does not record it at 20 %. The results show that
speed as silent. Calibrate again after you replace a fan.

## How often drives are read

FanControl reads drives once a minute unless you change that. The cooling test waits until it has seen new
values, so a drive makes each step a little longer. If you set **Storage update interval** to more than a few minutes, many
steps end before the drive has settled, and its results are less certain.

## Settings that change what a curve asks for

Offset, minimum, maximum, step up and step down all change the speed that a fan gets from its curve. During a test,
AcoustiCurve works on a copy of your config without them. The curves that it makes do not use an offset, minimum or maximum
either, and you are told if one of your own was left out.

## More from FanControl

- [FanControl's documentation](https://getfancontrol.com/docs/)
- [Nvidia 30% and 0 RPM](https://github.com/Rem0o/FanControl.Releases/wiki/Nvidia-30%25-and-0-RPM), in FanControl's wiki
