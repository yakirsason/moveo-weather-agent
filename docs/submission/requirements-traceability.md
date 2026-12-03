# Requirements traceability

Every requirement and bonus in the assignment brief ("Weather Risk Intelligence Agent"), where it is implemented, how it is verified, and its status. The status is strict: a capability that works but is not reliably produced by the default model is **Partial**.

**Status values:** **Met** (implemented and verified) · **Partial** (implemented, with a stated gap) · **Open** (not done yet; owner action).

**Evidence keys:**
- **pytest:** `backend/tests/<file>::<test>`. Run all offline tests with `python scripts/check.py`.
- **J#:** browser journeys in `frontend/e2e/` (`npm run e2e`), with the scripted model and recorded data.
- **E#:** product evaluation cases in `backend/evals/product_cases.json` with a live model. Results are in [evaluation-summary.md](evaluation-summary.md); the latest report is `backend/reports/evals-20261203T013551Z-gemini-3.6-flash-LOW` plus the rerun `…20261203T014021Z…`.

## Summary

| Group | Items | Met | Partial | Open |
|---|---|---|---|---|
| Example questions | 4 | 3 | 1 (Miami vs Houston) | 0 |
| The agent should | 4 | 4 | 0 | 0 |
| Requirements | 6 | 6 | 0 | 0 |
| Bonuses | 2 | 1 (voice) | 1 (alerts) | 0 |
| Deliverables | 7 | 6 | 0 | 1 (AI-session export) |
| **Total** | **23** | **20** | **2** | **1** |

- **Partial: Miami vs Houston.** The engine and tools produce the per-hazard comparison (J2, `test_scripted_journeys.py::test_j2_compare_then_change_view_without_tools`), and E02 passed 2/2 in round 3. On the final build the model uses per-hazard values for Hurricane and Inland Flooding but leaves out Coastal Flooding (final regression `20261203T022136Z`); earlier builds compared the Flood category index. The numbers are correct; the answer is less specific than the question.
- **Partial: alerts.** The webhook-triggered check, the CLI for a scheduler and in-app delivery work and are tested. Two gaps remain. No schedule is active in the deployment. Alerts are only shown in the app and API (no outbound e-mail, chat or webhook notification). The authenticated webhook is verified end to end on the live URL (401 without or with a wrong token, 200 with the token).
- **Open: the AI-session export.** Only the owner can produce it; the instructions are in [ai-session-export.md](ai-session-export.md).

## Example questions

| Brief | Where implemented | Verification evidence | Status |
|---|---|---|---|
| Which hubs in the Midwest are most exposed to winter disruption? | `rank_hubs` / `compare_hubs` with `region: Midwest` (`backend/app/agent.py`, `engine.py`); the Winter building-loss index, FEMA winter frequencies or ERA5 snow and freezing days, depending on the dimension (`metrics.py`) | E01 (passed in every `gemini-3.6-flash` LOW run since round 3); `test_engine.py::test_category_and_per_hazard_metrics`; goldens Detroit > St. Louis > Chicago > Minneapolis (`backend/evals/goldens.py`, `test_eval_goldens.py`) | **Met** |
| Compare Miami and Houston in terms of hurricane and flood exposure. | `compare_hubs` with per-hazard `building_loss_rate` (Hurricane, Inland Flooding, Coastal Flooding); D69 I1 instructs per-hazard values for combined categories | J2; `test_scripted_journeys.py::test_j2_compare_then_change_view_without_tools`; E02 passed 2/2 in round 3 (`20261202T193807Z`), 0/2 in the latest rerun (`20261203T014021Z`): Flood category index instead of per-hazard values | **Partial** (model metric choice) |
| What percentage of days in Denver last year had snowfall? | `snowfall_percentage` over Open-Meteo ERA5 (`metrics.py`, `weather.py`); "last year" resolved by `periods.py` against the clock (2025 on 2026-12-02): 9.32 %, coverage 100 % | E03, E06, E14; J3; `test_periods.py::test_last_calendar_year_on_eval_clock_is_2025`; `test_scripted_journeys.py::test_j3_denver_snowfall_last_year_then_2024_then_five_years` | **Met** |
| Why is the Dallas hub's weather disruption risk high? | `analyze_hub` breakdown (hazard shares, ranks among hubs, category totals) and `premise_check` in `AgentAnswer` (Dallas ranks 5th of 8 on the index) | E04 (2/2 on the rerun; one earlier failure was rank wording), E05; `test_grounding.py::test_original_dallas_failure_rank_from_a_comparison_table_is_rejected` | **Met** |

## The agent should

