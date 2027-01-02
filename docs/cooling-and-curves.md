# Cooling test and new curves

The sound test finds the speeds at which your fans hum. The cooling test measures how much each fan cools. From both
results, AcoustiCurve calculates new fan curves: as quiet as your temperature limits allow, and without the speeds that
hum. It saves them as a new FanControl config, next to your own.

1. [Choose a test](#choose-a-test) and [set the temperature limits](#set-the-temperature-limits).
2. [The test runs](#what-happens-in-the-test), which takes longer than an hour.
3. [Read the result](#read-the-result), then [create the curves](#create-the-curves).
4. [Save them and switch to them](#save-switch-and-go-back). You can go back to your own config at any time.

**So far, the cooling test has run on one real PC, and nobody has used the new curves every day yet.** Stay at your PC
during the test, and keep an eye on the temperatures for the first days with new curves. On that PC:

- Version 0.1.2 checked the new speeds under load and confirmed quieter ones after two rounds, which took 56 minutes. By
  calculation, they are about 11 dB quieter than all fans at 100%.
- The new curves then ran in FanControl for 48 minutes. No part got above its limit in 25 minutes of full load, and about
  5 minutes later the fans were quiet again.
- A heavy load on only a few cores was tried with an earlier version of these curves, and got that CPU above its limit of
  90 °C.

Everything else was tested with simulated PCs and a simulated FanControl.

## Before you start

1. **Finish the sound test.** Only selected fans with a finished sound test are in the cooling test.
2. **Save your config in FanControl.** Unsaved changes are lost when the test starts.
3. **Have FanControl read your GPU**, if your PC has a separate one. Without its temperature, or if the app can't put it
   under load, there is no cooling test and there are no new curves: nobody could tell which fans the GPU needs in a
   game. The page then shows [what to do](fancontrol-settings.md#gpus), and **Check again** looks for the GPU again. The
   sound test still works. If another program or a plugin reads your GPU, you can
   [select its sensor](fancontrol-settings.md#if-another-program-reads-your-gpu) instead.
4. **Save your work and close all programs.** The PC runs under heavy load. Other programs change that load, which makes
   the results less reliable.
5. **Connect the charger** of a laptop. The test doesn't start on battery.
6. **Let the PC cool down.** The test only starts if every part is at least 10 °C below its limit.

Under load, your PC gets hot and loud. Leave it alone until the test is over. The app keeps Windows from going to sleep.

## Choose a test

| | What it does |
| --- | --- |
| **Quick** (recommended) | Loads the CPU, GPU and RAM together, and measures each fan at one slow speed, 30 or 40%. |
| **Full** | Loads the CPU, the GPU, and then everything together. Measures each fan at two slow speeds: 25%, and 38 or 50%. It shows more exactly which part needs which fan. |

The lower of two values applies while all other fans run at 60%. See [what happens in the
test](#what-happens-in-the-test).

No fan runs slower in the test than the sound test found it spinning. If that is at 45%, it runs at 45% instead of 40%.
If a part gets too warm with a fan at its slow speed, the test also tries that fan halfway to the speed of the others.

How long it takes depends on the number of fans and on how quickly your PC reaches a steady temperature. The page shows
a range for each test before you start, and the time left while it runs. For six fans, that is about 2 to 3 hours for
Quick. Full takes most of a day. The time left goes up if your PC takes longer than expected. If nobody can tell how much
is left, the page says so.

**Record normal use first** is optional. For 30 minutes you use your PC as usual, with your fans on your own settings.
The app records how much the temperatures go up and down, so that the new curves fit your normal use better. They can
ignore short spikes of the CPU and GPU without it too. Press **Start the test now** to end this part early.

## Set the temperature limits

**Under full load, parts can get as warm as their limits. Above a limit, the fans that cool this part speed up to
100%. If that is not enough, all fans do.** The limits are the
only setting for the new curves. If you want cooler parts, set lower limits. If you want quieter fans, set higher ones.

**How warm may your PC get?** suggests limits for the CPU and the GPU, measured from the maximum temperature of your own
parts:

| | Limit of the CPU and GPU | With a CPU maximum of 95 °C and a GPU maximum of 93 °C |
| --- | --- | --- |
| **Low limits** | 15 °C below the maximum. Cooler parts, faster fans | 80 °C and 78 °C |
| **Medium limits** (recommended) | 10 °C below the maximum | 85 °C and 83 °C |
| **High limits** | 5 °C below the maximum. Warmer parts allow slower, quieter fans | 90 °C and 88 °C |

![The question How warm may your PC get, with the cards Low limits, Medium limits and High limits. Medium limits is recommended and selected.](pictures/cooling-levels-light.webp)

RAM starts at 65 °C, SSDs at 70 °C and other drives at 50 °C with all three, or lower if a drive reports that it can
stand less. "Drive" stands for hard disks, and for drives that FanControl doesn't show as an SSD. Hard disks may get up
to 60 °C, so the highest limit for these drives is 55 °C.

**Sensors of your motherboard** have their own list. Only parts whose maximum is published start with a limit: the
voltage regulators (VRM) and, on boards for Intel CPUs, the chipset, both 90 °C. Both are usually far below that, and
then make no fan faster. AMD publishes no maximum for its chipsets. For every other sensor, press **Set a limit** if you
know what it measures. **Remove the limit** is for a sensor that shows a wrong value. A sensor without a limit is measured
too, but no fan speeds up for it. The board's own reading of the CPU isn't listed, because the CPU reports its temperature
itself. If a sensor turns out to be wrong during the test, the test ignores its limit and the results say so, as in "VRM
MOS shows values that cannot be right, so the test ignored its limit."

You can also change the limit of a single part. The highest you can set for a CPU or GPU is 5 °C below its maximum. The
choice then shows what you changed. If you choose again, the limits of the CPU and GPU follow the new choice, and those
of RAM and drives stay as they are. The app remembers your limits for the next test.

**After a test**, **Change the limits** keeps what was measured of each fan. Only the new speeds are calculated and tried
again. You can create curves again after that.

**A saved test continues with its own limits** if they are lower than yours, for example because an AI assistant asked for
them. The page shows them before you continue. To raise them, press **Change the limits**.

### If the maximum of your CPU or GPU is not known

The app looks for the maximum in this order:

1. **What the hardware reports**: Intel CPUs, NVIDIA GPUs through their driver, and a few others.
2. **A list in the app**, with values from the websites of AMD and NVIDIA. It contains desktop Ryzen CPUs and most GeForce
   cards from the GTX 16 to the RTX 50 series. It leaves out names that a laptop GPU has as well, such as GeForce RTX 2060.
   It has no Radeon cards, because we found no value from AMD for their GPU temperature.
3. **What you enter.** If neither knows your part, the page says so. **Open AMD's page**, or that of another
   manufacturer, opens their website in your browser. AcoustiCurve doesn't look up the value online itself. Search there for
   your exact model, then enter its maximum temperature in °C. For a CPU that can be 50 to 100 °C, and for a GPU 70 to 95 °C.

If both the hardware and the list have a value, the lower one counts. If the app can't tell for certain which NVIDIA card a
sensor belongs to, the lowest value of the possible cards can only lower a limit, never raise it.

The app keeps what you entered for this CPU or GPU, and asks again if FanControl shows another one. **If you
[selected a sensor](fancontrol-settings.md#if-another-program-reads-your-gpu) of another program for your GPU, check the
maximum yourself after you change the GPU.** Such a sensor doesn't tell which GPU it shows. The app then only notices a
new GPU if FanControl or the NVIDIA driver lists it.

For a GPU, don't enter the maximum of the hot spot or junction. That sensor is hotter than the GPU temperature, so the
limit would be too high.

If you don't find a value, leave it empty. Without a maximum, the limits are at most 85 °C for the CPU and 80 °C for the
GPU, and **High limits** is the same as **Medium limits** for that part.

Parts without a temperature in FanControl have no row, and neither the test nor the curves can protect them. Without a
CPU temperature, the test doesn't start. If your PC has a separate GPU, the test doesn't start without its temperature
either. If only the source for your RAM or drives is turned off in FanControl, the page recommends turning it on.

## What happens in the test

1. The PC cools down with all fans in the test at 100%. Then the load starts, and the app waits until the temperatures
   settle.
   The CPU load then also runs on only half and on a quarter of the cores, for a minute each. Many games keep only a few
   cores busy, and on some CPUs these get hotter than all cores do together. If yours does, the test repeats that after
   step 4 and at the end of step 5.
2. All fans run slower together: at 80%, then at 60%. Fans at 100% can make up for one that runs slower, so its step
   would show little. If that leaves a part no room below its limit for the next steps, the fans go back to 80% or
   100%. If a part is less than 1 °C below its limit even with all fans at 100%, they stay there.
3. One fan at a time runs slower than the others, which stay at that speed. What gets warmer is what this fan cools.
4. All fans run at the speed of step 2 once more, to see whether anything else has changed. If the power draw did, all
   fans also run at 100% once more.
5. The app calculates new speeds and **tries them together** under the same load. If a part gets warmer than its limit,
   it calculates faster speeds and tries again.
6. Your fan settings are restored.

![The temperatures while the cooling test runs. CPU and GPU get warmer under load, and the CPU again when its cooler runs slower. A dashed line marks the limit of the CPU.](pictures/cooling-temperatures-light.webp)

If a part gets above its limit at a slower speed, all fans go to 100% until every part has cooled down enough, which
can take up to 10 minutes. The test skips that speed and continues. If a part gets above its limit even with all fans
at 100%, the test puts less load on that part, or none on the CPU if half a load doesn't help. The results say how
much. [How your fans are protected](safety.md#the-cooling-test) explains the rest.

## Stop and continue

**Stop the test** ends the load and restores your fan settings. Closing the window does the same. Finished steps are
kept. **Continue the test** measures what is missing, also on another day. It first measures all fans at 100% again,
because the room may be warmer or cooler than before.

**Checking the new speeds again**, also with other limits, begins a new file, and the earlier result stays as it is. If
you stop such a check before its first round is over, your earlier result also stays on the page, and **Back to your curves**
leads back to its curves. If their speeds were never confirmed, **Check them now** is still there.

You can't continue if the fans or temperatures in FanControl have changed in the meantime. The page then tells you what
is different, and you start a new test.

## Read the result

The title sums it up, such as "3 of your 4 fans make a difference". Each fan then has a line:

![The list What each fan cools. CPU cooler: CPU 7 °C warmer at 40% than at 80%. The other three fans each have a line like it.](pictures/cooling-fans-light.webp)

- **"GPU 5 °C and RAM 2 °C warmer at 30% than at 60%."** All other fans ran at 60%. When this one went from 60% to 30%,
  these parts got that much warmer.
- **"GPU 5 °C warmer at 40%."** The same, with all other fans at 100%. The test does this if there is no room to slow
  all fans down together.
- **"CPU 4 °C warmer at 60% than at 100%."** This fan can't run much slower than 60%, so it was measured at 100% while
  the others stayed at 60%.
- **"No part more than 1 °C warmer at 30% than at 60%."** On its own, this fan makes little difference. Several such
  fans together can still matter.
- **"CPU got above its limit at 30%, with the other fans at 60%."** This speed was skipped.
- **"Motherboard: VRM 5 °C and System #1 4 °C warmer at 40%."** These sensors belong to your motherboard, and have the
  names that FanControl shows. They count from 2 °C on, because most of them only show whole degrees. A sensor that never
  changes, or jumps by many degrees within a second, is left out: many boards list one that nothing is connected to.

**"Your PC was about 3 °C warmer at the end of the test than at the start, with the same fan speeds. The results allow for
that."** Drives, RAM and the motherboard take long to warm up, and the room can get warmer too. This is normal, and you
don't need to do anything.

**"With only 4 busy cores, as in many games, your CPU gets 5 °C hotter than with all cores busy."** Each busy core gets
more power if the others have nothing to do. If the page adds that the new curves take that into account, their speeds
were tried like this too. If it says that they are only confirmed for all cores, your fans run faster when a few cores get
the CPU above its limit.

**"With only 4 busy cores, your CPU reaches 84 °C even with all fans at 100%."** Faster fans can't prevent that,
because the heat can't leave these few cores quickly enough. The curves are made for the load on all cores, so your PC
stays quiet when it can. In a game that gets the CPU this hot, your fans can run at 100%. Many games don't. If that is
too loud, choose a higher limit for the CPU under **Change the limits**, if yours isn't the highest yet.

**"With only 4 busy cores, your CPU got to 86 °C with all fans at 100%."** The test stopped this load there, and your
limit is higher now. **Check the new speeds** only tries them with all cores busy, so nobody knows how hot a few busy
cores get your CPU. You can use the new curves: they run your fans faster if the CPU gets above its limit. To find out,
start a new test.

If none of these three is there, a few cores don't get your CPU hotter, or the result is from a test without this step.

**"The new speeds were tried together under load."** You can save new curves. **How hot your PC got with the new speeds**
shows each part with its limit.

![How hot the PC got with the new speeds: CPU 78 °C with a limit of 85 °C, GPU 74 °C with a limit of 80 °C, and RAM 53 °C with a limit of 65 °C.](pictures/cooling-heat-light.webp)

**"Under the load of this test, all fans have to run at 100%."** This was tried too, and you can save new curves. The
text names the parts that got above their limits with slower fans. With less load, the curves run your fans slower.

**"The new speeds are 100% for all fans."** An earlier version made this test, and slower fans may be enough. Press
**Check the new speeds**. Nothing else is measured again.

**"These speeds keep every part some degrees below its limit."** An earlier version made this test. It chose faster fans
than your limits need. You can use its curves, or press **Check the new speeds** to find slower ones. Nothing else is
measured again.

**"The new speeds have not been tried together yet."** The test ended before that. Press **Check the new speeds**.
Nothing else is measured again.

**"The limit of your GPU was too high in this test."** The maximum of the part is lower than the app knew during the test,
for example because you have corrected it. There are no curves from this result until you press **Check the new speeds**,
which tries them again with a lower limit. If FanControl is already using these curves, the Curves page says so, and how
to go back to your own config.

**"AcoustiCurve does not know the maximum temperature of your GPU any more."** High limits need a known maximum. You removed
the one that you had entered, or the GPU's driver doesn't report it any more. Enter it again, or check the new speeds with
a lower limit. Versions 0.1.2 and older could say this of a CPU by mistake while their own curves were in use.

**"The new speeds are not confirmed ..."** The part named there got above its limit with all speeds that were
tried. If its limit can still be raised, and the part allows it, press **Change the limits**. The steps that were
measured are kept, and only the new speeds are calculated and tried again. If the limit is already the highest that you
can set, the page also shows how hot the part got with all fans at 100%. If that is close to the limit, no curve can
keep it much cooler. Clean the dust filters and coolers, check that the coolers are mounted firmly, and test in a cooler
room. **Check again** repeats only the check. After you have changed anything inside the PC, start a new test instead.

## Create the curves

**Create curves** leads to the Curves page. **Your limits and what to expect under load** lists every part with its limit
and the temperature that the app expects under the load of the test, and how much quieter all fans together are then than
at full speed. The loudness is calculated from the sound test. "Not known" means that the test didn't heat or measure the
part, so there is nothing to calculate from. The fans still speed up as it gets warmer, and run at 100% from 3 °C above
its limit. If FanControl showed no temperature for your RAM or drives, the page says that the curves can't take them
into account.

![Your limits and what to expect under load: about 85 °C for the CPU, 78 °C for the GPU and 55 °C for the RAM, each with its limit. The SSD is not known, as the test did not heat it.](pictures/curves-expected-light.webp)

**To make your PC cooler or quieter, press Change the limits.** What was measured of each fan stays. Only the new speeds
are calculated and tried together again.

Each fan has a chart with its new curve, your current curve in grey, and the speeds that the new one skips. The
sentence above it says which parts the fan follows, and over how many seconds the curve averages the temperature of
the CPU or GPU.

![The charts of four fans, each with the new curve and the current one. The new curve of the rear exhaust fan jumps from 40 to 60%, so that it skips the speeds at which the fan hums.](pictures/curves-charts-light.webp)

**A fan speeds up only for the parts that it cools**, and only as far as each of them needs it. If only your CPU is hot, a
fan that cools your RAM and not your CPU stays quiet. If a fan only cooled sensors of your motherboard that have no limit,
its text says so. To make it speed up for one of them, set a limit and check the new speeds. From 3 °C above
a limit, every fan that may cool this part runs at 100%. If that is not enough, because a fan is broken or a load is new,
all fans do from 5 °C above it. For a CPU or GPU, that second step looks at the average of a minute, so that a jump of a
few seconds doesn't make every fan loud. A fan that cooled nothing in the test stays quiet until then.

**After a load, the fans get quiet step by step.** RAM and drives take many minutes to cool down. A fan that runs for them
slows down each time they are 5 °C cooler, or 10 °C for sensors of your motherboard.

**Fewer fans that pulse together.** Two fans with almost the same tone sound like one that swells and fades. At the
speeds that your fans have while your PC is cool, and at those that they need under load, the app looks for a way out: one
of them then runs a little faster, and its sentence says so, as in "Runs at 45% instead of 40% under load, because it
would pulse with Exhaust". "May pulse" means that this was calculated from the sound of each fan and not heard. All fans
together get at most 3 dB louder for this, or 1 dB if it was only calculated, and no fan is sent to a speed at which it
hums. If that is not enough, the speeds stay and the page tells you. At the speeds in between, two fans can still pulse. A
fan without a new curve only counts if it runs at a constant speed.

**An average keeps your fans calm**, but they also react a little later. When a heavy load comes in repeated bursts, the
CPU can be slightly above its limit for a little longer than without it. If FanControl loses the sensor, your fans keep
their speed for as many seconds as the average covers before FanControl notices. There is no average for a part that the
test could not put under its full load, that gets close to its limit even with all fans at 100%, or that draws
more power for a while when a load starts.

**"No curves from this test"** means that the test didn't measure a separate GPU under load, or that it is from an
earlier version, which didn't ask for one. Run a new cooling test.

You can't edit curves here. Save them, then change them in FanControl.

## Save, switch and go back

1. **Save as a new config** creates a new config, such as "AcoustiCurve quiet (29 December)", in the folder of the
   config that FanControl is using. Your own config isn't changed. You can only save curves after their speeds were
   tried together.
2. **Switch to it now** loads the new config in FanControl. Unsaved changes in FanControl are lost.
3. **To go back**, load your own config in FanControl. The page shows its name.

**Curves that you saved earlier** are on the page **Saved results**. Select them, then press **Use these curves**. **Go back
to your own config** is on the same page while FanControl is using curves from AcoustiCurve.

You can save curves after a new test or with other limits while FanControl is using a config from AcoustiCurve. The
new ones are then made for the config that you had before, and leave out changes that you have made to the one in use.
The page still shows the name of your own config, also after AcoustiCurve was closed. If the app doesn't know which one
it was, because the `data` folder is new or your own config is gone, the page says so. The new curves are then made for
the config in use.

**The new config starts fresh.** It replaces your old curves and sensors. Only what is still needed stays: the curve of a
running fan that didn't get a new one, such as a pump, and sensors that this curve or the new ones read. A fan that is turned
off in FanControl loses its old curve, and stays off. The page says how many curves and sensors were left out. Your own
config isn't changed and still has all of them. If it has something that AcoustiCurve doesn't know, such as a new kind of
curve, all of your curves and sensors stay.

**In FanControl you see one new curve for each fan**, or one for several fans that need exactly the same. It is made of
several curves and sensors. Sensors of one part, such as the cores of your CPU, often share a curve, which then
follows the hottest of them. All of these are hidden. To see them, turn on **Show hidden cards** in FanControl. You can show
or hide any card. That doesn't change how the fans run.

FanControl runs the curves by itself, so AcoustiCurve doesn't have to be open. **Keep the GPU source turned on in
FanControl.** Without it, your fans may not speed up when the GPU gets hot.

Fans that aren't in both tests keep their curves. If one of them follows a fan with a new curve, the new config makes
sure that it doesn't run slower than before. The page lists what the new config does differently, such as an offset that
was left out.

If you change your config in FanControl after the curves were calculated, the app doesn't save them. It calculates them
again so you can look at them once more.

## If you have changed your fans

The app compares a saved result with the fans that FanControl shows now: their names, and their RPM at the same
percentage. It does this after each start, also for your newest result. What you can do depends on what it finds:

| The app finds | What you can do |
| --- | --- |
| The same fans | Save and use the curves, or continue the test. |
| Nothing yet | Look at the result. This takes at least half a minute, and only works while a fan keeps its speed. You can always go back to your own config. |
| A fan that it can't compare | Answer the question **Are these still the same fans?** It appears right away if the tests have no RPM of the fan, and otherwise after a minute. |
| A fan with a different RPM at the same percentage | Look at the result. Press **Check the new speeds** before you save or use its curves. If the test wasn't finished, start a new one. |
| A fan or a temperature that is gone or has another name, or a new fan | Look at the result. For new curves, start a new test. If you only renamed it, give it its old name in FanControl. |

If you answer **No, I changed them**, you have to check the new speeds as well. If you answer **Yes, the same fans**, the app
remembers it, so that it doesn't ask again after every start. The page then says when you said so. If you change the fan
later, press **I changed it** there. The app may not notice it by itself.

**It can't recognise every new fan:** one that runs at about the same RPM looks like the old one. Run both tests again after
you change a fan.

**Check the new speeds** tries the speeds with the fans that you have now, so the curves keep your parts below their limits.
But which speeds hum is from the sound test. If that is from other fans, the page says so. Run the sound test again, as your
new fans can hum at other speeds.

A new temperature, for example of a portable SSD, doesn't stop you from using the curves. The page says that no curve watches
it yet. For that, run a new cooling test.

## What is saved

| Where | What |
| --- | --- |
| `Cooling <day>.json` in the `data` folder next to the program | The temperatures, fan speeds and power draw of each step, the names of your fans and sensors, your limits, the recording of normal use, and the name of the file with your sound test. It is saved after every step. A check of the new speeds gets a file of its own. |
| `own-configs.json` in the same folder | Which config was yours before each one that AcoustiCurve saved, with its path, the files of the two tests that it was made from, the sensors that AcoustiCurve added to it, and a checksum that shows whether the config was changed later. If this file is damaged, it is kept as `own-configs (damaged).json` and a new one is started. |
| `saved-results.json` in the same folder | The names that you gave your results, which result was open last, and which fans you said are still the same. |
| FanControl's folder for configs | The new config, once you save it. |

## Test again

Run the cooling test again after you replace or move a fan, a cooler or a part that gets hot. After you change a fan,
run the sound test again too. A much warmer room, or a program that loads your PC more than the test, can also make
parts hotter than expected. Above a limit, the curves then speed the fans up to 100%, first those that cool the part and then all.
