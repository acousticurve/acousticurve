# Choose and place a microphone

Any real microphone can work. It only has to hear the difference between slow and fast fans, and it must not remove
steady noise by itself. The nearer it is to the PC, the better.

| You have | Where to put it |
| --- | --- |
| Webcam | Leave it where it is, and don't move it during the test. |
| Headset with a cable | Take it off and put it near the PC, microphone towards the case. |
| Microphone on the desk | Point it at the PC. |
| Built into the laptop or monitor | Leave it as it is. A webcam or a headset next to the PC works better. |
| Measurement microphone | On a stand near the PC, out of the fans' breeze. |
| Bluetooth headset | Use something else if you can. These often remove fan noise and miss high tones. |

Two rules hold for all of them. Keep it out of the moving air, because wind on a microphone sounds like noise. And do
not move it until the test is over, since the speeds are compared with one another.

## Switch off noise removal

Many microphones are made for calls. They, or the program that came with them, remove steady noise, and a fan is
steady noise. Look in that program for noise removal, noise suppression or automatic volume, and switch them off.

AcoustiCurve asks Windows for the microphone's untouched sound. If Windows refuses, the app uses the sound as other
programs get it, and says that Windows may be filtering it. Results are still useful then, but a steady hum can read
too low.

## Virtual microphones

Programs such as Voicemeeter, NVIDIA Broadcast and SteelSeries Sonar add inputs of their own to Windows. These may
remove the hum before AcoustiCurve hears it. The app lists them apart and does not choose one for you.

## What the test checks

At the start of a sound test the ticked fans run at full speed, then stop. The app compares the two:

| It finds | What happens |
| --- | --- |
| No sound at all | The test stops. The microphone may be muted. |
| Hardly any difference | The test stops and Results shows both, as levels and by pitch: at full speed it needs 3 dB more than with the fans off. Move the microphone closer, and switch off noise removal and automatic volume. |
| Hardly any difference, and a fan's own signal shows that it kept its speed | The test stops and names the fan. FanControl could not set it. |
| The fans are too loud for it | The test stops, or goes on with a warning. Move the microphone away a little, or turn its volume down in Windows. |
| Steady sound fades away | It goes on with a warning. Something is removing noise, so fans may seem quieter than they are. |
| Nothing above a certain pitch | It goes on with a warning. High whines may be missed. |

## Measurement microphones

You can load the calibration file that came with a measurement microphone, in the text format that miniDSP uses. It
corrects the levels at every pitch.

Loudness is still not in dB(A), except with a UMIK-1. Load its own file, set its input volume to 100 % in Windows and tick
that you did. The app then also shows levels as "dB(A), estimated".

## Your privacy

The microphone may hear you speak. AcoustiCurve works out loudness and tones from the sound and drops the sound
itself. It saves numbers only, and sends nothing.
