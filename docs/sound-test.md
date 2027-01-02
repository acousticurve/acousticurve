# Sound test

The sound test runs your fans one at a time from slow to fast, and finds the speeds at which they hum and how loud each
one is. Your [microphone](microphone.md) has to be set up first.

**The selected fans stop for minutes at a time.** Stay at your PC. [How your fans are protected](safety.md) says what
happens if it gets too hot or something goes wrong.

![The Sound test page while the second of four fans is measured at 50%. It shows the time left, the temperatures, and a bar for each speed that was measured.](pictures/sound-test-page-light.webp)

## Before you start

1. Close games and other demanding programs, and let the PC cool down.
2. Save your config in FanControl. Unsaved changes are lost when the test starts.
3. Turn off what makes a steady noise, such as an air conditioner.

## How long it takes

| Fans | Time |
| --- | --- |
| 1 | about 8 to 15 minutes |
| 4 | about 25 to 55 minutes |
| 6 | about 40 to 85 minutes |

The time depends on how often the PC needs to cool down. It can take longer if recordings have to be repeated because of
noise. The page shows the time left, which goes up if the PC needs more cooling breaks than expected.

## What happens in the test

Press **Start the sound test**, then stay quiet and leave the PC alone. After a short countdown:

1. **All selected fans run at full speed** for up to 2 minutes. This cools the PC and checks the microphone. You can still
   [move the microphone](microphone.md#position-it-while-the-fans-run) until the page says **Recording the fans**. If it is in
   a good place, you don't have to do anything. The page shows [what it hears](microphone.md#watch-the-check) and what it
   looks like so far. If you have checked the position before and neither it nor the input volume has changed, this is
   skipped while the PC is cool.
2. **They all stop,** and the background noise is recorded for 10 seconds. If the fans are barely louder than that, the
   app helps you find a [better microphone position](microphone.md#what-the-test-checks). It waits up to 10 minutes for
   you.
3. **Each fan runs from 20 to 100%** in steps of 5%, one at a time. The other selected fans are stopped.
4. Speeds with an unclear tone are recorded a second time.
5. **When the PC gets hot,** and at least every 5 minutes, all selected fans run at full speed for up to 2 minutes to
   cool it down. Then the test continues where it left off.
6. **After the last fan, two fans at a time run together** if they could make a
   [pulsing sound](results.md#a-pulsing-sound). This takes less than a minute per pair and usually no more than 3 minutes.
   **Skip this part** ends it and keeps all results.
7. The selected fans run at full speed briefly to make sure they all start. Then **your own settings are restored.**

A cough or a passing car is not a problem. The app detects the noise and repeats that recording, up to three attempts in
total.

## Stop and continue

**Stop the test** ends it and restores your fan settings. Results of finished fans are kept, and you can test the
remaining fans later. A fan that wasn't finished gets no result and has to be tested again from the beginning.

The Results page always opens at the end, even if the test stopped early. In that case it shows the reason, what to do
next and whether your fan settings were restored.

## Next

[Understand the results](results.md) explains what the app found and how to avoid a humming speed.
