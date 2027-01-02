# Understand the results

## The charts

Each fan has a bar chart with one bar per speed, from 20 to 100%. Taller bars are louder. The bottom of the chart is your
background noise, not silence.

The faint lines are 10 dB apart. As a rule of thumb, 10 dB more sounds about twice as loud, so count lines instead of
comparing heights: a bar twice as tall isn't twice as loud. The rule is less exact for very quiet sounds.

| Bar | Meaning |
| --- | --- |
| Teal | Measured, no hum at this speed. |
| Amber with stripes, amber line below | The fan hums at this speed. |
| Dashed | Masked by background noise. The fan is no louder than this. |

![The results of four fans, each with a bar chart. Rear exhaust hums at 45 to 55%, Front intake pulses at 40% and above, and the other two do not hum.](pictures/results-fans-light.webp)

**Frequency spectrum** compares the selected fans at full speed with the background noise when they are stopped. The
bigger the gap between the two lines, the better the microphone picks up your fans. Where the lines overlap, background
noise masks the fans. Levels are relative to the loudest signal the microphone can record, so they are negative.

![The frequency spectrum of the selected fans at full speed, clearly above the line of the background noise. Narrow peaks between 200 and 1,000 Hz are the tones of the fans.](pictures/results-spectrum-light.webp)

**Temperatures during the test** has one line each for the CPU, GPU, RAM and drives, if FanControl shows them. If a part
has several sensors, the hottest one is shown. The shaded areas show what the selected fans were doing: all at full
speed, all stopped, or one of them being measured (with its name). Above the dashed line, overheat protection for the
CPU speeds the fans up. A warning icon marks the moments when that happened. Temperatures can also drop while the fans
are stopped, because the load on the PC changes. The same chart is shown live on the Sound test page. Older results
don't have it.

## How loud each fan is

Loudness is shown in dB above background noise: 0 is as loud as the room with the tested fans stopped. Use it to compare
speeds and fans within one test. You can't compare it with a sound level meter, or with a test made in another room or
with another microphone.

**"At full speed: 18 dB above background noise. Up to 35%, it is masked by background noise."** Each fan has a line like
this. Where background noise masks a fan, the app only knows the maximum level, so there is no exact number.

