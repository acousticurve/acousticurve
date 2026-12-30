# Cooling test and new curves

The sound test finds the speeds at which your fans hum. The cooling test measures how much each fan cools. From both
results, AcoustiCurve calculates new fan curves: as quiet as your temperature limits allow, and without the speeds that
hum. It saves them as a new FanControl config, next to your own.

**So far, the cooling test and the curves have only run in simulation**, with simulated PCs and a simulated FanControl.
Stay at your PC during the test, and keep an eye on the temperatures for the first days with new curves.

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
Quick. Full takes most of a day.

**Record normal use first** is optional. For 30 minutes you use your PC as usual, with your fans on your own settings.
The app records how much the temperatures go up and down, so that the new curves can ignore short spikes. Press **Start
the test now** to end this part early.

## Set the temperature limits

The test and the new curves keep each part below its limit.

| Part | Limit at first |
| --- | --- |
| CPU | 85 °C |
| GPU | 80 °C. With an NVIDIA GPU, 10 °C below the maximum that its driver reports, up to 85 °C |
| RAM | 65 °C |
| Drives | 70 °C |

- **A lower limit** keeps the part cooler, and the fans run faster.
- **A higher limit** allows quieter curves, but only up to 5 °C below the limit of the [overheat
  protection](safety.md#during-the-test). For most CPUs and GPUs and for RAM, the first value is already the highest.
- If a device reports that it can stand less, its limit is lower from the start.

Parts without a temperature in FanControl have no row, and neither the test nor the curves can protect them. Without a
CPU temperature, the test doesn't start. If your PC has a separate GPU, the test doesn't start without its temperature
either. If only the source for your RAM or drives is turned off in FanControl, the page recommends turning it on.

## What happens in the test

1. The PC cools down with all fans in the test at 100%. Then the load starts, and the app waits until the temperatures
   settle.
2. All fans run slower together: at 80%, then at 60%. Fans at 100% can make up for one that runs slower, so its step
   would show little. If a part gets too close to its limit for the next steps, the fans go back to 80% or 100%. If a
   part is less than 4 °C below its limit even with all fans at 100%, they stay there.
3. One fan at a time runs slower than the others, which stay at that speed. What gets warmer is what this fan cools.
4. All fans run at the speed of step 2 once more, to see whether anything else has changed. If the power draw did, all
   fans also run at 100% once more.
5. The app calculates new speeds and **tries them together** under the same load. If a part gets too close to its limit,
   it calculates faster speeds and tries again.
6. Your fan settings are restored.

If a part gets too close to its limit at a slower speed, all fans go to 100% until every part has cooled down enough,
which can take up to 10 minutes. The test skips that speed and continues. If a part gets too hot even with all fans at
100%, the test puts less load on that part, and the results say how much. [How your fans are
protected](safety.md#the-cooling-test) explains the rest.

## Stop and continue

**Stop the test** ends the load and restores your fan settings. Closing the window does the same. Finished steps are
kept. **Continue the test** measures what is missing, also on another day. It first measures all fans at 100% again,
because the room may be warmer or cooler than before.

You can't continue if the fans or temperatures in FanControl have changed in the meantime. The page then tells you what
is different, and you start a new test.

## Read the result

The title sums it up, such as "3 of your 4 fans make a difference". Each fan then has a line:

- **"GPU 5 °C and RAM 2 °C warmer at 30% than at 60%."** All other fans ran at 60%. When this one went from 60% to 30%,
  these parts got that much warmer.
- **"GPU 5 °C warmer at 40%."** The same, with all other fans at 100%. The test does this if there is no room to slow
  all fans down together.
- **"CPU 4 °C warmer at 60% than at 100%."** This fan can't run much slower than 60%, so it was measured at 100% while
  the others stayed at 60%.
- **"No part more than 1 °C warmer at 30% than at 60%."** On its own, this fan makes little difference. Several such
  fans together can still matter.
- **"CPU got close to its limit at 30%, with the other fans at 60%."** This speed was skipped.

**"The new speeds were tried together under load."** You can save new curves.

**"The new speeds have not been tried together yet."** The test ended before that. Press **Check the new speeds**.
Nothing else is measured again.

**"The new speeds are not confirmed ..."** The part named there got too close to its limit with all speeds that were
tried. If its limit can still be raised, and the part allows it, press **Change the limits**. The steps that were
measured are kept, and only the new speeds are calculated and tried again. If the limit is already the highest that you
can set, the page also shows how hot the part got with all fans at 100%. If that is close to the limit, no curve can
keep it much cooler. Clean the dust filters and coolers, check that the coolers are mounted firmly, and test in a cooler
room. **Check again** repeats only the check. After you have changed anything inside the PC, start a new test instead.

## Create the curves

**Create curves** leads to the Curves page. It has three options:

| | How hot parts may get under the load of the test |
| --- | --- |
| **Quietest** | Up to your limits |
| **Balanced** | 5 °C less |
| **Coolest** | 10 °C less |

Each option shows how much quieter all fans together are than at full speed, and the expected temperature of the part
that gets closest to its limit. The loudness is calculated from the sound test.

Each fan has a chart with its new curve, your current curve in grey, and the speeds that the new one skips. The sentence
above it says which parts the fan follows. Every new curve reaches 100% at the limit of each part, even for a fan that
hardly cooled anything in the test.

**What to expect under load** lists every part with a limit. "Not known" means that the test didn't heat or measure the
part, so there is nothing to calculate from. The fans still speed up when it gets close to its limit. If FanControl
showed no temperature for your RAM or drives, the page says that the curves can't take them into account.

**"No curves from this test"** means that the test didn't measure a separate GPU under load, or that it is from an
earlier version, which didn't ask for one. Run a new cooling test.

You can't edit curves here. Save them, then change them in FanControl.

## Save, switch and go back

1. **Save as a new config** creates a new config, such as "AcoustiCurve quiet (29 December)", in the folder of the
   config that FanControl is using. Your own config isn't changed. You can only save curves after their speeds were
   tried together.
2. **Switch to it now** loads the new config in FanControl. Unsaved changes in FanControl are lost.
3. **To go back**, load your own config in FanControl. The page shows its name.

You can save curves for another option, or after a new test, while FanControl is using a config from AcoustiCurve. The
new ones are then made for the config that you had before, and leave out changes that you have made to the one in use.
The page still shows the name of your own config, also after AcoustiCurve was closed. If the app doesn't know which one
it was, because the `data` folder is new or your own config is gone, the page says so. The new curves are then made for
the config in use.

FanControl runs the curves by itself, so AcoustiCurve doesn't have to be open. **Keep the GPU source turned on in
FanControl.** Without it, your fans may not speed up when the GPU gets hot.

Fans that aren't in both tests keep their curves. If one of them follows a fan with a new curve, the new config makes
sure that it doesn't run slower than before. The page lists what the new config does differently, such as an offset that
was left out.

If you change your config in FanControl after the curves were calculated, the app doesn't save them. It calculates them
again so you can look at them once more.

## What is saved

| Where | What |
| --- | --- |
| `Cooling <day>.json` in the `data` folder next to the program | The temperatures, fan speeds and power draw of each step, the names of your fans and sensors, your limits, and the recording of normal use. It is saved after every step. |
| `own-configs.json` in the same folder | Which config was yours before each one that AcoustiCurve saved, with its path. |
| FanControl's folder for configs | The new config, once you save it. |

## Test again

Run the cooling test again after you replace or move a fan, a cooler or a part that gets hot. After you change a fan,
run the sound test again too. A much warmer room, or a program that loads your PC more than the test, can also make
parts hotter than expected. The curves then speed the fans up, to 100% at the limit.
