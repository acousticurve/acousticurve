# Problems and answers

**Are your fans too slow right now?** Open FanControl and choose your own config. That gives them back to you. [How
your fans stay safe](safety.md) explains the rest.

## Starting

**Windows says it protected my PC.** The program is not signed, so Windows does not know it. Choose **More info**,
then **Run anyway**.

**"AcoustiCurve cannot save its files in ..."** It keeps its files beside the program. Move the whole folder to a
place of your own, such as Documents.

**"AcoustiCurve stopped. The reason is in ..."** The folder it names has the file `acousticurve.log`. Please [report
it](#report-a-problem).

## FanControl

**"FanControl was not found."** Install it if you have not yet, start it, and press **Try again**.

**"FanControl is not answering."** It is closed, or has stopped for the moment. Start it, wait until it shows your
fans, and press **Try again**.

**"Your FanControl is too old for AcoustiCurve."** Update it.

**"This is FanControl's .NET Framework edition ..."** FanControl comes in two editions. AcoustiCurve can only use the
.NET 10 one. Install that one instead, and save a copy of your config first.

**A fan is missing.** AcoustiCurve lists fans that FanControl controls and that are in use. In FanControl, check that
the fan is there and has a curve. If FanControl cannot control it, AcoustiCurve cannot either.

**A fan shows "No signal".** Some fans, splitters and hubs do not report their speed. The test works without it. It
waits longer at each speed, and may miss a hum that it would find in a fan with a signal.

**"The last test did not end properly."** The app no longer knows which config is yours. Choose it in FanControl, then
delete the file that the message names.

## Temperatures

**"... is too warm to slow the fans."** Close games and other programs that keep the PC busy, and wait a few minutes.
If it stays warm, Task Manager shows what is running.

**"FanControl shows no processor temperature ..."** The test needs a temperature to protect the PC, and does not run
without one. Check in FanControl that a processor temperature is listed.

**"FanControl twice ran ... at another speed than the test asked for."** Something else held the fan at another speed,
and there are two common reasons:

- The PC got warm and the guard sped the fan up. Let it cool down and test again.
- The fan has a lowest speed of its own. Many graphics cards refuse anything below about 30 %. Untick that fan and
  test the others.

**"FanControl has stopped updating your temperatures and fans ..."** FanControl was running, but its values stood
still. A graphics driver that hangs can cause this. Try again in a few minutes.

## Microphone

**"Could not open ... Another program may be using it."** Close programs that use the microphone, such as a call or a
recorder.

**"There is no sound from the microphone. Is it muted?"** Look for a switch on the microphone or its cable, and for
its input volume in Windows. In Windows' privacy settings, desktop apps need permission to use the microphone.

**"The microphone hardly hears the fans."** Move it closer to the PC. Switch off noise removal and automatic volume.
[Choose and place a microphone](microphone.md) has more.

**"The microphone goes silent when the sound is steady."** Something removes steady noise, and that is what fans make.
Switch off noise removal, or use another microphone.

**The microphone I plugged in is not listed.** Press **Refresh**.

**Other programs lost the microphone.** AcoustiCurve asks for it alone, to get the sound before Windows changes it.
They get it back when it stops listening.

## Results

**No hum was found, but I hear one.** These are the usual reasons:

- The room was louder than the fan. The strip shows dashed bars there. Test when it is quieter.
- The hum comes from something else, such as a power supply or a disk. AcoustiCurve finds only what changes with the
  fans it tests.
- The hum is there at every speed and does not stand out at any of them.

**A hum was found, but I hear none.** It may be faint. If other fans or your usual noise hide it, you can leave the
curve as it is.

**Two tests give different results.** Something in the room or the microphone's place may have changed. A range that
is one step wider or narrower is no surprise, since the test goes in steps of 5 %.

## Report a problem

Use the bug report form of this repository. It asks for your FanControl version, the kind of microphone, the mainboard
and the log.

The log is `data\acousticurve.log`, beside the program. Read it before you attach it: it can contain folder names, and
with them your Windows user name. Please do not attach recordings of your room.
