# Sharing results: a picture, no uploads

Date: 2026-12-28. Status: recommendation, nothing decided or built. Not legal advice.

## Recommendation

**Let the app make a square picture and a few lines of text, both on the user's own PC. Host nothing.** People post in
Reddit, Discord and forums, which already store pictures and moderate them.

| Stage | What | Effort | Risk |
| --- | --- | --- | --- |
| **1. Next small version** | On Results: **Copy picture**, **Save picture**, **Copy as text**, after a preview. One result, or an unfinished one | Small: one QML card drawn from the page's own rows and sentences, saved with Qt | Low. Copying has to be tried on Windows, with Discord and a browser |
| **2. The version after** | **Before and after**: two speeds of one fan, out of one test. The user chooses both | Small to medium: the rules below, and tests for each | Medium: a wrong "quieter" costs trust. First test one fan several times on real PCs, to learn how far results differ by themselves |
| **3. Only if people ask** | A static page on GitHub Pages that opens a results file in the browser and uploads nothing | Medium: a second drawing of the results, kept in step with the file format | Low. It can go away without breaking a posted picture |
| **3. Only if people ask** | Whole PC before and after, or two tests after changing a fan | Large: a new recording, or a check that nothing else changed | Medium to high |
| **Not** | Upload service, accounts, ranking, comparison between PCs, score, QR code, data hidden in the picture | | |

**Domain and GitHub Pages for uploads: not a good idea.** GitHub Pages only serves files and cannot receive any. Uploads
need a second service with storage, and one person would then answer for what strangers put there. A domain alone is
harmless, about US$10 to 14 a year, but stage 1 does not need it.

## The cards

Made-up data, and each card says so. Source: [card.html](sharing/card.html), rendered with [render.sh](sharing/render.sh).

| Card | Dark | Light |
| --- | --- | --- |
| One result | [result-dark.png](sharing/result-dark.png) | [result-light.png](sharing/result-light.png) |
| Before and after | [before-after-dark.png](sharing/before-after-dark.png) | [before-after-light.png](sharing/before-after-light.png) |
| Unfinished and unclear | [unfinished-dark.png](sharing/unfinished-dark.png) | [unfinished-light.png](sharing/unfinished-light.png) |

![One result](sharing/result-dark.png)

- **1080 x 1080, no transparency, a thin edge.** Reddit's feed shows a copy at most 1080 wide [1], so nothing is lost there.
  A square also stays large in a chat that limits the height. The edge separates the card from a page of its own colour.
- **The answer is the largest text**, then what to do, then the speed strip that people know from the app. The smallest
  text is 33 px, which is 11 px when the card is 360 px wide.
- **Checked** at full size, and at 360 px as a WebP of quality 75, on dark and on light. All text could be read. After the
  first look, the before/after chart became larger and its dashes stronger, and the small strips became larger. Amber and
  teal pass the colour blindness check on both backgrounds (18.0 and 16.6, where 8 is enough).
- **No dB on a single result.** A number there invites "mine is only 12". dB appears only as a difference within one test.
- Still open: the address on the card, more than four fans (name those with a problem and count the rest), long fan names.

**Text to paste**, 239 characters, so it also fits in a post on X (280 [2]). It has no table: Reddit draws Markdown tables
[3], but Discord's formatting guide [4] mentions none. It can also serve as the alt text, which the user has to paste.

> Rear exhaust hums at 45 to 55 %. Keep it at 40 % or below, or at 60 % or above.\
> Front intake pulses from 40 % up. CPU cooler and Top exhaust do not hum.\
> Measured with AcoustiCurve and a webcam. Loudness compares the speeds of this PC only.

## What may be compared

**A second sound test after changing the curves shows the same picture as the first.** The test sets the speeds itself, so
it measures the fan and not the curve. What tuning changes is the speed at which a fan runs. Both speeds are already in
one test: same microphone, place and room, minutes apart. That is the honest before and after, and it needs no new
recording. The results file has no field for the speed the fan ran at before, so the user chooses both.

| Case | The card may say |
| --- | --- |
| Both speeds measured in one test | "11 dB quieter at 40 % than at 50 %", in whole dB |
| The room hides the new speed | "At least 12 dB quieter": the app knows only how loud it is at most |
| The room hides the old speed | No number |
| Less than 3 dB apart | "About as loud". 3 dB is what the app already allows between two recordings (`_CHANGED_DB`) |
| Windows may have filtered the microphone (shared mode) | Only where it hums, no dB |
| The microphone or the room changed between parts of the test (`loudness_compares` is false) | Only where it hums, no dB between those parts |
| Two tests, for example after replacing a fan | No dB for now. Later, only if microphone, its mode and calibration are the same, the user confirms that nothing was moved, and the room and a fan that was not changed are each within 3 dB of the first test |
| Another microphone, place or room, or air conditioning in one test only | No dB |
| Two people's PCs | Never |

