### The ranking model called China's +5.2% PPI "deflation", in 5 of 6 runs and across 2 models. A prompt rule did not stop it. A code check did.

**What it wrote.** In run 1, for China's November inflation data, the ranking model (gemini-3.8-flash) wrote *"Chinese deflationary pressures directly dictate sentiment…"* and told the writers to watch *"Headline CPI YoY against 0.6% and PPI deflation."* The calendar line it had been given said **PPI YoY: forecast 5.2%, previous 5.7%**. Producer prices are still rising, so nothing in the data says deflation. In the same run it also called four calendar forecasts "consensus" (e.g. UK GDP *"versus 0.1% consensus"*). FXEmpire's calendar shows a forecast, not a survey of economists.

**How I noticed.** I read the ranking against the exact calendar lines the model was given (`runs/…105126Z/02_ranking.json`). At that point the code checks only looked at finished posts. But the ranking's "why" sentence goes into the fact brief and into both writing prompts, so the error would have reached the X post and Tiger's script, worded as the house view.

**Why it happened.** Asked to judge, the model reached for a familiar story ("China = deflation") instead of reading the numbers in front of it.

**What I changed** ([commit](https://github.com/idandiv/fxempire-social-engine/commit/c7f39fa)):

1. Code now computes each release's direction and prints it next to the numbers, e.g. `[forecast lower than previous; both positive]`, so the model never has to infer it.
2. A rule in every prompt says wording must agree with that bracket, and forecasts are called "forecast", not "consensus".
3. A code check reads the ranking text. If it says "deflation" while every year-on-year CPI/PPI forecast is positive (or "contraction" with positive GDP), it flags the event for the editor and does not pass the sentence on to the writers.

**Did it work?** Only partly, and that is the lesson:

| Run | Ranking model | What it wrote about China | Caught |
| --- | --- | --- | --- |
| 1 | gemini-3.8-flash | "deflationary pressures… PPI deflation" | No: no check yet |
| 2 | gemini-3.8-flash, prompt v2 | "deflationary pressures or rebounds" | Yes, by code |
| 3 | gemini-3.6-flash | "reflect deflationary pressures in China" | Yes, by code |
| 4 | gemini-3.6-flash | "deflationary or inflationary pressures" | Yes, by code |
| 5 | gemini-3.5-flash-lite | no deflation wording | Nothing to catch |
| 6 | gemini-3.6-flash | "assess deflationary pressures" | Yes, by code |

"Consensus" disappeared as soon as the prompt rule was added. "Deflation" did not. **A rule in a prompt lowers the error rate. Only a check in code makes the error visible every single time.** Hence the design: code checks wherever a mistake would be costly, and the model only where judgement is needed.

### A second one, caught at the human check

Reviewing run 5 as the editor, I found the Fed video, which the schedule publishes **the day before**, saying *"today"* and *"the decision lands in just a few hours"*. It also presented last week's DXY level as the current price (*"DXY sitting near 105.16"*). Neither the code checks nor the critic could catch this, because neither knew when the piece goes out. The fix ([commit](https://github.com/idandiv/fxempire-social-engine/commit/c3fbf75)): the writer and the critic now get the publish time and the date of every fact, and a code check flags same-day words on content published on an earlier day. In run 6 the script says *"Tomorrow's Fed decision"* and *"hit 105.16 last week"*, and the critic flagged a dated gold price on its own.

### Things that broke on the way (not AI judgement, but real)

| Run | Problem | Fix |
| --- | --- | --- |
| 1 | 2 minutes per call (~2,500 "thinking" tokens each): the job hit GitHub's 40-minute limit | Low thinking level for writing steps; job limit raised |
| 1 | Article text full of `â€™`: pages are served without a charset | Decode as UTF-8 explicitly |
| 2–3 | gemini-2.5 models are closed to new keys; free daily quota of 3.8/3.6 Flash ran out | Model routing with immediate fallback; every call records the model that actually answered |
| 3–4 | Flash-Lite returned a JSON array, and once a bare number inside the facts list | Shape validation with one retry; malformed items dropped and logged |

All six runs are in the repository under `runs/`, each with a `note.txt`.
