# Which questions AcoustiCurve should ask about fans

Research by an agent, 2026-12-28. Input to the design, not a decision. "Piece 1 should store" was acted on where the
data cannot be rebuilt from the saved spectra.

**Short answer.** Ask two things up front: what each header drives, and what the user is willing to change. Ask everything else only when a measurement makes it relevant. Fan size, which the owner suggested, did not earn a place. The number of fans on a header did, but as a confirmation of what the app hears.

**One gap needs a fix in piece 1, because raw audio is not kept.**
- Beating between near-identical fans mostly happens closer together than the current code can separate.
- I ran `find_tones`, `find_series` and `measure_loudness` on synthetic 8 s recordings: two equal 9-per-revolution tones, 700-1700 rpm.
- Fans up to 2.5 % apart came out as one series. Two series appeared only from 3 %.
- 3 % at 1500 rpm is about a 7 Hz beat. Noctua says 7.5 Hz is already too fast for most listeners to notice.
- When the tone dominated the recording, 8-11 of 11 steps between 0.3 % and 5 % apart were marked **unsteady**. The sweep would keep retaking them.

Evidence labels: **[M]** measurement or paper, **[V]** manufacturer document, **[I]** my inference from physics or the design.

## What a symptom can tell you

| Heard | Likely cause | Reliability |
|---|---|---|
| Tone at blades × speed | Normal blade noise | High [M] |
| Tone swelling a few times a second | Two fans at nearly equal speed. Rate = blades × rpm difference ÷ 60 | High if the swelling itself is measured [M, V]. Two series alone are not proof: one parallel-fan study found no modulation [M] |
| Strong multiples of the blade tone | Something close to the air-inlet side | Medium [M]. A 1985 study found one guard raised the 4th multiple by nearly 10 dB |
| Hum peaking at the **same Hz** at different speeds, or from different fans | Case or mount resonance | Medium [I] |
| Hum tied to one fan's own speed | The fan's blades or frame | Medium. HWCooling blames the Arctic P12's rumble on flexible blades [M] |
| Fixed pitch at some speeds | Rattle, motor or electronics | Low; the microphone cannot separate these [I] |
| Broadband rise or scraping | Dust, wear or cable contact | Low without an earlier recording [I] |

A resonating panel vibrates at the frequency driving it. It therefore appears as a **speed-following** tone that peaks at one Hz, not as a "fixed" tone [I].

## The questions

### Per header (at most 6)

| # | Wording and choices | How to find out | Skip or pre-fill | What it changes |
|---|---|---|---|---|
| 1 | **"What does this header run?"** Case fans / CPU cooler fans / Radiator fans / Liquid-cooling pump / Fan hub or controller / Nothing / Don't know | A button speeds this header up for 5 seconds | Pre-fill from the name and rpm; must be confirmed | **Safety:** pump exclusion, stopping, minimum speed, guard temperature. "Don't know" means never stop it and never advise moving it |
| 2 | **"We hear two fans on this header. Is that right?"** Yes, two / Only one / Three or more / Don't know | Follow the cable; look for a splitter or a fan plugged into a fan | Pre-filled; ask only on two series or swelling, or before adding a fan | Whether the second series belongs to this header; beating advice; current sum |
| 3 | **"Are those fans the same model?"** Same / Different / Don't know | Compare the hub labels | Ask only after question 2 confirms several fans | Offset the speeds (same) or separate the fans (different) |
| 4 | **"What is right in front of the side where air goes in?"** Grille, mesh or filter within a finger's width / Radiator or heatsink / Open space / Don't know | Hold a strip of tissue near the fan: it is pulled towards the inlet | Ask only when blade-tone multiples are strong | Spacer or grille advice |
| 5 | **"How many amps does each fan's label say?"** Number / Don't know | Hub label, e.g. "12V 0.20A" | Ask only before adding fans to a header | **Safety limit.** "Don't know" means no advice to add a fan |
| 6 | **"How many holes does the fan's plug have?"** 3 / 4 / Don't know | Look at the plug | Ask only if rpm barely changes with percent, or the fan cuts out early | DC or PWM setting advice |

### Once per PC (at most 3)

| # | Wording and choices | When | What it changes |
|---|---|---|---|
| A | **"What are you willing to change?"** Settings only / Move plugs / Buy small parts / Replace fans / Don't know | Up front; skippable | Which advice is shown |
| B | **"These headers look unused: … Is one free?"** Yes / No / Don't know | Before "move a fan"; pre-filled from 0 rpm | Move the plug, or use an in-line slow-down adaptor |
| C | **"What maximum current does your motherboard manual give for that header?"** 1 A / 2 A / 3 A / Don't know | Before adding load to a header | **Safety limit.** "Don't know" means assume 1 A |

