# Choose and position a microphone

Almost any microphone works. It only has to pick up the difference between slow and fast fans, and it must not filter
out steady noise. The closer it is to the PC, the better.

| Microphone | Where to put it |
| --- | --- |
| Webcam | Leave it where it is, and don't move it during the test. |
| Wired headset | Take it off and put it next to the PC, with the microphone facing the case. |
| Desk microphone | Point it at the PC. |
| Built into a laptop or monitor | Leave it as it is. A webcam or headset next to the PC works better. |
| Measurement microphone | On a stand near the PC, out of the airflow. |
| Bluetooth headset | Use something else if you can. These often filter out fan noise and don't pick up high frequencies. |

Don't move the microphone until the test is finished, because the speeds are compared with each other.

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

1. Press **Start listening**, and select your fans on the Fans page first if the app asks you to.
2. Press **Check position**. The selected fans run at full speed, then stop while the background noise is recorded. This
   takes about 1 to 2 minutes.
3. If the position isn't good, the fans run at full speed while you move the microphone, with a bar and a hint as
   described [below](#what-the-test-checks). You can check as many positions as you like within 10 minutes. Press **Stop
   the check** to end it earlier.

The page then says what was found. Your fan settings are restored in every case, and [the same
protections](safety.md) apply as in the sound test. The check doesn't save anything.

**When you start the sound test afterwards,** the app asks whether the microphone's position and its input volume in
Windows are still the same. After a **Yes**, the test doesn't check the position again and only records the background
noise. If that has become too loud, the app says so and helps you as usual. If the microphone hears much less than before,
or the fans sound much louder or quieter while the PC cools down, the app says so and checks the position after all. It
can't notice every change, so answer **No** if you aren't sure.

The app doesn't ask if it knows of a change, such as another microphone, another type or other selected fans, or if the PC
was asleep. The test then checks the position itself.

## Turn off noise suppression

Many microphones are designed for calls. The microphone or its software filters out steady noise, which includes fan
noise. Look in that software for noise suppression, noise cancellation or automatic gain, and turn them off.

AcoustiCurve asks Windows for unprocessed audio. If that isn't possible, it uses the same audio as other programs and
warns you that Windows may be filtering it. The results are still useful, but a steady hum may measure too low.

## Virtual microphones

Programs such as Voicemeeter, NVIDIA Broadcast and SteelSeries Sonar add virtual microphones to Windows. These can
filter out the hum before AcoustiCurve receives the audio. The app lists them separately and never selects one for you.

## What the test checks

At the start of a sound test, the selected fans run at full speed and then stop. The app compares the two recordings.
**Check position** does the same, but also helps you if the position is usable and not yet good:

| Finding | What happens |
| --- | --- |
| No sound at all | The test stops. The microphone may be muted. |
| The fans are barely louder than the background noise | The app helps you find a better position; see below. |
| The fans are barely louder, and the RPM reading shows that a fan didn't change speed | The test stops and names the fan. FanControl couldn't control it. |
| Air may be blowing on the microphone | The test continues with a hint. This check hasn't been tested with real airflow yet. |
| The fans are too loud for the microphone | The test continues with a warning. Move the microphone a little further away, or lower its input volume in Windows. |
| Steady sound fades out | The test continues with a warning. Something is filtering out noise, so fans may measure quieter than they are. |
| Nothing above a certain frequency | The test continues with a warning. High-pitched whine may be missed. |

**Find a better position.** The selected fans run at full speed while you move the microphone. A bar shows how much
louder they are than the background noise, and a hint tells you what to do next. When it looks good, press **Check this
position**. The fans stop and the background noise is recorded again. If the position is good enough, the test continues
automatically.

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
