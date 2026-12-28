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

Do not move it until the test is over, since the speeds are compared with one another.

## Find a good place

Start about 30 cm from the case, beside it, with the microphone pointed at the case. Not behind the fans that blow air
out, and not in front of those that draw it in.

**The fans have to stand out from the room.** Loudness alone does not help: turning the microphone up makes the room
louder too. Going closer does help, and so does switching off what makes a steady noise in the room, such as an air
conditioner or a second PC.

**No air may blow on the microphone.** Moving air presses on it and makes a deep rumble that no one in the room hears.
The recording gets louder, but by the air and not by the fans, and the rumble covers their lower tones. It also changes
with every gust, so two speeds cannot be compared. If you feel air on your hand at that place, move the microphone to
the side until you don't.

Many webcams and headsets leave out the lowest pitches, where air is easiest to notice. AcoustiCurve then cannot tell
whether air is blowing on them and says so. Check with your hand instead.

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
| The fans hardly stand out from the room | It helps you to find a better place, see below. |
| The fans do not stand out, and a fan's own signal shows that it kept its speed | The test stops and names the fan. FanControl could not set it. |
| Air may be blowing on it | It goes on with a hint. How well it notices this has not been checked with real air yet. |
| The fans are too loud for it | It goes on with a warning. Move the microphone away a little, or turn its volume down in Windows. |
| Steady sound fades away | It goes on with a warning. Something is removing noise, so fans may seem quieter than they are. |
| Nothing above a certain pitch | It goes on with a warning. High whines may be missed. |

**Find a better place.** The ticked fans run at full speed while you move the microphone. A bar shows how far they stand
out from your room, and a sentence says what to do next. Press **Check this place** when it looks good. The fans then
stop, your room is recorded again, and the test goes on by itself if the place is good enough.

**Go on anyway** is there as soon as the fans are heard at least a little, for a microphone that you cannot move. Quiet
fans may then come out as "Not clear". The page says how long the test still waits: after 10 minutes without a better place, it ends and gives your fans back.
Results shows what the microphone heard, as levels and by pitch.

## Measurement microphones

You can load the calibration file that came with a measurement microphone, in the text format that miniDSP uses. It
corrects the levels at every pitch.

Loudness is still not in dB(A), except with a UMIK-1. Load its own file, set its input volume to 100 % in Windows and tick
that you did. The app then also shows levels as "dB(A), estimated". They can be off by several dB, since sources differ on how to read the file.

## Your privacy

The microphone may hear you speak. AcoustiCurve works out loudness and tones from the sound and drops the sound
itself. It saves numbers only, and sends nothing.