**What before/after should show:** the same fan at the old and the new speed, and whether it hums at each. The whole PC at
idle is what people care about most, but the app does not measure it. It would need one recording with each set of curves,
at the same load. A count of "hums avoided" is a score; the sentence about the hum says more.

**The card must never say** dB(A) without a calibrated microphone, "silent", "twice as quiet", "X % quieter", that the whole
PC is quieter when one fan was compared, or that temperatures stay the same. The before/after card says that temperatures
were not compared, because a slower fan cools less.

Why so strict:

- Of 192 phone sound apps, NIOSH found 4 within 2 dB(A) of a reference meter [5]. In one of its studies, two apps were
  about 13 dB off [6]. An ordinary microphone in this app is not calibrated either.
- Comparing one situation with another is far safer if the device and its place stay the same [6].
- Reviewers who compare different products control the rest: Gamers Nexus measures at 1 m in a chamber with a 14 dBA
  noise floor [7], Hardware Busters in one below 6 dB(A) [8].
- About 1 dB is the smallest change people hear [9]. Decimals would claim more than the test knows.

## What people share

| Example | How it is shared | Lesson |
| --- | --- | --- |
| Speedtest | Makes a picture of a result, with buttons for other sites [10] | Few numbers and one name, understood without the app |
| CrystalDiskMark | Copy as text, save as text, save as picture, dark and light themes [11] | Closest to stage 1. No account or server |
| 3DMark | Online results that others can search and compare [12] | Works because everyone runs the same test. Ours depends on room and microphone |
| CapFrameX | Uploads a recording and gives an ID to share [13] | Useful to experts. It needs a service that somebody runs |
| PCPartPicker | A button that makes a table for Reddit; people often ask why it breaks when pasted [14] | Text must survive the wrong editor: short lines, no table |
| HWiNFO | People ask how to get a long sensor page into one screenshot [15] | Do not make people crop a window |
| Cinebench | Someone worried about 1180 points on a fast processor; the answer was that versions have different scales [16] | A bare number gets misread. Say what it compares with |
| UserBenchmark | Banned in r/intel, whose moderators said its posts only made drama [17] | No ranking and no overall score |
| Strava | Three figures and a map or a photo; hidden details stay hidden [18] | Show little. Respect what was hidden |

Bars that do not start at zero make differences look larger, even to people who were warned [19]. The strip starts at the
quiet room. dB is a logarithmic scale, so the card says "taller is louder" and never "twice as loud".

## Formats and where they survive

| Place | Pictures | Data inside a PNG |
| --- | --- | --- |
| Reddit | Feed copy 320, 640 or 1080 px wide, as lossy WebP in Chrome. The upload keeps a PNG's pixels [1] | A user reports that it is removed [20] |
| Discord | Up to 20 MB for free accounts; alt text can be added [21]. The preview is a separate WebP [22] | Sources disagree: users reported in 2023 that it was removed [23], a 2026 guide says it is kept [24] |
| X | JPEG, PNG, GIF, WebP, up to 5 MB [25]; alt text up to 1,000 characters [26] | Not found |
| GitHub | PNG, SVG and others up to 10 MB; HTML and other files up to 25 MB [27] | Not found |

| Format | Verdict |
| --- | --- |
| **PNG** | Yes. The cards are about 95 KB |
| **Clipboard** | Yes, the quickest way into Discord and Reddit. Without transparency, which other Qt programs report losing on Windows [28] |
| **Text** | Yes. It can be searched, quoted and read aloud |
| **Results file** | Already saved. Good for bug reports. It holds full device names and the time, so it is not for casual posts |
| SVG | No. It depends on the reader's fonts, and few of these sites take it |
| HTML file | No. Few places show it, and people rightly distrust a stranger's HTML |
| Data in the PNG | No. It gets lost, and it is there without being seen |
| QR code | No. A link with the data needs a code 89 modules wide: at 200 px that is 2 px a module, and less than 1 px on a phone's copy |

**Data in a link.** Tried with four made-up fans: what a page needs takes about 410 characters as compressed JSON, or 170
packed. The whole file would take about 3,200, and real files compress less well. The part after `#` is not sent to the
server [29], and a Discord message holds 2,000 characters [30], so it would fit. But whoever has the link has the data, and
an old link needs a page that can still read it.

## Privacy

