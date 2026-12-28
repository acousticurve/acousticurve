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

Once you have answered the question on this page, most fans are ticked. Anything with "pump" in its name is not, and neither are a graphics card's fans ([why](fancontrol-settings.md)).

**Is your CPU cooled with water?** The page asks this because a water cooler's pump has to keep running. If a fan's name
speaks of the CPU or a cooler, only that fan waits for your answer. If all names are like "Fan #3", nothing is ticked before
you answer.

- **With air**, all of them are ticked.
- **With water**, they stay unticked. Find out which connector the pump is on, and tick only fans that you are sure of. A
  pump often turns faster than 2,000 rpm and hardly changes its speed, but that is no proof.

**If you have a water cooler, look at the ticked fans too.** The pump can also be connected as one of them.

<!-- Screenshot: Fans page, four fans ticked, one possible pump. -->

Most names stand for one connector on the mainboard. If a splitter or a hub joins several fans there, they are tested
together.

**The ticked fans stand still for minutes at a time.** Untick a fan if you do not want it to stop. Fans you leave out
keep running during the test, so they can be heard in it. For the clearest result, test all the case fans together.

## Run the sound test

Press **Start the sound test**, then keep quiet and leave the PC alone. After a short countdown:

1. The ticked fans run at full speed for up to 2 minutes. This cools the PC, and the microphone listens.
2. They all stop, and your room is recorded for 10 seconds. If the fans hardly stand out from it, the test helps you
   to find a [better place for the microphone](microphone.md#what-the-test-checks), and waits up to 10 minutes for you.
3. One fan after the other runs from 20 to 100 % in steps of 5 %. The other ticked fans stand still meanwhile.
4. Speeds with an unclear tone are recorded once more, to make sure.
5. Between two fans, and whenever the PC gets warm, all ticked fans run at full speed for up to 2 minutes to cool it.
   Then the test goes on where it was.
6. The ticked fans run at full speed for a moment, so that all of them start. Then your own settings come back.

<!-- Screenshot: Sound test page while it runs, third fan at 50 %. -->

A cough or a passing car does no harm. The app notices the noise and records that speed again, up to three times in
all.

**Stop the test** ends it and gives your fans back. Fans that were finished are kept, and you can test the remaining ones
later.

However a test ends, Results opens with what was measured so far. If it ended early, the page says why, what to do next,
and that your fans are back, or that they are not. A fan that was not finished gets no verdict and is tested again from
its start.

## Read the result

The title of the results page is the answer, such as "One of your 4 fans hums". Below it, each fan has a row with the
speeds to avoid. [Understand the results](results.md) explains the rest and how to keep a fan away from a hum.

Saved results are files in the `data` folder beside the program.

## Test again

Run the test again after you change a fan, move one, or change how it is mounted. The speeds that hum can change with
any of these.

## Remove AcoustiCurve

Make sure no test is running and your fans are on your own settings. Then delete the AcoustiCurve folder. All its files are
in there.

During a test there is also an entry in Windows' sign-in list, which goes when your fans are back. [How your fans stay
safe](safety.md#the-entry-in-windows-sign-in-list) says how to remove it if a test ended badly.