Limits really do vary [V]:
- The ASUS board I checked gives 1 A on every header, including the pump header.
- A Gigabyte board gives 2 A.
- MSI boards give 1 A (system), 2 A (CPU) and 3 A (pump).

**One guided check instead of a mounting question:** "Press firmly on the side panel while we hold the noisy speed." The microphone judges the result.

### Rejected

- **Fan size:** changes no analysis step or limit. It matters only when buying a replacement.
- **Blade count:** measured as the order.
- **Brand or model:** hard to find and needs a database. Question 3 covers the useful part.
- **Intake or exhaust:** the cooling test measures the effect, and question 4 covers the noise side.
- **Bearing type and orientation:** users rarely know, and it would not change the advice.
- **Fan age:** a repeat measurement is better evidence.
- **DC or PWM mode:** infer it from rpm against percent, then ask question 6.
- **Case model, panel material:** the press check is more direct.
- **Noise preference:** changes curves, not hardware advice.
- **Reverse-blade fans:** rare, and the effect on noise can go either way.

## Advice rules

| Trigger | Answers needed | Advice in plain words | Confidence | Risk or caveat | Check afterwards |
|---|---|---|---|---|---|
| Swelling tone on one header | 1, 2, 3, A, B | "Two fans here run at almost the same speed and pulse against each other. Move one to its own header and we'll run it 50-100 rpm slower." | High if swelling is measured | Some headers share control: ASUS CPU_FAN and CPU_OPT do. Never move the only CPU fan or a pump | Move only the new header and confirm only that fan responds; repeat the sweep; swelling gone |
| Same, no free header | 1, 2, A | "Fit a slow-down adaptor to one of them." | Medium-high | That fan cools less and may not start at low speed | Repeat the sweep; check start speed and temperatures |
| Chosen curves put fans on two headers at nearly the same blade tone | None | No hardware change: offset one curve | High | Up to 200 rpm may be needed | Record both together |
| Two unrelated orders on one header | 2, 3, B | "Two different fans share this header, so one setting can't suit both. Give each its own." | Medium-high | Only one fan reports its speed | Each sweep shows one series |
| Hum at one speed range | None | Skip that range first | High | None | Repeat those steps |
| Same-Hz peak across speeds or fans, and pressing helps | 1, A | "The case is vibrating. Tighten the panel and fit rubber mounts or pads." | Medium; high if pressing drops it 6 dB | Gains vary by case | Repeat steps; peak falls |
| Same-Hz peak, pressing does nothing | 2, A | "This fan hums by itself. Avoid that speed, or swap it with another fan to check." | Medium | Swapping changes cooling | Does the hum follow the fan? |
| Strong blade-tone multiples | 4 | "The grille is too close to the fan. Add a 5 mm spacer on the intake side." | Medium | Can be slightly louder on slotted grilles and 140 mm radiators. Do not remove a filter without warning about dust, or a guard within reach of fingers | Repeat sweep; multiples and loudness fall |
| rpm nearly flat across percent | 6 | 3-hole plug: "Set this header to DC in the BIOS." 4-hole: "Set it to PWM." | High | Repeat FanControl's calibration afterwards | rpm now follows percent |
| 4-hole fan stops at a fairly high percent | 6 | "Set this header to PWM." | Medium-high | As above | Lower stop speed |
| Louder than an earlier sweep at the same rpm | A | "Clean the fan, holding the blades still. If that fails, replace it." | Low-medium | Needs a comparable earlier sweep | Repeat sweep |
| Fixed tone, confirmed | A | "Check for a loose cable or screw." | Low | Could be electronics | Tone gone on repeat |
| Too loud at the speed cooling needs | A | "A larger or additional fan could do this more quietly, if your case has room." | Medium | Check current and fit | Repeat both tests |
| Any advice that adds fans to a header | 2, 5, C | "These fans need X A; this header allows Y A. Use a SATA-powered hub." | High | An unpowered splitter adds no capacity. ARCTIC's hub reports only socket 1's speed | All fans start; full rpm reached |

- **Splitters:** they save headers but do not synchronise fans. Identical models on the same drive still run at slightly different speeds [M].
- **Before/after comparisons:** keep the microphone still and re-measure one untouched fan. If that fan changed by more than about 2 dB, reject the comparison [I].

## What piece 1 should store

1. **Swelling, per step and tone (urgent):** `modulation_rate_hz`, `modulation_depth_db`, and any split peaks from a transform over the whole recording. Compute them in `record()`.
2. **Steadiness:** save `spread_db`, not only `steady`. Add a "periodic" state so beating is not retaken as room noise.
3. **Series:** `_follow` finds them, but `FanResult` drops them. Store `order`, `run`, and for each step and multiple `freq_hz`, `level_db`, `excess_db`.
4. **Bad ranges:** `BadRange` holds only percent and rpm. Add `cause` (speed-following or fixed), `order`, `harmonic`, `peak_hz`, `peak_percent` and `above_trend_db`. Without `peak_hz`, case resonance cannot be recognised.
5. **Confirmed fixed tones:** those that make a speed bad are merged into `bad` and then lost. Keep them all with their `confirmed` flag.
6. **Context:** rpm minimum and maximum during each recording, other fans' rpm, room and reference levels, and date.
7. **Answers (later):** keyed by FanControl identifier, each with `source` (user, measured or assumed) and date.