| Item | On the card |
| --- | --- |
| Names of fans | Yes, shown in the preview. A tick box turns them into "Fan 1, Fan 2". People can type anything in FanControl |
| Microphone | Only its kind: "a webcam". The model or a name such as "Anna's headset" never |
| Date and time | No. Offer the month later if people ask |
| PC name, user name, folder, hardware list, temperatures | No |
| File name | `AcoustiCurve result.png`, without a date or user name |
| Metadata | None. The example files hold only the picture itself (IHDR, IDAT, IEND). Test the app's own file the same way |
| Sending | Never by the app. The user pastes the picture. The README's "does not use the internet" stays true |

## Hosting

| Option | Cost | Abuse and moderation | Privacy law | Upkeep, and what if it stops | Value |
| --- | --- | --- | --- | --- | --- |
| **None: picture and text** | 0 | Where it is posted | Nothing reaches the project | None. Pictures live on | High |
| Static page, file opened in the browser | 0 on GitHub Pages | None: nothing is stored | GitHub logs visitors' IP addresses [31]; say so on the page | Low. The app still opens the file | Medium, for helpers |
| The same, data in the link | 0 | Very little. Treat names as text, or a link could carry a script | As above | Old links must stay readable | Medium |
| Gallery by issue form or pull request | 0. Issue forms have an upload field, PNG up to 10 MB [32] | The owner reads every post | Public, under a GitHub account; people will ask for removal | Steady work. Posts remain on GitHub | Low: results of different PCs do not compare |
| Own service, such as Cloudflare Workers and R2 | Likely 0 at first: 100,000 requests a day [33] and 10 GB [34] free, then from US$5 a month. R2 needs a subscription | High: any picture, by anyone, at any hour | The most: see below | High. Every shared link dies with it | Little more than Reddit |
| Someone else's picture host | 0 | Theirs | Theirs | Out of our hands: Imgur has been closed to the UK since 30 September 2025 [35] | Low |

**What an upload service would bring:**

- **GDPR** reaches a service outside the EU if it means to serve people there. Being reachable is not enough by itself [36],
  [37]. IP addresses can be personal data [38]. Expect a privacy notice, deletion on request, and perhaps a representative
  in the EU [39].
- **Australia's Privacy Act** leaves out most businesses with a turnover of A$3 million or less [40].
- **Australia's new digital duty of care** has no such general exception. It passed on 25 November 2026, takes effect on
  2 December 2027, and asks whoever is responsible for an online service for risk assessments and suitable measures. It
  also names designated internet services, which many websites are [41]. Get advice before running anything that takes
  uploads. Whether a page without uploads has duties under it was not settled here; it has little to assess.

**GitHub Pages' limits:** sites up to 1 GB, 100 GB of traffic a month and 10 builds an hour as soft limits, no online shop or
commercial service [42]. A project page with a viewer fits easily.

**A domain** is worth it for one thing: a short address that can be printed on the card and stays the same if the project
moves. Renewal at Cloudflare, by a price list of 1 December 2026: .page US$10.20, .com 11.17, .org 11.20, .dev 12.20,
.app 14.20 a year [43]. It is a promise for many years: if it lapses, somebody else can buy it, and old pictures lead to
them. Verify it with GitHub, which protects against a takeover [44]. A free GitHub organisation with the project's name also
gives an address without a person's account in it.

## For the owner to decide

1. Build stage 1 for the next small version? Recommended: yes.
2. Which address goes on the card: none, the repository's, or a domain? Recommended: the repository's, under an organisation
   with the project's name. Buy a domain only if you want to keep it for years.
3. Fan names on the card by default? Recommended: yes, with the preview and the tick box.
4. Before and after from one test only, for now? Recommended: yes.

## Not verified

- No upload was tried. What sites do to pictures comes from the sources and may change.
- How Reddit's app and X crop pictures: no reliable source was found. A square is a cautious choice.
- Alt text on Reddit, and what X and GitHub do with data inside a PNG.
- How much two tests of an unchanged PC differ. The 3 dB come from the code, not from a series of tests on real PCs.
- Year-in-review cards: only search results were seen, nothing solid on why people post them. Left out.
- The cards were drawn by Chromium, not by the app. The 360 px check was made on a computer, not on a phone.
- Sources 6, 14 to 17, 20, 23, 24, 28, 30 and 43 are forums, blogs or price lists. For 12, 14, 15, 28 and 30 only the
  search result was read, not the page.

## Sources

