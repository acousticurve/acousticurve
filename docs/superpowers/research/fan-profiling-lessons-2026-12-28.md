# Lessons from the owner's fan profiling

Drawn on 2026-12-28 from the owner's tests of November and December 2026: their reports, the fan-test tool built for
them, and the FanControl config that came out of it. One PC, so a starting point and not a rule.
**[M]** measured there, **[I]** my inference.

## What was found

| Finding | What AcoustiCurve takes from it |
| --- | --- |
| A fan cools things nobody expects. The CPU cooler at 50 % left the CPU 0.5 °C warmer but the RAM 6 °C [M] | Measure every fan against every temperature |
| Some fans do nothing under that load: the floor intake changed no temperature by over 1 °C [M] | Give such a fan one flat, quiet speed |
| One fan group is the main lever: front intakes at 40 % saved 4 dB(A) for 1.6 °C on the graphics card [M] | Rank changes by decibels saved per degree |
| A CPU at its power limit stayed at 75-78 °C whatever the fans did [M] | Do not spend noise where temperature does not answer |
| A CPU load barely warms the RAM; it needs its own load [M] | Separate loads for CPU, graphics card and RAM |
| With 24 busy threads the memory load froze the desktop and starved FanControl; 8 at low priority gave the same load [M] | Loads run at low priority on a third of the threads, and end by themselves |
| 6 of 16 steps had not settled after 10 minutes [M] | Say which figures had not settled |
| A graphics driver stall froze FanControl's only update loop, guards included, for 4-20 s and more [M] | Notice frozen readings and stop the test |
| Comparing three temperatures for "frozen" gave a false alarm at steady state [M] | Compare all sensors |
| A fan group in use reads 0 rpm, for want of a speed signal [M] | 0 rpm does not prove an empty header |
| After FanControl closes, some Gigabyte boards keep the fans at full or at their last speed (reported by others) | Never close or restart FanControl |

## How the good config is built

Fifteen curves for four fan groups (the RAM fan runs at a fixed speed), in a pattern the app can produce:

- **A helper curve per fan and temperature** ("Front intakes from GPU"), joined by a Max curve ("Front intakes
  (highest)"). Each helper stays readable, and the most demanding temperature wins.
- **An averaged sensor for the CPU**: a Time sensor over 20 s, so that short spikes do not rev the fans. The app chooses
  the time from measurements instead (design, 9.5).
- **Quick up, slow down**: 8 % a second up, 3 % down; response 2 s up and 10-15 s down, 5 and 30 s for RAM.
- **Flat curves** for fans that change nothing.

## What to add to it

- **Humming ranges survive a Max curve.** If every helper skips a range, so does their Max, because it always equals
  one of them. An Average or Sum curve can land inside the range. So the export uses Max only. [I]
- **A "hottest" sensor for like parts.** The config has six RAM curves in three identical pairs, one per stick. A Mix
  sensor (Max) over both sticks would need three. [I; not tried in FanControl]
- **Repeat the first step last.** Most PCs have no room sensor, and this shows how far the room drifted.

## Procedure for the cooling test

1. Hold every other fan still. Start the loads, and warm up until the temperatures settle.
2. For each fan group: quiet speed, middle, full. A step ends when each temperature moves less than 0.1 °C a minute
   over 2 minutes, or after 10 minutes, marked as not settled.
3. Figures are the mean of the last 2 minutes. A step whose load changed by over 25 % does not count.
4. Stop at a temperature limit, on frozen readings, or when someone else moves a fan: first the load, then the fans.
5. A stopped test can continue later: warm up again, then repeat the interrupted step.
