# FXEmpire Social Engine

A small automated system that turns FXEmpire's weekly **economic calendar** and its **analysts' articles** into a ranked, scheduled and checked week of social content for active traders, and stops at a human editor before anything goes out.

Built by [Idan Diva](https://www.linkedin.com/in/idan-diva/) for the *AI-first Social Media Manager* home assignment. **Results page:** see the GitHub Pages link in the repo's About section.

## The flow

| # | Step | Worker | What it does |
|---|------|--------|--------------|
| 1 | Ingest | code | FXEmpire calendar API for the week + every forecast article from the last 7 days (full text) |
| 2 | Rule filter | code | Removes holidays, untracked economies, auctions, minor speakers and low-impact releases; merges companion releases into one event. Every cut has a rule id |
| 3 | Rank | Gemini 3.8 Flash → 3.6 Flash → 3.5 Flash-Lite | Scores each event against this week's market story; tiers hero / support / skip. Code enforces caps and an instrument whitelist |
| 4 | Fact brief | code + Gemini | Code shortlists related articles; the model extracts facts with exact quotes; code drops any fact whose quote isn't in the article |
| 5 | Schedule | code | Applies `config/channels.yaml`: Tiger video the day before, X preview T-90, pre-approved reaction T+3, LinkedIn next morning |
| 6 | Write | Gemini 3.6 Flash → 3.5 Flash-Lite | X preview + 3 scenario reactions for every event; 45-second Tiger script for hero events |
| 7 | Code checks | code | Unsourced numbers, length, banned advice words, `{ACTUAL}` slots, script word count |
| 8 | Critic | Gemini 3.8 Flash → 3.1 Flash-Lite (never the writer's model) | Reviews accuracy, framing, compliance, platform fit; proposes a fix that code re-checks |
| 9 | **Human approval** | editor | The only gate before anything is public |
| 10 | Publish & measure | scheduler + human | Not connected in this prototype, by design |

Models are tried in that order; when a free daily quota runs out the next one answers, and every call records the model that actually answered (`runs/<run_id>/llm_calls/`).

## Run it

```bash
pip install -r requirements.txt
python src/run.py --mock          # offline plumbing test (fixture data, canned model answers)
GEMINI_API_KEY=... python src/run.py   # live run for next week
python src/build_site.py          # results page -> site/
```

In GitHub, `.github/workflows/weekly-run.yml` runs every Sunday 17:00 UTC, commits the run to `runs/` and publishes the page.

## Where things are

- `prompts/` — every prompt, exactly as used (the hash in each model-call record identifies the version)
- `config/` — filter rules, instrument whitelist, posting playbook, brand voice
- `src/` — one file per step; `run.py` is the orchestrator
- `runs/<run_id>/` — everything a run saw and produced: inputs, each step's output, the log, and every model call with prompt, model, tokens and raw answer
- `docs/` — notes on what went wrong and the Day-30 review

No social accounts are connected and nothing is posted.
