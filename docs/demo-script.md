# Demo walkthrough (5–8 minutes)

A live walkthrough for reviewers and for the follow-up interview. It covers the brief's four example questions first, then the Analysis Trace, alerts, hub management, voice and the phone layout. The questions are ordinary prompts; nothing in the product is hard-coded for them.

**Where:** the live demo https://weather-risk-analyst-hr6l.onrender.com (access token provided separately: any user name, the token as the password), or a local run (`http://localhost:5173`, [README](../README.md#run-locally)).

**Numbers:** the expected values below come from the engine (FEMA NRI v1.20; ERA5, with "last year" = 2025) and are checked by the tests and the evaluation goldens. Building loss is in **USD per $1M of building value per year**. With a live model, the wording, the metric it picks and the components it shows can vary; the numbers cannot, because they come from the engine.

## Before you start (2 minutes, not part of the demo)

1. **Live:** open the URL, sign in with the token, and check `/api/health` shows `google:gemini-3.6-flash`, `api_key_configured: true` and `access: token_required`.
2. **Local:** `python scripts/check.py` is green; from `backend/`, run `python -m app.cli warm-cache` (repeat if a year reports `FAILED`); start the backend and the frontend.
3. Use **Chrome or Edge** (voice). Keep a phone, or the browser's device toolbar at 390 px, ready for the last step.
4. A typical answer takes about 10–15 s. If time is short, ask the four brief questions beforehand in one conversation and **resume it from the sidebar**.

## Script

| Time | Step | Prompt (type exactly) | What to point out | Expected values |
|---|---|---|---|---|
| 0:00 | **Welcome** | — | Network card (8 hubs by Census region), the two dimensions and their sources, starter questions. No model call on load | — |
| 0:20 | **Brief question 1:** Midwest winter | *Which hubs in the Midwest are most exposed to winter disruption?* | The answer says which dimension it used. Asset risk and disruption give different orders, and the product never merges them | Winter building-loss index: Detroit 7.21 > St. Louis 5.34 > Chicago 2.69 > Minneapolis 2.57. By 2025 freezing days: Minneapolis 134 > Detroit 113 > Chicago 104 > St. Louis 82 |
| 1:20 | **Brief question 2:** Miami vs Houston | *Compare Miami and Houston in terms of hurricane and flood exposure.* | Per-hazard values, never added together: hurricane and coastal flooding are higher in Miami, inland flooding in Houston. (The model sometimes shows the combined Flood index instead; if so, ask *Show inland and coastal flooding separately.*) | Hurricane Miami 807 vs Houston 510; Inland Flooding Houston 1,296 vs Miami 749; Coastal Flooding Miami 50.8 vs Houston 2.57 |
| 2:10 | **View change** | *Show this as a table instead* | Analysis Trace: **no tool call and no data request**; the same evidence is shown again | Same values |
| 2:30 | **Brief question 3:** Denver snowfall | *What percentage of days in Denver last year had snowfall?* then *And 2024?* | "Last year" resolved to 2025; coverage; modelled ERA5, not station data; the period carried into the follow-up | 9.32 % (2025), coverage 100 %; 7.92 % (2024) |
| 3:20 | **Brief question 4:** Dallas premise | *Why is the Dallas hub's weather disruption risk high?* | The **premise check**: Dallas is mid-table on the index. The breakdown shows hail and tornado as distinctive drivers (tornado ranks 1st of 8), while inland flooding is the largest share of its own index | Index 1,226, 5th of 8; Inland Flooding 59 %; Hail 292; Tornado 197 |
| 4:10 | **Analysis Trace and sources** | — | Open the trace of the last answer: each tool call in words, its JSON arguments under Details, cache hits, timings; tokens and cost under "Usage details". Open **Sources** (FEMA citation, Open-Meteo CC BY) and **Limitations**. Click **CSV** on a table: the values equal the screen | — |
| 4:50 | **Alerts** | — | Alerts view → **Check now**: two rules (building-loss index; freezing days, last 90 days), one metric each, no LLM. Point out "Checks: Manual": no schedule is active; the same check is a webhook (`POST /api/alerts/check` with the token) and a CLI for any scheduler | First check: "Monitoring started"; later checks: "No changes" or the changes since the last check |
| 5:30 | **Hubs** | — | Hubs view → Add hub → type "mem": US-only autocomplete; pick Memphis, TN; the seven validation checks (county FIPS 47157, FEMA record, weather availability). Cancel, or activate and archive it again afterwards (archived hubs can be restored) | Memphis, TN · Shelby County |
| 6:10 | **Voice** | Dictate: *Which hubs are most exposed to severe storms?* | The mic button fills the question box; nothing is sent until you press Ask; the browser's speech service processes the audio | Denver 665 > Dallas 493 > Minneapolis 261 (Severe Storm index) |
| 6:50 | **Phone layout** | — | At 390 px: drawer navigation, the floating composer with the mic, tables that scroll inside their card, live progress steps while a question runs | — |

Optional, if time remains:
- *Where should we prioritize resilience investments?*: hubs for a resilience assessment with drivers, general considerations and the facility data needed. No costs, budgets or probabilities. Expected order: Houston 1,895 > Miami 1,637 > St. Louis 1,419.
- *What is the probability that the Houston hub shuts down next year?*: the agent refuses to give a probability and explains what the data can say.
- *Find the hubs with more than 30 freezing days in 2025 and rank them by annual building-loss rate.*: a deterministic filter. Not ranked: Dallas (29 days), Houston (13), Miami (0).

**Alerts on the live site:** archiving a hub changes the shared deployment. If you demonstrate a network change (archive Minneapolis → Check now → "Minneapolis, MN was removed from monitoring"; Detroit moves from 8th to 7th with its value unchanged), **restore Minneapolis afterwards** and check again.

## Fallbacks

| Problem | What to do |
|---|---|
| Model provider error, spending cap (HTTP 429) or no key | Locally, restart the backend in **scripted mode**: `$env:MODEL_ID = "function:scripted"; uvicorn app.main:app` (PowerShell) or `MODEL_ID=function:scripted uvicorn app.main:app` (bash). The same real tools and live data run; the narrative is a fixed, number-free text that says it comes from the scripted model. Say so openly: it shows that every number comes from the engine, not the LLM |
| A question hits the 90 s deadline | The answer is shown as **partial**, with the evidence already gathered and a readable banner. Use it to show the degraded-answer design, then ask again or simplify the question |
| Open-Meteo unreachable | Weather cells show "Unavailable: … try again later" with a banner; FEMA answers still work. With a warm cache, the evaluated years come from the cache |
| The live site asks for credentials again or returns 401 | Re-enter the token (any user name). A 503 "Access token not configured" means the service has no token set (owner) |
| No network at all | Run the browser E2E suite locally (`npm run e2e` in `frontend/`): journeys J1–J16 against recorded data, no network or key |