`load_profile` rejects missing keys, so later additions need a new format version or optional fields.

## Prior art

- **fancontrol-mcp** is the closest. It asks for goal, room, case, position, direction, size, model, fans per header, cooler and PWM/DC mode. It uses them for curves and airflow, not acoustic diagnosis.
- **FanControl** documents sensor pairing and calibration (start, stop, rpm against percent).
- **Argus Monitor** expects the right fan type or BIOS setting and warns about low speeds.
- **Noctua and NZXT** guides have users add up fan currents against the header limit. Noctua also covers speed offsets.
- I found no tool that combines microphone measurements with hardware questions.

## Not verified

- How much rubber mounts or pads reduce noise; I found only forum opinion.
- Bearing wear or motor whine being recognisable with a desktop microphone.
- Sleeve-bearing orientation limits; my only source is a fan seller citing NMB.
- The 6 dB press-check and 2 dB comparison thresholds, which are my starting values.
- What FanControl's assisted setup, be quiet!, BIOS wizards, SPCR or Gamers Nexus ask. I did not find or read a source for these.
- The inlet papers cover older or automotive fans, and I read two only as abstracts. The MSI limits come from search extracts of its manuals.
- My beating test used clean synthetic tones, not real fans.

## Sources

**Papers and measurements**
- Two-fan beating (BYU, 2012): https://physics.byu.edu/docs/publication/623
- Parallel fans (2025): https://www.sciencedirect.com/science/article/pii/S0003682X25003445
- Inlet obstructions (Washburn and Lauchle, 1985): https://archive.org/stream/DTIC_ADA160579/DTIC_ADA160579_djvu.txt
- Upstream structures (2022, abstract): https://www.sciencedirect.com/science/article/pii/S0003682X22001116
- Distorted inflow (2016, abstract): https://www.sciencedirect.com/science/article/abs/pii/S0022460X16303650
- Arctic P12 review: https://www.hwcooling.net/en/arctic-p12-pwm-pst-the-most-famous-rumbling-fan-review/
- Reverse-blade fan review: https://www.hwcooling.net/en/asus-tuf-gaming-tr120-argb-reverse-a-nicer-look-yes-but-review/

**Manufacturers**
- Noctua, beating: https://noctua.at/en/nf-a14x25-g2-speed-offset-background.html
- Noctua, speed offsets: https://www.noctua.at/en/support/faqs/how-do-i-avoid-periodic-humming-noises-when-running-fans-side-by-side-or-in-push-pull
- Noctua, inlet spacers: https://www.noctua.at/en/expertise/tech/na-is1-performance-guidelines
- Noctua, several fans per header: https://noctua.at/en/support/faqs/can-i-connect-multiple-fans-to-one-fan-header
- Noctua, one speed signal per header: https://www.noctua.at/en/support/faqs/my-y-cable-is-missing-a-pin-at-one-of-the-two-connectors-is-it-faulty
- Noctua, 3-pin and 4-pin: https://noctua.at/en/support/faqs/can-i-run-noctua-3-pin-fans-on-4-pin-pwm-connectors-or-4-pin-fans-on-3-pin-connectors
- Noctua, fans that stop or fail to start: https://noctua.at/en/support/faqs/my-fan-is-not-working-as-intended-is-it-faulty
- Noctua, cleaning: https://noctua.at/en/support/faqs/how-should-i-clean-my-noctua-product
- NZXT, header power: https://nzxt.com/blogs/news/how-many-fans-per-motherboard-header
- ARCTIC hub: https://support.arctic.de/case-fan-hub
- ASUS manual: https://dlcdnets.asus.com/pub/ASUS/mb/LGA1700/TUF_GAMING_Z790-PLUS_D4/E20582_TUF_GAMING_Z790-PLUS_D4_UM_WEB.pdf
- Gigabyte manual: https://download.gigabyte.com/FileList/Manual/mb_manual_a620m-ds3h_2002_e.pdf
- MSI manual (extract): https://www.manualowl.com/m/MSI/B550-A-PRO/Manual/530296?page=36

**Tools and other**
- fancontrol-mcp wizard: https://github.com/huelsevoort/fancontrol-mcp/blob/main/docs/setup-wizard.md
- FanControl documentation: https://getfancontrol.com/docs/
- Argus Monitor: https://help.argusmonitor.com/mainboard/
- Bearing orientation (fan seller): https://www.proventofan.com/sleeve-bearing-vs-ball-bearing-fan/
