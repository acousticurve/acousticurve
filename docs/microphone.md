# Choose and position a microphone

Almost any microphone works. It only has to pick up the difference between slow and fast fans, and it must not filter
out steady noise. The closer it is to the PC, the better.

| Microphone | Where to put it |
| --- | --- |
| Webcam | Leave it where it is. |
| Wired headset | Take it off and put it next to the PC, with the microphone facing the case. |
| Desk microphone | Point it at the PC. |
| Built into a laptop or monitor | Leave it as it is. A webcam or headset next to the PC works better. |
| Measurement microphone | On a stand near the PC, out of the airflow. |
| Bluetooth headset | Use something else if you can. These often filter out fan noise and don't pick up high frequencies. |

Once the app has recorded the fans at full speed, don't move the microphone until the test is finished, because the speeds
are compared with each other. Before that, the app gives you time to [position it](#position-it-while-the-fans-run).

If you plug in a microphone while AcoustiCurve is open, it appears in the list after a few seconds:

| What the app is doing | What happens |
| --- | --- |
| Not listening | The list changes. |
| Listening, with the Microphone page open | The app stops listening for a moment to look for it. It then goes on with the same microphone and the same settings. |
| Listening, with another page open | The list changes when you go back to the Microphone page, or when the app stops listening. |
| Testing, or checking the position | The same, but not before the test or check has ended. |

Headphones and speakers don't interrupt anything. If Windows doesn't say what was plugged in, the app goes on listening and
asks you to press **Refresh**.

## Find a good position

Start about 30 cm to the side of the case, with the microphone pointed at it. Keep it away from the front of intake fans
and the back of exhaust fans.

**The fans must be clearly louder than the background noise.** Turning up the microphone doesn't help, because it
amplifies the background noise as well. Moving it closer does. So does turning off anything that makes a steady noise,
such as an air conditioner or a second PC.

**Keep the microphone out of the airflow.** Moving air causes a low rumble in the recording that you can't hear in the
room. The recording gets louder because of the air, not the fans, and the rumble masks the fans' lower tones. It also
keeps changing, so speeds can't be compared. If you can feel air on your hand at that spot, move the microphone to the
side until you can't.

Many webcams and headsets don't pick up very low frequencies, where airflow is easiest to detect. AcoustiCurve then
can't tell whether air is blowing on them, and says so. Check with your hand instead.

### Check the position

**Check position** on the Microphone page tells you how good the position is, before you run a sound test. It is optional,
because the sound test checks the position too.

1. Select your fans on the Fans page, then press **Start listening** on the Microphone page.
2. Press **Check position**. The selected fans run at full speed. Move the microphone now if you like: the page shows
   [what it hears and what to do](#position-it-while-the-fans-run).
3. Leave the microphone where it is as soon as the page says **Recording the fans**. The app records them, and then the
   fans stop while the background noise is recorded. All of it takes about 1 to 2 minutes.
4. If the position is good or usable, the check ends. The page says what was found and what would make it better. You can
   press **Check again** as often as you like.
5. If the position isn't usable, the page says what was found and what to do about it. The fans run at full speed on
   purpose while you move the microphone, with a bar and a hint as described [below](#what-the-test-checks). This goes on
   until the position looks good, until you press **Check this position** or **Stop the check**, or for 10 minutes at most.

Your fan settings are restored in every case, and [the same protections](safety.md) apply as in the sound test. The check
doesn't save anything.

**When you start the sound test afterwards,** the app asks whether the microphone's position and its input volume in
Windows are still the same. After a **Yes**, the test doesn't check the position again and only records the background
noise. If that has become too loud, the app says so and helps you as usual. If the microphone hears much less than before,
or the fans sound much louder or quieter while the PC cools down, the app says so and checks the position after all. It
can't notice every change, so answer **No** if you aren't sure.

The app doesn't ask if it knows of a change, such as another microphone, another type or other selected fans, or if the PC
was asleep. The test then checks the position itself.

### Position it while the fans run

A check and a sound test both begin with the fans at full speed, and with a page named **Position the microphone**. Your PC
has to be cooled then anyway, so this usually takes no extra time. If the microphone is already in a good place, you don't
have to do anything.

![While the microphone is positioned. One sentence says: The fans are clearly louder than the background noise. Closer to the PC is better. Recording starts in 13 s. Beside it is the button Check this position. A bar below shows by how much the fans are louder at least.](pictures/check-position-light.webp)

- **One sentence says what to do,** such as moving the microphone out of the airflow or closer to the PC.
- **The bar shows how much louder the fans are at least.** The app compares them with the seconds before they sped up, when
  they weren't silent either. So a short bar doesn't mean that the position is bad. How loud the fans really are in
  comparison is known once they have stopped.
- **The recording starts by itself** once the microphone is still: after 3 seconds if the position is good, and otherwise
  after 20 seconds, so that you have time to get up and move it. The page counts down. If the sound changes because you move
  the microphone, the time starts again. **Check this position** starts the recording right away.

**If you move the microphone while it records,** the app says that the sound changed, goes back to this page and records the
fans again. The old position isn't judged. This also works while the PC is cooling down afterwards, but no longer once the
fans begin to stop, because everything gets quieter then. The app can't hear a small move, and another steady noise that
starts can look like one. Talking or a door usually doesn't. If the sound has changed three times, the last recording
counts, and the app says so.

**Weak moving air is often heard only after some more seconds.** If the recording has begun as in a good position by then, the
app goes back to this page once, says so and gives you 20 seconds to move the microphone, even if the air seems to be gone
meanwhile. Once it hears that you have moved it to a good position, 3 seconds are enough again. **Check this position** starts
the recording right away here too.

### Watch the check

While the position is checked, here and at the start of a sound test, the page shows:

- **What happens now:** the fans at full speed, cooling down, or the fans stopped, and about how long it still takes.
- **What the microphone hears,** as a live frequency spectrum with the names of steady tones. The recording of the fans at
  full speed stays in it as a line, and the background noise as a dashed one.
- **What it looks like so far** for the fans, airflow, background noise and the recording itself. How loud the fans really
  are in comparison is only known once they have stopped, and so is whether some low rumbles come from your room. At the
  end, these lines show what the check found. In a sound test, they stay until the first speed is recorded.

![The live frequency spectrum during the check. What the microphone hears now follows the line of the fans at full speed, and five tones between 212 and 810 Hz have their frequency above them.](pictures/check-spectrum-light.webp)

![What it looks like so far. Fans: about 34 dB louder than the background. Airflow: no sign of air. Background: being recorded. Recording: recording now, please stay quiet.](pictures/check-findings-light.webp)

If a noise spoils the recording of the background, the page says so, and it is recorded again.

## Watch the live spectrum

**Live spectrum** on the left shows which frequencies the microphone hears right now. A humming fan shows up as a tall,
narrow peak that moves when the fan changes speed. A tone gets its name once it has lasted for about 4 seconds. The
second line is the highest level so far, and **Clear highest** starts it again.

![The Live spectrum page, with one line for now and one for the highest level so far. Three tones are marked: 95, 103 and 205 Hz.](pictures/live-spectrum-light.webp)

This page is for information only. The sound test doesn't need it.

## Turn off noise suppression

Many microphones are designed for calls. The microphone or its software filters out steady noise, which includes fan
noise. Look in that software for noise suppression, noise cancellation or automatic gain, and turn them off.

AcoustiCurve asks Windows for unprocessed audio. If that isn't possible, it uses the same audio as other programs and
warns you that Windows may be filtering it. The results are still useful, but a steady hum may measure too low.

## Virtual microphones

Programs such as Voicemeeter, NVIDIA Broadcast and SteelSeries Sonar add virtual microphones to Windows. These can
filter out the hum before AcoustiCurve receives the audio. The app lists them separately and never selects one for you.

## What the test checks

At the start of a sound test, the selected fans run at full speed while you can [position the
microphone](#position-it-while-the-fans-run). Then they stop. The app compares the recordings of both.
**Check position** does the same:

| Finding | What happens |
| --- | --- |
| No sound at all | The test stops. The microphone may be muted. |
| The fans are barely louder than the background noise | The app helps you find a better position; see below. |
| The fans are barely louder, and the RPM reading shows that a fan didn't change speed | The test stops and names the fan. FanControl couldn't control it. |
| Air may be blowing on the microphone | The test continues. This is only a hint: the app has been tried with one microphone in one real airstream so far. Only your hand at that spot tells you for sure. If you feel air, move the microphone to the side. If **Check position** is sure that the air is as loud as the fans, it helps you find a better position. |
| The fans are too loud for the microphone | The test continues with a warning. Move the microphone a little further away, or lower its input volume in Windows. If air may be blowing on it, move it out of the airflow instead, because gusts can overload it too. |
| Steady sound fades out | The test continues with a warning. Something is filtering out noise, so fans may measure quieter than they are. |
| Nothing above a certain frequency | The test continues with a warning. High-pitched whine may be missed. |

**Find a better position.** The selected fans run at full speed while you move the microphone. A bar shows how much
louder they are than the background noise, and a hint tells you what to do next. When it looks good and the
microphone is still, the app records by itself. You can also press **Check this position** at any time. If you move the
microphone after that, the app records again as soon as it is still. The bar can't show everything: whether a rumble or an
uneven sound is gone, only the next check can tell. The fans are recorded, then they stop and the background noise is
recorded again. If the position is good enough, the test continues automatically.

**Continue anyway** is available as soon as the fans are at least slightly louder than the background noise, in case you
can't move the microphone. Quieter fans may then come out as "Inconclusive". The page shows how much longer the test
waits. After 10 minutes without a better position, it stops and restores your fan settings. The Results page shows what
the microphone recorded, as levels and as a frequency spectrum.

## Measurement microphones

You can load the calibration file that came with a measurement microphone, in the text format that miniDSP uses. It
corrects the levels at every frequency.

Loudness is still not shown in dB(A), except with a UMIK-1. Load its own calibration file, set its input volume to 100%
in Windows and tick the box to confirm it. The app then also shows levels as "dB(A) (estimated)". These can be off by
several dB, because sources disagree on how to interpret the file.

## Your privacy

The microphone may pick up your voice. AcoustiCurve calculates loudness and tones from the audio and then discards it.
It only saves the measurements, and never sends them or the audio anywhere.
