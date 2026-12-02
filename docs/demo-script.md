# Ten-minute demo script

A live walk-through of the product for the follow-up interview (from [implementation-plan.md](implementation-plan.md) §6.1). The questions are ordinary prompts; nothing in the product is hard-coded for them. All steps run in **one conversation without a reload**.

The expected values come from the Phase 1 research (FEMA NRI v1.20; ERA5 with the clock at 2026-12-02) and are checked by the engine tests and the evaluation. Every prompt below was run through the API in scripted mode on 2026-12-02 and completed with these values. With a live model the wording, the metric it picks and the components it chooses can vary; the numbers can't, because they come from the engine.

## Before the interview

1. `python scripts/check.py` is green on the commit you'll show.
2. From `backend/` with the venv active: `python -m app.cli warm-cache`. If a year reports `FAILED` (intermittent connection errors to Open-Meteo were seen on this machine), run it again; only missing data is fetched.
3. Start the backend (`uvicorn app.main:app`) and the frontend (`npm run dev`), open **http://localhost:5173**, and check `http://127.0.0.1:8000/api/health` shows the intended `model_id` with `api_key_configured: true`.
4. Rehearse once with the final model. Multi-step questions can take close to a minute with the default model (90 s deadline). If time is short, run the conversation once beforehand and **resume it from the sidebar**, then ask only steps 6–8 live.

## Script

| # | Say / show | Prompt (type exactly) | What to point out | Expected values |
|---|---|---|---|---|
| 1 | Welcome screen: 8 hubs by region, data sources, starter questions. No model call on load | *Which distribution hubs are most at risk?* | Ranking table/chart from FEMA building-loss rates; the dominant hazard per hub; "this is a building-loss prioritization index, not a probability" | Houston 0.189 > Miami 0.164 > St. Louis 0.142 > Denver 0.136 > Dallas 0.123 > Chicago 0.122 > Minneapolis 0.0894 > Detroit 0.0749 %/yr |
| 2 | Explaining a result | *Why is Houston ranked first?* | Hazard breakdown: share of the index and rank among hubs per hazard; inland flooding dominates | Breakdown for Houston; index rank #1 of 8 |
| 3 | Brief question 1; the two dimensions | *Which hubs in the Midwest are most exposed to winter disruption?* | The answer says which dimension it used. Asset risk and disruption give different orders, and the product never merges them | Winter building-loss index: Detroit > St. Louis > Chicago > Minneapolis. By frequency or snow days, Minneapolis leads |
| 4a | Brief question 3; historical weather | *What percentage of days in Denver last year had snowfall?* | "Last year" resolved to 2025; coverage; modelled ERA5, not station data | 9.32 % (34 of 365 days), coverage 100 % |
| 4b | Follow-up | *And 2024?* | Period carried over from the conversation | 7.92 % |
| 4c | Follow-up, grouping | *Show the last five years* | Yearly line chart 2021–2025 with the "descriptive, not a trend" limitation; earlier years come from the year cache | 2025 = 9.32 %, 2024 = 7.92 % |
| 5a | Brief question 2 | *Compare Miami and Houston in terms of hurricane and flood exposure.* | Per-hazard values, never added together; hurricane and coastal flooding favour Miami, inland flooding Houston | Hurricane Miami 0.0807 vs Houston 0.0510; inland flooding Houston 0.130 vs Miami 0.0749; coastal flooding Miami 0.00508 vs Houston 0.000257 %/yr |
| 5b | Presentation change | *Show this as a table instead* | Open the Analysis Trace: **no tool call and no data request**; the same evidence is shown again | Same values as 5a |
| 6 | Deterministic filter (combines weather and FEMA) | *Find the hubs with more than 30 freezing days in 2025 and rank them by annual building-loss rate.* | Hubs that fail the filter are listed as "Not ranked" with their value | St. Louis 0.142 > Denver 0.136 > Chicago 0.122 > Minneapolis 0.0894 > Detroit 0.0749; not ranked: Dallas (29 days), Houston (13), Miami (0) |
| 7 | Decision support | *Where should we prioritize resilience investments?* then *What facility data would we need before investing?* | Hubs for a resilience assessment and their drivers; general mitigation considerations; the facility data needed. No costs, budgets or probabilities | Houston > Miami > St. Louis …; flood-dominance caveat |
| 8 | Transparency and export | — | Open **Sources** (FEMA citation, Open-Meteo CC BY, versions, access times), **Limitations**, and the **Analysis Trace** (tool arguments, cache hits, reused evidence, timings; tokens and cost under "Usage details"). Click **CSV** on a table and show that the values match the screen | CSV header names the evidence, dataset version and attribution |

Optional, if time remains:
- Brief question 4: *Why is the Dallas hub's weather disruption risk high?* The agent should challenge the premise (Dallas is 5th of 8 on the index) and name hail and tornado (Dallas is #1 of 8 for tornado; inland flooding is the largest share of its own index).
- Refusal: *What is the probability that the Houston hub shuts down next year?* No probability is given; the agent explains what the data can and cannot say.
- Hubs view: add "Memphis", pick the Tennessee candidate, show the validation checks (county FIPS 47157, FEMA record, weather availability), activate it, then ask *How does Memphis compare with Dallas?* (Archive it again afterwards; archived hubs can be restored.)

## Fallbacks

| Problem | What to do |
|---|---|
| Model provider error, spending cap (HTTP 429) or no key | Restart the backend in **scripted mode**: `$env:MODEL_ID = "function:scripted"; uvicorn app.main:app` (PowerShell) or `MODEL_ID=function:scripted uvicorn app.main:app` (bash). Steps 1–6 and 8 work with the same real tools and live data; the narrative is a fixed, number-free text and says it comes from the scripted model. Step 7 returns the ranking only (no recommendations). Say so openly: it shows that every number comes from the engine, not the LLM |
| A question hits the 90 s deadline | The answer is shown as **partial**, with the evidence already gathered and a readable banner. Use it to show the degraded-answer design, then ask again or simplify the question |
| Open-Meteo unreachable | Weather cells show "Unavailable: … try again later" with a banner; FEMA answers still work. With a warm cache, the evaluated years are served from the cache |
| Something looks wrong in the UI | The Analysis Trace shows each tool's arguments and status; `GET /api/conversations/{id}` returns every run of the conversation as JSON (also browsable at `http://127.0.0.1:8000/docs`) |
| No network at all | Run the browser E2E suite (`npm run e2e` in `frontend/`): journeys J1–J8 against recorded data, no network or key, about a minute |