1. [Reddit's copies and uploads, measured October 2026](https://www.getbellevue.com/blog/does-reddit-compress-images/)
2. [X: counting characters](https://docs.x.com/fundamentals/counting-characters)
3. [Reddit: formatting guide](https://support.reddithelp.com/hc/en-us/articles/360043033952-Formatting-Guide)
4. [Discord: Markdown](https://support.discord.com/hc/en-us/articles/210298617-Markdown-Text-101-Chat-Formatting-Bold-Italic-Underline)
5. [NIOSH: sound level meter app](https://www.cdc.gov/niosh/media/pdfs/NIOSH-Sound-Level-Meter-Application-app-English.pdf)
6. [Studies of phone noise meters, summarised](https://snaproomscore.com/blog/phone-noise-meter-accuracy)
7. [Gamers Nexus: case charts and method](https://gamersnexus.net/megacharts/cases)
8. [Hardware Busters: how fans are tested](https://hwbusters.com/cooling/how-we-test-fans-airflow-bench-noise-chamber/)
9. [Britannica: just noticeable difference](https://www.britannica.com/science/intensity-just-noticeable-difference)
10. [Speedtest: previous results and sharing](https://www.speedtest.net/help/guides/where-can-i-see-my-previous-speedtest-results)
11. [CrystalDiskMark: main menu](https://crystalmark.info/en/software/crystaldiskmark/crystaldiskmark-main-menu/)
12. [3DMark: search results](https://www.3dmark.com/search)
13. [CapFrameX: features](https://www.capframex.com/features)
14. [r/buildapc: PCPartPicker tables](https://www.reddit.com/r/buildapc/comments/b37ge9/how_do_you_get_a_table_format_when_outputting_a/)
15. [HWiNFO forum: screenshot of the sensors page](https://hwinfo.com/forum/threads/is-there-a-screenshot-option-for-sensors-page.8917/)
16. [Tom's Hardware forum: a Cinebench score of 1180](https://forums.tomshardware.com/threads/cinebench-makes-my-cpu-temp-immediately-jump-to-100-c-and-gets-a-1180-score-on-12900k.3835229/)
17. [r/intel: UserBenchmark is banned](https://www.reddit.com/r/intel/comments/g36a2a/userbenchmark_has_been_banned_from_rintel/)
18. [Strava: sharing activities](https://support.strava.com/en-us/articles/15401840-sharing-your-strava-activities)
19. [Yang and others: truncating bar graphs persistently misleads viewers](https://www.sciencedirect.com/science/article/pii/S2211368120300978)
20. [r/StableDiffusion: PNG uploads to Reddit](https://www.reddit.com/r/StableDiffusion/comments/151ctdz/comfyui_help_with_png_file_uploads_to_reddit_with/)
21. [Discord: file attachments](https://support.discord.com/hc/en-us/articles/25444343291031-File-Attachments-FAQ)
22. [A test of Discord uploads with a JPEG, September 2026](https://metadataremover.ai/research/does-discord-remove-photo-metadata)
23. [r/discordapp: PNG metadata is removed](https://www.reddit.com/r/discordapp/comments/12800f7/discord_is_stripping_metadata_out_of_png_images/)
24. [MetaClean: Discord and EXIF](https://metaclean.app/blog/does-discord-remove-exif-data)
25. [X: media best practices](https://docs.x.com/x-api/media/quickstart/best-practices)
26. [X: image descriptions](https://help.x.com/en/using-x/write-image-descriptions)
27. [GitHub: attaching files](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/attaching-files)
28. [Qt forum: PNG with transparency on the clipboard](https://forum.qt.io/topic/116022/copying-png-with-alpha-channel-to-the-clipboard-is-not-working-on-windows-how-can-i-fix-this)
29. [MDN: URI fragment](https://developer.mozilla.org/en-US/docs/Web/URI/Reference/Fragment)
30. [Discord's character limit](https://typecount.com/blog/discord-character-limit)
31. [GitHub Pages: data collection](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages#data-collection)
32. [GitHub: form schema, upload](https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/syntax-for-githubs-form-schema#upload)
33. [Cloudflare Workers: pricing](https://developers.cloudflare.com/workers/platform/pricing/)
34. [Cloudflare R2: pricing](https://developers.cloudflare.com/r2/pricing/)
35. [Imgur: access in the United Kingdom](https://help.imgur.com/hc/en-us/articles/41592665292443-Imgur-access-in-the-United-Kingdom)
36. [GDPR, Article 3](https://gdpr-info.eu/art-3-gdpr/)
37. [GDPR, Recital 23](https://gdpr-info.eu/recitals/no-23/)
38. [GDPR: personal data](https://gdpr-info.eu/issues/personal-data/)
39. [GDPR, Article 27](https://gdpr-info.eu/art-27-gdpr/)
40. [OAIC: small business](https://www.oaic.gov.au/privacy/privacy-guidance-for-organisations-and-government-agencies/organisations/small-business)
41. [Allens: Australia's digital duty of care, December 2026](https://www.allens.com.au/insights-news/insights/2026/12/australias-digital-duty-of-care-is-here-what-the-bill-means-for-online-services/)
42. [GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)
43. [Cloudflare domain prices, December 2026](https://costgoat.com/pricing/cloudflare-domains)
44. [GitHub Pages: verifying a domain](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/verifying-your-custom-domain-for-github-pages)