**"38 dB(A) (estimated)"** is added if you use a UMIK-1 with its calibration file and have confirmed its input volume.
See [Measurement microphones](microphone.md#measurement-microphones).

**"At full speed, Front intake is the loudest fan at the microphone, 4 dB louder than CPU cooler."** A fan closer to the
microphone measures louder, so this may be different where you sit. This line only appears if the difference is at least
3 dB, because two recordings of the same fan can differ by almost that much.

**How much quieter a fan is at lower speeds** is on its own page: "Compared with full speed, it is 4 dB quieter at 80%,
8 dB at 60% and 12 dB at 40%." "At least" means that background noise masks the fan at the lower speed.

![The loudness of one fan at each speed. It rises from 20 to 100%, with a bump that is marked as: Hums 45 to 55%.](pictures/fan-loudness-light.webp)

**The effect of avoiding a hum** is part of the advice: "Run it at 40% or below, or at 60% or above (5 dB louder)."
Differences below 3 dB are shown as "about as loud".

If the microphone or the background noise changed between two parts of a test, fans aren't compared with each other or
with the background noise. Each fan is then only compared with its own slowest speed. The same applies to older results
without a background noise recording. If the microphone may have filtered out steady noise, a warning tells you, and the
fans may be louder than shown.

## Open an earlier result

**Saved results** on the left lists every sound test, every cooling test and all curves that you have saved, the newest
first. Each row shows the date, the fans, the temperature limits, and whether the new speeds were confirmed under load.

- **Open** shows the result on the Results, Cooling test and Curves pages. A sound test and its cooling test open
  together. A line above these pages says from when the result is, and **Open the newest** leads back. Opening a result
  doesn't change your fans.
- **Name** helps you to tell results apart, such as "Old case".
- The app opens the same result again the next time you start it. A new test takes its place.

You can't open another result while a test runs. Nothing is overwritten by a new test, and the app never deletes a
result. To delete one, close the app and delete its files in the `data` folder next to the program.

The marks in the list:

| Mark | Meaning |
| --- | --- |
| **Open now** | The other pages show this result. |
| **In use** | FanControl is using these curves. |
| **Matches your fans** | Your fans have the same names as in the cooling test, and about the same RPM, or you said that they are the same. |
| **Other fans** | Your fans or temperatures have changed since this test. You can look at the result. |

![The list of saved results: cooling tests, sound tests and curves, each with its date, its fans and marks such as Open now and Matches your fans.](pictures/saved-results-light.webp)

A cooling test or curves with neither of the last two means that the app can't tell yet. See [If you have changed your
fans](cooling-and-curves.md#if-you-have-changed-your-fans).

**Changed since it was saved** means that somebody has edited the config in FanControl. You can still use it, but nobody has
checked its speeds that way.

## If the test didn't finish

The Results page still opens, with the reason and the next step. Finished fans have a full result. The fan that was
being tested shows the speeds measured so far but no conclusion, because that needs all speeds. If the test stopped
because of heat, the page also shows the temperature and limit of each part.

## What the results mean

**"Rear exhaust hums at 45 to 55%."** One tone is much louder at these speeds than at the speeds around them. Avoid
them.

**"Rear exhaust hums at every speed."** The tone is there at all or most speeds, so changing the fan curve won't remove
it. See [below](#a-hum-at-most-speeds).

**"Front intake pulses at 40% and above."** Two fans are running at almost the same speed, which makes the sound get
louder and quieter in a regular rhythm. See [below](#a-pulsing-sound).

**"CPU cooler does not hum."** There is no humming speed to avoid. A lower speed may still be quieter. The fan's page
shows by how much.

**"Top exhaust: not enough data."** At least five different speeds are needed. The fan was stopped at many of them, some
were skipped, or its speed hardly changed.

**"Side fan: inconclusive."** The recordings weren't clear enough to be sure. The fan's page shows why:

- Background noise was louder than the fan at most speeds. This is common in a PC with many fans, because the fans that
  aren't selected keep running. Test when it is quieter, or move the microphone closer.
- The fan has no RPM reading, and its speed couldn't be worked out from the sound. If it has a speed sensor, pair it in
  FanControl.
- There is a faint tone that may be a hum or the fan's normal sound.

The title of the page only counts fans with a clear result.

**"A 210 Hz tone was detected only once."** It appeared at a few speeds but not again in all repeat recordings. It may
be background noise, so it isn't counted as a hum.

## Avoid a humming speed

Say a fan hums at 45 to 55%. It should run at 40% or below, or at 60% or above, and pass through the range quickly. The
[cooling test](cooling-and-curves.md) can create curves that do this. You can also do it yourself in FanControl, in two
ways.

**Change the curve.** This works with a Graph curve.

1. Open the curve that controls the fan and press **Edit**.
2. Keep it flat at 40% up to the temperature at which the fan has to speed up.
3. Add a point one degree higher, at 60%. The curve now skips the humming range.
4. Continue from there to 100% as before.

A fan that keeps switching between 40 and 60% is more annoying than a hum. Set the curve's **Hysteresis** to a few
degrees so that small temperature changes don't affect the fan.

**Use avoid points.** FanControl can also skip speeds itself. It calls them avoid points, and they are part of a fan's
calibration. See [FanControl's page](https://github.com/Rem0o/FanControl.Releases). AcoustiCurve still tests these
speeds, so you can check whether your avoid points are still right.

If several curves control one fan through a Mix curve that uses the highest value, change each of them. If the Mix curve
uses the average, the result can end up in the humming range even if none of the curves does. Avoid points are the
better option in that case.

Afterwards, use the PC as usual and keep an eye on the temperatures. If you chose the speeds below the hum, parts may
get hotter. If they get too hot, use the speeds above it. The advice shows how much louder those are.

## A hum at most speeds

Changing the speed doesn't remove this hum, although a slower fan is usually still quieter. The app can't tell you the
cause. Check whether the fan is mounted firmly, whether something is touching it, and whether the noise stops when you
hold the panel next to it.

Keep your fingers away from spinning fans, and switch the PC off before you reach inside.

## A pulsing sound

Two fans running at almost the same speed can sound like a single tone that gets louder and quieter in a regular rhythm
(beating). It stops when their speeds are further apart.

- If both are connected to the same header through a splitter or hub, they always get the same speed setting. Move one
  of them to a free header and set a different speed. The app lists headers that look unused. Check that nothing is
  plugged in there, and that your motherboard's manual allows a fan on it.
- If they are on two headers, run one a little faster than the other. At the end of the sound test, the app runs such fans
  together and lists the pairs that pulse, as in "Front intake and Rear exhaust pulse when they run together."
- If Results says that some pairs were not checked, select **Check fans together**. It takes a few minutes, and your
  results for each fan stay the same.

## Share a result

**Share** on the Results page shows a picture of the result, even if the test didn't finish. **Copy picture** copies it
to the clipboard so you can paste it into a chat, a post or an email. **Save picture** saves a PNG file. **Copy as
text** gives you a few lines with the same information. The app never sends your results itself.

| | |
| --- | --- |
| Included | Which speeds hum or pulse and what to use instead, the bar charts, the names of your fans, the type of microphone |
| Not included | The microphone's name, the date, temperatures, any loudness in dB, or anything else about you or your PC |

- Turn off **Show fan names** to hide the names. The fans are then called Fan 1, Fan 2 and so on.
- With more than four fans, the ones with a problem are listed first and the others are counted.
- There are no dB values, because they can't be compared with another PC. The bars are only comparable within one test.
- The picture file contains no hidden metadata.

![The picture that Share makes: Rear exhaust hums at 45 to 55% speed. Run it at 40% or below, or at 60% or above. Below are the bar chart and one line for the other fans.](pictures/share-card-light.webp)

**Save a report** is meant for someone who is helping you. It contains much more, including names and logs. See [Report
a problem](problems.md#report-a-problem).

## How reliable is a result?

- **No hum found** means that this microphone didn't pick one up in this room. Where background noise is louder than the
  fan, a quiet hum can be missed. If that is the case at most speeds, the result is shown as inconclusive.
- If a result seems wrong, test that fan again. A real hum shows up at the same speeds.
- The method for detecting hums is new and has only been checked with simulated fans and the fans of one real PC. Trust
  your ears over the app, and [report](problems.md#report-a-problem) what it gets wrong.
