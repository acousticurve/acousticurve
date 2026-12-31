---
name: explain-results
description: Use when somebody asks what an AcoustiCurve sound test or cooling test found, which fan hums, pulses or is loudest, how loud a PC is in dB or dB(A), what "inconclusive", "masked" or "predicted" means, or which new fan curves to pick.
---

# Explain AcoustiCurve results

Read `get_sound_result` and `get_cooling_result`. Start with the answer in one sentence, then what to do about it, then
what the test does not tell. Use the sentences in `text`: they are the ones that the person sees in the window.

## Sound test

| In the result | It means | What to do |
| --- | --- | --- |
| hums at 45 to 55% | One tone is much louder at these speeds than around them | Avoid these speeds. New curves can skip them, no new fan is needed |
| hums at every speed | Another speed does not remove it, though slower is usually quieter | Check whether the fan is mounted firmly and whether something touches it. The app does not know the cause |
| pulses | Two fans run at almost the same speed, so the sound gets louder and quieter in a rhythm | Run them at different speeds. Two fans on one splitter need separate headers for that |
| no hum found | This microphone found none in this room | Nothing. It is not proof that the fan is silent |
| inconclusive | The recordings do not tell. The reason is in `why_inconclusive` | Test again when it is quieter, or with the microphone closer |
| masked by background noise | The fan was not measured at these speeds. It is at most as loud as the room | Do not say that it is quiet or free of hums there |

**"dB above background noise"** compares speeds and fans within one test. It cannot be compared with dB(A), with a sound
level meter, or with another room, PC or test.

**dB(A)** is there only if `estimated_dba` has a number, and then it is an estimate. Otherwise say that this test does not
tell it, and do not work it out from other values.

**"Loudest"** is meant at the microphone. A fan closer to it measures louder, so it can be different where the person sits.
Differences below 3 dB mean about as loud, and `loudest` is then empty. If `levels_compare_between_fans` is false, do not compare fans at all.

The test measures sound. It does not tell whether a fan is worn out, or which one to buy.

## Cooling test

- `warmer_by_c` is how much warmer a part got with this one fan at `with_this_fan_at_percent` than at
  `than_with_this_fan_at_percent`. All other fans ran at `with_the_other_fans_at_percent` both times. Do not compare the
  degrees of two results if any of the three numbers differs. A fan that cannot run much slower than the others was
  measured at 100% instead: then the second number is 100 and the third is 60 or 80. A fan that makes no part warmer can
  run slowly.
- `above_the_limit` means that a part got too warm with this fan at `at_percent` and the other fans at
  `with_the_other_fans_at_percent`. With the others faster, the fan may do at this speed.
- `new_speeds_tried_together` false means that nobody has tried these speeds together yet. Do not call them safe.
- `load_percent` below 100 means that a part got above its limit at full load with all fans at 100%, so the test used less.
  A load of 0 was left out. More load than that, as in a demanding game, was not measured. Say so.
- `a_few_busy_cores` is about the CPU load on only a few cores, as many games use the CPU. On some CPUs that is hotter than
  a load on all cores. If `text` is not empty, the CPU gets to its limit then even with all fans at 100%. No fan or curve
  can prevent that, so do not suggest faster fans. A higher limit makes the fans quieter in such games, if the person
  wants that and the app allows it. "Not tested." says nothing either way.
- `finished` false means that conclusions are missing. Say what is left.

## New curves

- Temperatures are **predicted** for the load of the test. A game was not measured, and a heavier load or a warmer room gives
  other temperatures. A part without a prediction is not covered: name it.
- The change in dB is **calculated**, against all fans at full speed. It is dB, not dB(A), and says nothing about today's
  curves.
- Under full load, a part can get as warm as its limit: that is what a limit means. Above it, the fans that cool this part speed up to 100%. If that is not enough, all fans do.
  For cooler parts, the person sets lower limits in the window, and the new speeds are checked again.
- `tried_together_under_load` false means that the person cannot save these curves yet: the speeds have to be checked first.

For real temperatures, the person uses the PC as usual, and you read `list_temperatures` meanwhile.