| Brief | Where implemented | Verification evidence | Status |
|---|---|---|---|
| Use public APIs to gather weather and hazard data | `backend/app/sources/`: FEMA National Risk Index v1.20 (ArcGIS FeatureServer), Open-Meteo Historical Weather API (ERA5), Open-Meteo Geocoding and US Census Geocoder (hub onboarding). The only outbound HTTP in the app | `test_architecture.py::test_only_sources_package_does_outbound_http`; `test_sources.py`, `test_openmeteo.py`, `test_source_reliability.py` (recorded responses); live checks `pytest -m live` (`test_live_fema.py`, `test_live_openmeteo.py`, `test_live_geocoding.py`) | **Met** |
| Rank or compare hubs based on your defined logic or KPI | Two KPIs, never merged (D8): the **building-loss index** (sum of 10 hazards' expected annual building loss per $1M of building value, with its dominant hazard) for Physical Asset Risk, and per-metric Disruption Exposure. `engine.py` (ranking with equal-rank ties, filters, top-N, comparability D34) | `test_engine.py::test_golden_aggregate_ranking`, `::test_aggregate_equals_sum_of_hazard_rates`; `test_fema_analytics.py` (27 tests against research values); `test_weather_engine.py`; E07, E10, E15 | **Met** |
| Explain its reasoning clearly | Narrative with a direct answer first, evidence components, premise check, caveats, sources, limitations and the **Analysis Trace** (every model request and tool call with arguments, cache, retries and timings). Live progress steps while the question runs (D74 U21) | J1, J6, J13, J15; `test_progress.py`; `test_answer_quality.py`; E04 (premise), E07 (drivers and facility data) | **Met** |
| Support conversational follow-up questions | Pydantic AI message history (latest 20 runs, repaired on load) plus an evidence index and evidence reuse (`agent.py`, `store.py`) | E05, E06, E08 (zero tool calls), E14; J2, J3, J5; `test_conversation_reuse.py::test_top_three_as_bar_chart_needs_no_tool_and_no_source_request`, `::test_follow_up_after_reload_and_resume_with_the_scripted_model` | **Met** |

## Requirements

| Brief | Where implemented | Verification evidence | Status |
|---|---|---|---|
| Include some deterministic scoring or ranking logic (not only LLM output) | `engine.py`, `metrics.py` (pure; no LLM, HTTP or storage). Every number shown comes from stored evidence. The output validator (`grounding.py`, D36) rejects prose numbers, ranks and arithmetic that the cited evidence does not hold | `test_architecture.py::test_deterministic_core_is_pure`; `test_grounding.py` (32 tests); `test_engine.py`; CSV = display parity (`frontend/src/test/csv-parity.test.ts`) | **Met** |
| Include a chat interface to talk with the agent | React workspace (`frontend/src/`): welcome, chat with tables, charts, cards and breakdowns, conversation sidebar (resume, rename, delete), Hubs and Alerts views, mobile layout | J1–J6, J11, J12, J14, J16 | **Met** |
| Expose the agent through an API that the chat interface uses | FastAPI (`backend/app/main.py`): `POST /api/conversations/{id}/messages` returns a `RunView`. OpenAPI schema → generated TypeScript types (`frontend/src/api/`) | `test_api.py::test_ranking_question_end_to_end`; `test_openapi_sync.py::test_frontend_openapi_schema_is_current`; every E2E journey drives the UI through this API | **Met** |
| Enforce a structured output format (JSON schema) between the LLM and your code | Tool argument schemas and `AgentAnswer` (Pydantic models in `contracts.py`) as the agent's `output_type`. Components reference evidence IDs and view options only, with no numbers. The output validator gets one repair; then a degraded answer is built from evidence | `test_scripted_journeys.py::test_output_validator_rejects_incompatible_component`; `test_api.py::test_unknown_evidence_is_rejected_then_repaired`, `::test_evidence_from_another_conversation_is_not_accepted`; `test_agent_fema.py::test_schema_invalid_filter_operator_is_a_validation_retry`; compat check scenarios | **Met** |
| Include a small evaluation set and a way to run it | 16 cases (`backend/evals/product_cases.json`), deterministic scorer (`scoring.py`), golden values from research (`goldens.py`), `python -m app.cli run-evals` (dry run, `--cases`, `--repeats`, `--max-cost`); reports in `backend/reports/` | `test_eval_runner.py` (56 tests), `test_eval_goldens.py`; committed reports; [evaluation-summary.md](evaluation-summary.md) | **Met** |
| Clearly communicate assumptions, uncertainty and scoping | Per-answer limitations (Metric Registry codes), coverage, caveats, premise checks, "modelled ERA5" and "long-term FEMA estimate" labels; refusals for probabilities, unregistered hubs and out-of-range years; README and [architecture.md](../architecture.md) §13–§15 | E11, E12, E13; `test_presentation.py` (limitations, subtitles); README "Assumptions and limitations" | **Met** |

## Bonuses

| Brief | Where implemented | Verification evidence | Status |
|---|---|---|---|
| Voice is a bonus (chat interface) | Browser speech recognition dictates into the question box (`frontend/src/speech.ts`, mic button in the composer). It never sends by itself; it is hidden where unsupported (e.g. Firefox); the privacy disclosure says the browser's speech service processes the audio (D70) | `frontend/src/test/speech.test.ts`; J9 (4 tests: dictation, Escape, no API, denied permission) | **Met** |
| A scheduled or webhook-triggered alert when a hub's risk score changes | Deterministic alert rules (`backend/alerts.json`: building-loss index; freezing days in the last 90 days), checked by `alerts.AlertChecker` with no LLM. Alerts on a change in displayed value, rank, status or hub revision; coverage changes are reported as data, not risk. Triggers: **inbound webhook** `POST /api/alerts/check` (same access token as the API; single-flight), the in-app **Check now**, and `python -m app.cli check-alerts` for an external scheduler (exit code 1 when a rule could not be compared). Delivery: `GET /api/alerts` and the Alerts view | `test_alerts.py` (30 tests, incl. `test_first_check_sets_the_baseline_without_alerting`, `test_archiving_a_hub_shifts_ranks_and_alerts`, `test_float_noise_below_display_precision_does_not_alert`); `frontend/src/test/alerts.test.ts`; J10a–J10d. Live webhook verified after the final deploy `dep-dc8dm36c6qcc73emb6tg` at commit `87b9042` (2026-12-03): 401 without or with a wrong token, 200 with an `AlertCheckResult` when authenticated. | **Partial**: no schedule is active (no internal timer; `render.yaml` defines no cron job); in-app delivery only |

## Deliverables

| Brief | Where | Verification evidence | Status |
|---|---|---|---|
| Source code, with instructions to run it | This repository; [README.md](../../README.md) "Run locally" (Windows and bash) | `python scripts/check.py` green on the final commit `87b9042` (pytest 1,044 passed, npm test 111, E2E 43/43); README steps were verified on a fresh worktree during M9 | **Met** |
| Able to run the agent live during the follow-up interview | Local run plus `warm-cache`; the scripted model needs no key (`MODEL_ID=function:scripted`); [demo-script.md](../demo-script.md) | E2E suite and scripted journeys; live UI check (D71) | **Met** (rehearsal: owner) |
| Deploying it to a URL is preferred, not mandatory | Render (Frankfurt, one Docker service, 1 GB persistent disk, single instance): https://weather-risk-analyst-hr6l.onrender.com, access token required; [deploy.md](../deploy.md) | Deploy `dep-dc894i59el5s73fh2f9g` @ `85e1d18` verified (health, 401 without the token; [progress log](../progress-log.md)). Final deploy `dep-dc8dm36c6qcc73emb6tg` at commit `87b9042` (2026-12-03) verified (health, 401 without the token, bundle identical to the local build, one real question, authenticated webhook 200) | **Met** |
| Short design/architecture document: system architecture (components and how they talk) | [docs/design.md](../design.md) §3–§4; full detail in [architecture.md](../architecture.md) §2, §8 | Boundaries tested by `test_architecture.py` | **Met** |
| Design document: repository structure | [docs/design.md](../design.md) §8; README "Repository structure" | — | **Met** |
| Design document: data storage choice | [docs/design.md](../design.md) §5 (SQLite, and why); [architecture.md](../architecture.md) §6 | `test_store.py`, `test_store_conversations.py`, `test_hub_store.py` | **Met** |
| **The full session with the AI agent: the plan, and everything else relevant (mandatory)** | `docs/ai-session/` (to be created by the owner); instructions in [ai-session-export.md](ai-session-export.md). Supporting records already in the repository: [implementation-plan.md](../implementation-plan.md), [decisions.md](../decisions.md), [progress-log.md](../progress-log.md), [CLAUDE.md](../../CLAUDE.md), [dev-workflow.md](../dev-workflow.md) | — | **Open** (owner action) |

## Brief guidance (not scored requirements)

| Brief | How the project responds |
|---|---|
| "Python is preferred" | Backend in Python 3.11+ (developed on 3.13); FastAPI and Pydantic AI |
| "A narrow scope done well is better than a broad scope done shallowly" | Eight verified hubs (users can add more), two data sources, five general tools and two separate risk dimensions. Forecasts, probabilities, costs, a composite score, authentication and PDF reports are deliberately out of scope ([architecture.md](../architecture.md) §15) |
| "Within 24 hours" | Brief saved 2026-12-02 10:58 (+02:00); first commit 11:58; the 24-hour window ends 2026-12-03 10:58 (+02:00). Submission timing is the owner's |
