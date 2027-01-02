# How your fans are protected

During a sound test, the selected fans **stop for minutes at a time** while each one is tested from slow to fast. This
page explains how the PC is kept cool in the meantime and what happens if something goes wrong.

**In short:**

- Your FanControl config is never changed. The tests use a copy, and new curves are saved as a separate config.
- A test doesn't start if the PC is too hot or if there is no valid CPU temperature. During a test, FanControl speeds the
  fans up if a part gets too hot, even if AcoustiCurve has crashed.
- You can stop at any time. Your fan settings are restored when you stop, when the test ends and when you close the app.
  If the app crashes, the [safety helper](#the-safety-helper) restores them. If Windows restarts, they are restored after
  you sign in.
- Never select a pump. If your PC has water cooling, answer **Yes** on the Fans page and select the fans yourself.
- **To restore your fans yourself, open FanControl and load your own config.**

## What has been tested

These protections are tested with a simulated FanControl. Some were also tested on one real PC. The fan settings were
restored within seconds after pressing **Stop the test**, closing the window, ending the app in Task Manager, and ending
both the app and its helper and then reopening the app. In a separate check, FanControl sped a fan up on a simulated
high temperature after the program controlling that fan had been ended. Closing FanControl during a test has not been
tried with real fans. Full sound tests have only been run on that one PC, so stay at yours while a test runs.

**The cooling test has only run on one real PC so far.** There, version 0.1.2 confirmed quieter speeds under load, and in
an earlier version, the fan settings were also restored within seconds when the test was ended from outside. The new
curves held the limits through 25 minutes of full load, but nobody has used them every day yet.

The cooling test works differently from the sound test: the PC is under load, and no fan has to stop. Most of this page
applies to both tests. [The cooling test](#the-cooling-test) lists what is different.

## Before the test

- The test uses a **copy** of your FanControl config. Your own config is never modified.
- The app monitors the CPU, GPU, RAM and drive temperatures, plus any sensors your own curves use.
- If FanControl shows no drive temperature, the page asks you to pause large file copies and downloads.
- The test doesn't start without a valid CPU temperature, between 0 and 120 °C.
- Other parts may have no reading, such as a GPU in sleep mode. If it wakes up during the test and is too hot, the test
  stops. The cooling test [doesn't start](#the-cooling-test) if it can't measure a separate GPU.
- The test doesn't start if any of these temperatures is within 10 °C of its limit. In the cooling test, your own limits
  count if they are lower.
- A second small program, the [safety helper](#the-safety-helper), must be running and connected to FanControl. If it
  doesn't start, neither does the test.
- A pump can be connected to a header with any name, so the Fans page asks: "Does your PC have water cooling?" This is
  about the whole PC, not only the CPU. No fans are selected until you answer.
- **If you answer Yes**, nothing is selected and you choose the fans yourself. Anything with "pump" in its name is listed
  separately as a possible pump. The app has no other way to recognise one. When you continue an earlier test, only fans
  that you have selected again are tested.
- **If you answer No**, there is no pump to protect. All fans except GPU fans are selected, and a fan on a header with
  "pump" in its name is treated like any other. So only answer No if nothing in your PC is water-cooled.
- The app remembers your answer, and you can change it on the same page. It asks again when a new fan appears in
  FanControl, or when something has "pump" in its name that your No was not about.
- It also asks again if something with "pump" in its name gets another name, or shows an RPM for the first time since you
  answered No. **Answer the question again after you change your cooling**: the app can't notice a pump without an RPM
  signal on a header that your No was about.
- **New curves need the same answer.** If you change your answer, the app makes, saves and uses no new curve for a fan that
  could be a pump by its name, also from earlier results. Names with "CPU", "AIO", "water", "liquid" or "cooler" count too.
  After a Yes, select the fan on the Fans page if you are sure that it isn't a pump. If FanControl is already using such a
  curve, the Fans page and the Curves page say so and name the config to load instead.

## During the test

This part describes the sound test. In the copied config, each tested fan follows two rules, and the higher speed wins:

1. the speed set by the test;
2. an overheat protection curve, which starts 10 °C below the temperature limit and reaches full speed at the limit.

| Sensor | Limit |
| --- | --- |
| CPU | 90 °C |
| GPU | 85 °C. With an NVIDIA GPU, 5 °C below the maximum that its driver reports |
| GPU hot spot and memory, if one of your curves uses them | 100 °C |
| RAM | 70 °C |
| Drives | 55 °C. If FanControl shows that the drive is an SSD, 80 °C |
| Any other sensor your curves use | 80 °C |

**Hard disks** may get up to 60 °C, by the data sheets of their manufacturers. FanControl doesn't always show whether a
drive is a hard disk or an SSD. The app calls it an SSD if FanControl lists it as one or as NVMe, or if its name says
so. Every other drive has the limits of a hard disk, so some SATA SSDs have them too.

If the maximum temperature of a device is known and that maximum minus 5 °C is lower, the lower value is used. The
maximum comes from the device, from [a list in the
app](cooling-and-curves.md#if-the-maximum-of-your-cpu-or-gpu-is-not-known) or from you. The list and your own value can
only lower these limits in the sound test, never raise them. With several NVIDIA GPUs, each one has the maximum of its own
model. If the app can't tell for certain which one a sensor belongs to, the driver's values can only lower the limit.

**FanControl itself applies the overheat protection.** It keeps working if AcoustiCurve hangs, crashes or is closed. If
it speeds a fan up during a recording, the app cools the PC down and repeats that recording. If that doesn't help, the
test stops.

### Cooling breaks

The app cools the PC before that point. All selected fans run at full speed until temperatures stop dropping, for up
to 2 minutes:

- when the test starts;
- before the next fan, if the PC is warm or the 5 minutes below are almost up;
- when a monitored temperature gets within 5 °C of the point where the overheat protection starts, and is higher than
  after the last cooldown;
- after 5 minutes at the latest.

Then the test continues where it left off. If the PC still heats up too quickly, the other selected fans run at 25% for
the rest of the test instead of being stopped, and the results say so. If that isn't enough either, and two cooldowns in
a row each leave time for fewer than 3 speeds, the test stops and keeps the results of finished fans.

The test also has a time limit. When it takes more than twice as long as planned, the page tells you. At three times the
planned time, it stops and keeps the results of finished fans. If only one fan is selected, there are no other fans to
run at 25%, so this limit is what ends a test that keeps having to cool the PC.

### While you move the microphone

If the microphone barely picks up the fans, the test waits while you find a better position for it. The selected
fans run at full speed for up to 10 minutes and stop for about half a minute each time you check a position. All
protections on this page stay active, and you can still stop the test or close the window. If no better position is
found within 10 minutes, the test stops and your own config is restored. This time doesn't count towards the time limit
of the test.

**Check position** on the Microphone page is this first part of the sound test alone. Everything on this page applies to it
as well. If the position is good or usable, the check ends and your fan settings are restored. You can move the
microphone in the first seconds at full speed, which the PC needs for cooling anyway. If the sound keeps changing, or the
position isn't usable, the fans stay at full speed for longer while you move the microphone, for 10 minutes at most.

### If the PC sleeps or a reading stops

The app keeps Windows from going to sleep during a test. If the PC sleeps anyway, for example because a laptop is
closed, the test stops when it wakes up and tells you why.

The app also checks that FanControl keeps working. If FanControl's readings don't change for 10 seconds, its overheat
protection may have stopped too, so the test stops. The test also stops if a monitored temperature is missing for 10
seconds, because FanControl then ignores that part's protection. The only exception is a GPU that was cool and idle,
because Windows can switch it off.

A CPU temperature reading can also get stuck. An unchanged value is not an error in itself: many sensors report whole
degrees, and an idle PC can stay at the same value for minutes. The test stops if the reading has been exactly the same
for a minute even though the CPU has been working harder for 10 seconds: its power draw rose by 15 W, its load rose by
25 percentage points, or another CPU temperature rose by 5 °C. If the reading gets stuck and nothing else changes, the
app can't detect it.

### Fans you didn't select

Fans you didn't select keep following your own curves and never run slower than those curves ask for. To avoid constant
speed changes, each one also stays at the highest speed its curve has set since the test began. This is done in the
copied config too. The app doesn't change anything about fans without a curve, manually controlled fans and fans whose
curve is set in RPM. Unless you have said that your PC has no water cooling, it also leaves fans with "pump" in their name
alone.

**A fan or pump can be set to follow another fan** in FanControl, for example with a Sync curve. If it followed a
selected fan, it would stop as well. The app therefore never lets it run slower than it did when the test began, even if
"pump" is in its name. It still speeds up together with the selected fan, and the results mention it. If FanControl
doesn't show its speed, or the app can't work out what it follows, the test doesn't start and tells you what to change.

**Two fans can also be linked without FanControl knowing**, for example when they share a header. The app therefore
monitors every speed sensor in FanControl, even ones that aren't paired with a fan. If a fan you didn't select was
running before the test and is stopped for 10 seconds, what happens depends on its name:

- **It could be a pump**, because its name contains "pump", "CPU", "AIO", "water", "liquid" or "cooler": the test stops.
  If you have said that your PC has no water cooling, these names don't matter, and the next point applies to all fans.
- **Any other fan** may have stopped by itself, because some motherboards stop fans when the PC is cool. All selected
  fans then run at full speed. If the fan starts again together with them, it is linked and the test stops. If not, the
  test continues without monitoring it, and the results mention it.

**In two cases the app can't tell whether a second fan is linked**, so the test continues and the results mention it.
The first is a speed sensor that always shows the same RPM as a selected fan, because some motherboards list one fan
twice. The second is a selected fan that isn't paired with its speed sensor in FanControl: the app then assumes that a
sensor that speeds up with it belongs to it. If your PC has water cooling, pair all fans in FanControl first.

If a fan is stopped by its own curve, the app leaves it alone, unless it could be a pump. None of this works for fans
without an RPM reading. GPU fans are not checked, because the GPU stops them by itself.

## The cooling test

The cooling test heats the PC on purpose, to measure how much each fan cools. You set a temperature limit for the CPU,
GPU, RAM and drives. The highest you can set for a CPU or GPU is 5 °C below its maximum temperature, and never above
97 °C. For RAM and SSDs, and if the maximum isn't known, it is 5 °C below the limits in the table above. For other
drives it is 55 °C, and 50 °C until you change it.

**A part may get as warm as its limit, so everything that protects it is above the limit and below the maximum.** The
overheat protection of the test runs all fans in the test at 100% at 3 °C above your limit. With the highest limit
that you can set, that is 2 °C below the maximum of a CPU or GPU, and the test config never puts it higher than that.
If the maximum isn't known, it is never higher than in the table above.

**An AI assistant can't raise a limit.** It can ask for a test with lower limits than those in the window, and they count
for that test only, even if you continue it after you restart the app. Only you can raise them. It can't choose between
low, medium and high limits, and it can't enter a maximum temperature.

### How slow the fans get

All fans in the test start at 100%. Then they run at 80% and at 60% together, but only as
long as every part has enough room below its limit to slow one more fan down. From there, one at a time runs slower:
at 30 to 40% in the Quick test, at 25% and at 38 to 50% in the Full test. If there is no room to slow all fans down,
or a part is less than 1 °C below its limit with all fans at 100%, the others stay at 100%. At the end, the app tries
the calculated speeds of all fans together. No fan in the test is set below 25%, or below the slowest speed at which
the sound test found it spinning. Fans that aren't in the test follow your own curves. A fan or pump that follows a
tested fan never runs slower than it did when the test began.

### When a part gets hot

This happens, from the first step to the last:

1. **From 1 °C above a limit**, FanControl speeds up all fans in the test, up to 100% at 3 °C above it. This overheat
   protection is part of the test config, so it also works without AcoustiCurve. It starts later than in the sound
   test, because it would otherwise speed the fans up while a part is at its limit.
2. **At 1.5 °C above a limit**, the app sets all fans in the test to 100% and skips the speed that was too slow. The
   average of 10 seconds has to be that high, because the readings of a CPU jump. At 4 °C above the limit, two new
   readings in a row are enough. One isn't, because a CPU at its limit can show 4 °C more for a moment. FanControl's
   overheat protection already runs all fans in the test at 100% by then. For a sensor that FanControl reads only now
   and then, such as a drive once a minute, the first one is enough, unless it jumped by 10 °C or more. The fans stay
   at 100% until every part is 1.5 °C below its limit, for 10 minutes at most. If 100% can't cool a part that far, the
   app waits until it stops getting cooler. If a part is always that close to its limit, it is enough that it gets as
   cool as it was with all fans at the speed they share.
3. **If a part stays that hot although all fans run at 100%**, or keeps heating up, the test stops.

### When the load is too much for your PC

**Each load starts with all fans at 100%.** If a part then gets above its limit, there is no room to slow a fan down.
The app then lowers the load on that part until every part stays cool enough: the GPU and RAM loads to 70%, then 50%,
then 35%, and the CPU load to 50%. If half the CPU load is still too much, the test runs without one, because a CPU
with less to do doesn't always get cooler. RAM can go without a load of its own, because the CPU and the GPU warm it
too. If a part still gets too hot, the app lowers the other loads one at a time and measures which of them heats that
part. Then the PC cools down once, and the test starts again with the load it found. If nothing is left to lower, it
leaves this load out. When the calculated speeds are tried, the load is as high as it was in the test.

**With only a few busy cores**, a CPU can get hotter than with all of them, as each busy core then gets more power. So
the CPU load also runs on half and on a quarter of the cores, for 70 seconds each, with all fans at 100%. If that is
hotter, it runs once more at the speed that all fans share, and once at the calculated speeds. All limits and the
overheat protection apply as in every other step. A single core heats up within seconds, so in the first 10 seconds
one reading 3 °C above the limit is enough. The load then ends at once, and all fans run at 100% until the PC has
cooled down. A core that heats up very quickly can still get a few degrees hotter for a second or two. At its maximum,
a CPU protects itself by running slower. If the CPU gets there with all fans at 100%, the test goes on without this
load.

### How the load ends

**The load always stops first.** When the test ends, for whatever reason, the app ends the load and then restores your
fan settings. The load runs in separate programs, and they also end by themselves. The CPU and RAM loads have a low
priority, so Windows and your own programs come first. Only the load on a few cores has a normal one, or Windows could
move it to slow cores. The loads end:

- as soon as AcoustiCurve is closed, crashes or is ended in Task Manager;
- when AcoustiCurve hasn't responded for a minute. This is also when the safety helper restores your settings;
- when your own config is in use again;
- after a set time, in any case.

If the app can't end a load, the page tells you to restart the PC.

### When the test doesn't start, or stops

The test doesn't start, or stops:

- if FanControl shows no valid CPU temperature.
- if your PC has a separate GPU that the test can't measure under load. This is the case if FanControl doesn't list its
  temperature, if it shows no value even after the app has woken the GPU up, or if the GPU load doesn't run. The app
  tries that load for 10 to 20 seconds at the start, at about a third of the full load and with your own fan settings. The
  temperature of a GPU that is part of the CPU doesn't count, but some older AMD models can't be told apart by name.
  If the app can't find out whether your PC has a separate GPU, and you haven't answered that it has none, the same
  applies. The sound test still works in all these cases, because it doesn't heat the GPU.
- if you [selected a sensor for your GPU temperature](fancontrol-settings.md#if-another-program-reads-your-gpu) and it
  doesn't get at least 3 °C warmer during that short load.
- if a part gets above its limit even with the lowest load that the test tries and all fans at 100%, and the test then
  has no load left that heats a separate GPU.
- if Windows can't be set to [restore your settings after a restart](#after-a-restart-or-if-fancontrol-was-closed). The
  sound test starts anyway and tells you, but this test takes much longer.
- if a laptop runs on battery when you want to start.
- if a load has run for two minutes with all fans at 100% and the part it should heat hasn't warmed up. The reading may
  then be wrong, and couldn't protect your PC. The app checks this before it slows a fan down under that load.
- if FanControl doesn't answer for 10 seconds, or a part with a limit shows no temperature for that long. A GPU in sleep
  mode is an exception, but not while the test puts it under load.
- if the PC was asleep or frozen for more than 30 seconds.

**If both AcoustiCurve and its helper are ended**, the load ends too. Your fans stay at the last speeds of the test, or
at the calculated speeds. The overheat protection stays active. Open AcoustiCurve again to restore your settings.

**While normal use is recorded**, which is optional, your fans are on your own config and the app only reads
temperatures.

### New curves

**New curves** are only offered for saving after their speeds were tried together, with the load on all cores, and no
part settled above its limit, with half a degree allowed for the measurement. With only a few busy cores, the CPU can
still get above it: the curves then speed the fans up, to 100% at 3 °C above the limit. If your PC has a separate GPU,
they also need a test in which the GPU was under load and got warmer. At 3 °C above the limit of a part, every fan that
may cool it runs at 100%. If that isn't enough, for example because a fan has broken, every fan with a new curve does at
5 °C above it, which is no more than the maximum of the part if that is known. For a CPU or GPU, this second step looks
at an average of about a minute. Your own config isn't changed, and you can load it again in FanControl at any time. The
new curves don't include the overheat protection of the test, and nothing monitors your PC after you have switched:
FanControl follows the curves, as it does with your own.

**Leave the GPU source in FanControl on after you switch.** If FanControl no longer shows your GPU's temperature, the new
curves may not react when it gets hot. What FanControl does with such a curve hasn't been tested. If another program
supplies the GPU temperature, keep that program running.

## How your fan settings are restored

Many fans need more power to start than to keep spinning. If your config were loaded while a fan is stopped, that fan
might not start again. So your settings are always restored in four steps, no matter how the test ends and whether
AcoustiCurve or the safety helper does it:

1. All selected fans are set to full speed for up to 3 seconds. This is also saved in the test config, so if FanControl
   isn't responding and you restart it, the fans start at full speed.
2. Your own config is loaded.
3. The app checks the RPM for 10 seconds. If a fan should be spinning but isn't, it is set to full speed and your config
   is loaded once more. If it still doesn't spin, the app tells you which fan it is. Briefly set that fan to 100% in
   FanControl to start it.
4. The app checks which config FanControl will start with next time, and corrects it if needed. FanControl saves that in a
   file when it loads a config, but skips it if another program, such as a virus scanner, has the file open at that
   moment. To make FanControl save it again, the app loads a copy of your config and then your own again. The curves are
   the same in both.

**How the app knows whether a fan should be spinning.** It compares the speed that FanControl sets with what is known
about the fan:

- At 0%, or below the stop speed from FanControl's calibration, the fan is supposed to be stopped.
- At or above its calibrated stop speed, it should spin. Without a calibration, it should spin at the speed it was
  running at before the test, or at 60%, whichever is lower.
- If a fan was never calibrated and FanControl now sets it to a lower speed than before the test, that speed may be too
  slow for it. The app tells you the speed and suggests a calibration.
- If FanControl doesn't control the fan, the motherboard or the GPU decides when it runs. The app tells you that it is
  stopped, so you can check it when the PC is warm.

If FanControl shows no RPM for a fan, the app can't check whether it is spinning and asks you to look.

## What happens if the test ends

| What happens | What your fans do |
| --- | --- |
| The test finishes | They run at full speed briefly, then your own config is restored. |
| You press **Stop the test** | The same. It takes about 15 seconds, and there is no confirmation prompt. |
| You close the window | The same. The window closes once your settings are restored. If a fan doesn't spin, the window tells you which one first. If FanControl isn't responding, the window stays open and tells you what to do. Close it again to leave the rest to the safety helper. |
| The microphone is unplugged, or can't pick up the fans | The sound test stops and your own config is restored. |
| You load another config in FanControl | The test stops, and FanControl stays on the config you loaded. The app checks that your fans are spinning and tells you if one isn't. |
| AcoustiCurve crashes | The safety helper detects it within a few seconds and restores your settings. If a fan doesn't spin afterwards, AcoustiCurve tries again and tells you when you next open it. |
| You end AcoustiCurve in Task Manager | Windows first asks the window to close, and the app immediately sets your fans to full speed. If the app is ended before your config is loaded, the safety helper does the rest. |
| Only the safety helper is ended | AcoustiCurve restarts it and the test continues. If it can't be restarted, the test stops and your own config is restored. |
| Both are ended | Your fans stay on the test config, with overheat protection. Most of the tested fans are then **stopped**. Open AcoustiCurve again; see below. |
| AcoustiCurve hangs | After a minute without a response, the safety helper restores your settings. |
| FanControl hangs | The app immediately warns you that your fans may be stopped. It keeps trying to restore your settings as long as its window is open. The safety helper keeps trying for 10 minutes. |
| FanControl is closed or crashes | The same. Without FanControl, AcoustiCurve can't control your fans, and most of the tested fans may be **stopped**. Start FanControl immediately. The fans start at full speed, and the app restores your settings within seconds and tells you. |
| Windows restarts, or the power goes out | After you sign in, AcoustiCurve restores your settings automatically. See below. |

## The safety helper

During a test, Task Manager shows a second program under **Background processes**: **internal-safety-helper**. It
has no window and only watches the app. If AcoustiCurve crashes or hangs, the helper loads your own config in FanControl
and then closes. It also closes when a test is over.

Only one of the two programs restores the settings at a time. The other one waits and takes over if the first one closes
or hangs. The test config is only deleted once FanControl has stopped using it.

Don't close it during a test. It is a separate program so that **End task** on AcoustiCurve doesn't end it as well.

If it can't be started as a separate program, it runs as part of AcoustiCurve, and **End task** may then end both. The
log `acousticurve.log` then contains: "The safety helper runs as a part of the app".

**If both have been closed**, most of the tested fans are stopped. Open AcoustiCurve again immediately. It restores your
settings as soon as it is connected to FanControl. You can also load your own config in FanControl, or sign out of
Windows and back in. Until then, the overheat protection in the test config still speeds the fans up if a part gets too
hot.

## After a restart, or if FanControl was closed

FanControl may start with the test config. If AcoustiCurve or its helper is still running, the tested fans then run at
full speed until your own config is loaded. If both have been closed, the fans stay at the last speed set by the test,
which means most of them are stopped. The overheat protection is part of that config, so FanControl still speeds them up
if a part gets too hot.

After a Windows restart, AcoustiCurve starts automatically in the background when you sign in. It immediately sets the
tested fans to full speed in the test config. Half a minute later it starts looking for FanControl, for up to 10
minutes, and loads your own config. This only works if FanControl is started as well.

If only FanControl was closed and the AcoustiCurve window is still open, just start FanControl. If your settings aren't
restored after that, do one of these:

- **Start AcoustiCurve.** It restores your settings as soon as it is connected to FanControl.
- **Load your own config in FanControl.** The names of test configs start with `acousticurve-test`.

Don't delete the AcoustiCurve folder before that, because it contains the test config.

## If you let an AI assistant connect

[AI assistants](mcp.md) can only connect while you allow it in Settings. They can't set a fan speed, change the
protections on this page, raise a temperature limit, or answer the question about water cooling. Starting a test, saving
curves and switching to them always need a press of a button in the window, which shows the fans and limits first. An
assistant can only ask for a test of a fan that may be a pump if you have selected that fan yourself.

An assistant can stop a test without asking. That is the same as pressing **Stop the test**.

## If you record your sensors

The [sensor recording](sensor-recording.md) only reads. It never changes a fan speed, and if it can't write its file, a
test goes on as before.

## The Windows startup entry

To start after a restart, AcoustiCurve adds one entry to the programs that Windows starts when you sign in. It is called
**AcoustiCurve restore**. It is added just before a test takes control of your fans and removed as soon as your settings
are restored. It only affects your own user account and doesn't need administrator rights.

You normally never see it. It stays if a test couldn't restore your settings, and is removed once they are restored. If
you deleted the AcoustiCurve folder before that, the entry does nothing. To remove it manually, first make sure your
fans are using your own config, then run this in Windows Terminal or Command Prompt:

```text
reg delete HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v "AcoustiCurve restore" /f
```

During a test, AcoustiCurve also keeps the path of your own config in the registry, under `HKCU\Software\AcoustiCurve`. It
knows which config to load even if its folder was copied or changed since. This is removed together with the entry above.
If you deleted the AcoustiCurve folder before that, you can remove it with:

```text
reg delete HKCU\Software\AcoustiCurve /f
```

Windows limits the length of the startup entries. If the path of your AcoustiCurve folder is too long, the entry can't be
created, and the results page tells you to open AcoustiCurve yourself after a restart.

## What it doesn't protect against

- **A few busy cores right after a long full load.** With only a few busy cores, a CPU can get far above its limit for a
  short time, even with all fans at 100%. The cooler is still hot then, and fans can't cool it quickly enough. CPUs slow
  themselves down at their maximum temperature. If you want more distance to it, set a lower limit.
- **Unsaved changes in FanControl** are lost when the test starts. Save them first.
- **A pump that you select, or a wrong answer about water cooling.** If you answer No although there is a pump, the app
  treats it as a fan and stops it for minutes at a time.
- **Parts that aren't monitored.** The app monitors the CPU, GPU, RAM, drives and the sensors your own curves use, as
  long as FanControl shows them. By default, FanControl only reads drives once a minute. The cooling test also protects
  every motherboard sensor that has a limit. The voltage regulators (VRM) and the chipset of an Intel board have one from
  the start, if their sensors have names that say so. You can set one for any other motherboard sensor. Without a limit,
  such a sensor is only measured. Many of these sensors show wrong values, so the app watches them itself, once a second,
  and FanControl doesn't, unless your own curves use them. If a value jumps, the app waits up to 10 seconds before it
  counts. If the sensor can't be right, the test ignores its limit and tells you. The sound test doesn't monitor
  motherboard sensors, unless your own curves use them.
- **Other programs that control the same fans.** Close your motherboard's fan software before you test.
