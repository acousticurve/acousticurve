# Getting started

Plan about half an hour for four fans. Most of it is waiting.

## Before you begin

1. **Install FanControl** if you do not have it, from [its own page](https://github.com/Rem0o/FanControl.Releases).
   Take the .NET 10 edition; AcoustiCurve cannot use the .NET Framework one.
2. **Set FanControl up.** It should list your fans and control them. Give the fans names you recognise, since
   AcoustiCurve shows the same names.
3. **Save your config in FanControl.** Changes you have not saved are lost when a test starts.
4. **Let the PC cool down.** Close games and other programs that keep it busy.

## Unzip and start

Unzip AcoustiCurve into a folder of your own, such as Documents. It cannot run from a folder where it may not save
files, such as Program Files. Start FanControl, then `AcoustiCurve.exe`.

Windows may say that it protected your PC, because the program is not signed. Choose **More info**, then **Run
anyway**.

<!-- Screenshot: Start page, everything found. -->

The first page shows what the app needs and whether it is there: FanControl, a microphone and a cool PC. The lower
left corner shows on every page whether your fans are on your own settings.

## Choose the microphone

Pick the microphone and say what it is. The app then says where to put it. Press **Start listening** and tap the desk.
The bar should jump. While AcoustiCurve listens, other programs may lose the microphone.

<!-- Screenshot: Microphone page, listening, "It hears you". -->

More in [Choose and place a microphone](microphone.md).

## Choose the fans

Fans are ticked already. Anything that could be a pump is not. A pump has to keep running, so tick one only if you
know that it is a fan.

<!-- Screenshot: Fans page, four fans ticked, one possible pump. -->

Most names stand for one connector on the mainboard. If a splitter or a hub joins several fans there, they are tested
together. The fans of the graphics card can be in the list too.

Untick a fan if you do not want it to stop. Fans you leave out stay on your own settings during the test, so they can
be heard in it. For the clearest result, test all the case fans together.

## Run the sound test

Press **Start the sound test**, then keep quiet and leave the PC alone. After a short countdown:

1. The fans run slowly, then at full speed. If the microphone hears no difference, the test ends here and says what to
   change.
2. The fans stop for about 10 seconds. This recording of the room is what all others are compared with.
3. Each fan in turn stops, then runs from 20 to 100 % in steps of 5 %. The others run at 25 % meanwhile.
4. Speeds with an unclear tone are recorded once more, to make sure.
5. Your own settings come back.

<!-- Screenshot: Sound test page while it runs, third fan at 50 %. -->

A cough or a passing car does no harm. The app notices the noise and records that speed again, up to three times in
all.

**Stop** ends the test and gives your fans back. Fans that were finished are kept, and you can test the remaining ones
later.

## Read the result

The title of the results page is the answer, such as "One of your 4 fans hums". Below it, each fan has a row with the
speeds to avoid. [Understand the results](results.md) explains the rest and how to keep a fan away from a hum.

Saved results are files in the `data` folder beside the program.

## Test again

Run the test again after you change a fan, move one, or change how it is mounted. The speeds that hum can change with
any of these.

## Remove AcoustiCurve

Make sure no test is running and your fans are on your own settings. Then delete the AcoustiCurve folder. Everything
it has saved is in there.
