# Problems and answers

**Are your fans too slow right now?** Open FanControl and choose your own config. That gives them back to you. [How
your fans stay safe](safety.md) explains the rest.

## Starting

**Windows says it protected my PC.** The program is not signed, so Windows does not know it. Choose **More info**,
then **Run anyway**.

**"AcoustiCurve cannot save its files in ..."** It keeps its files beside the program. Move the whole folder to a
place of your own, such as Documents.

**"AcoustiCurve stopped. The reason is in ..."** The folder it names has the logs. Please [report it](#report-a-problem).

## FanControl

**"FanControl was not found."** Install it if you have not yet, start it, and press **Try again**.

**"FanControl is not answering."** It is closed, or has stopped for the moment. Start it, wait until it shows your
fans, and press **Try again**.

**"Your FanControl is too old for AcoustiCurve."** Update it.

**"This is FanControl's .NET Framework edition ..."** FanControl comes in two editions. AcoustiCurve can only use the
.NET 10 one. Install that one instead, and save a copy of your config first.

**A fan is missing.** AcoustiCurve lists fans that FanControl controls and that are in use. In FanControl, check that
the fan is there and has a curve, or that it turns. If FanControl cannot control it, AcoustiCurve cannot either.

**A fan shows "No signal".** Some fans, splitters and hubs do not report their speed. The test works without it. It
waits longer at each speed, and its answer is less certain. It may say that it is not clear whether the fan hums.

**"The last test did not end properly."** The app no longer knows which config is yours. Choose it in FanControl, then
delete the file that the message names.

## Temperatures

**"CPU too warm to test", or another part.** Close games and other programs that keep the PC busy, and wait a few minutes.
If it stays warm, Task Manager shows what is running.

**"FanControl shows no CPU temperature", or one "that cannot be right".** The test slows your fans, so it has to see that
the processor stays cool. It does not start without a processor temperature between 0 and 120 °C, and it ends if that is lost. In
FanControl's settings, check that the source **CPU** is on, restart FanControl and look at the temperature it shows. Then
press **Try again** on the Start page.

**"The test ended, because ... got too warm."** Cooling the PC with the fans at full speed was not enough to go on.
Close heavy programs, let the PC cool down and start again.

**"FanControl twice ran ... at another speed than the test asked for."** Something else sets this fan too, such as the mainboard maker's fan program or the graphics card itself. Close that
program, or untick the fan and test the others.

**"... did not change its speed when the test asked for more."** FanControl did not get this fan to turn faster. Check
there that it can set the fan, or untick it and test the others.

**"Your fans are not back yet", or "still on the test settings".** FanControl did not switch back. Open it and choose the config that the
message names. If FanControl does not react, end it in Task Manager, start it again and choose your config then. A small helper goes on
trying for about 10 minutes, also after you close AcoustiCurve.

**"... does not turn, although FanControl asks it to."** Your own config is back, but this fan did not start with it. Many
fans need more speed to start than to go on. In FanControl, set the fan to 100 % by hand for a moment, then back to its
curve. If that happens again, let its curve begin a little higher.

**"... stands still. It may be resting ..."** Your own config is back. This fan turned before the test and does not now.
That can be right: some fans rest while the PC is cool. FanControl knows no curve for it, or has never calibrated it, so the
app cannot tell. Look at it again when the PC is warm.

**"The test ended, because ... stood still. It is not ticked ..."** This fan or pump turned before the test and stopped in
it. Most likely it shares a connector with a ticked fan, or the mainboard drives both alike. Test fewer fans at a time to
find out which one, and leave that one unticked. If the message names a sensor that belongs to a ticked fan, pair the two
in FanControl.

**"FanControl has stopped updating your temperatures and fans ..."** FanControl was running, but its values stood
still. A graphics driver that hangs can cause this. Try again in a few minutes.

**The result says that the other ticked fans ran at 25 %.** Your PC warmed up quickly with its fans off, so they were
kept turning. A quiet fan is harder to hear then. Test again when the PC has less to do.

## Microphone

**"Could not open ... Another program may be using it."** Close programs that use the microphone, such as a call or a
recorder.

**"There is no sound from the microphone", or "No signal".** Look for a switch on the microphone or its cable, and for
its input volume in Windows. In Windows' privacy settings, desktop apps need permission to use the microphone.

**"Place the microphone."** The fans hardly stand out from your room. They run at full speed while you
move the microphone; follow the sentence above the bar, then press **Check this place**. If it cannot be moved, press **Go
on anyway**, or stop the test.

**"The microphone heard almost no difference", or "the fans hardly stand out from the room."** The test waited 10 minutes
for a better place and gave your fans back. The Results page shows both by pitch, with the fans off and at full speed.
Where the two lines lie on each other, your room covers the fans. Wait until it is quieter, or tick a louder fan too. Move
the microphone closer to the PC. Switch off noise removal and automatic volume.
[Choose and place a microphone](microphone.md) has more.

**"The microphone goes silent when there is little to hear or the sound is steady."** Something removes steady
or quiet sounds, and that is what fans make. Switch off noise removal, or use another microphone.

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

**"Not clear if ... hums."** The room was too loud, or the app could not follow the fan's sound. Test when it is quieter. If
the fan has a speed sensor that is not paired, pair it in FanControl first.
[What the app can say](results.md#what-the-app-can-say) lists the reasons.

## Report a problem

Open an issue in this repository. Say what you did, what the app said, and which FanControl version, microphone
and mainboard you have.

Attach a report: press **Share** on the Results page, then **Save a report**. Without a result, use **Settings**. That makes one
zip file with the result you see, the logs, and a short text with the versions. AcoustiCurve sends nothing by itself. If it does
not open at all, attach the files whose names begin with `acousticurve` from the `data` folder beside the program.

There is no sound in the report. The logs show paths without their folders, and `<user>` in place of your Windows user name.
A user name of one or two letters is taken out of paths only. Other names stay, such as those of your microphone and its
calibration file, your fans and your FanControl config. The logs and the `.json` file open in Notepad, so look through them
first. [Try the first version](testing-0.0.1.md#what-to-send-back) lists what is in each file.
