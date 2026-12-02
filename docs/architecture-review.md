# Architecture review: Pydantic AI, alternatives, simplification and product consolidation

**Status:**
- §1–§7: Phase 2 review. A1–A8 were **approved** with conditions on 2026-12-02.
- §8–§10: Phase 3 consolidation against product decisions P1–P9 (new evidence, reconciliation, conflicts).
- The current design is defined **only** in [architecture.md](architecture.md); this document holds the research and rationale behind it.
- Where a Phase 2 statement has been superseded, §8 says so.
- **Phase 3 review (D22–D30, [decisions.md](decisions.md)):** Gemini is the sole provider, so the multi-provider comparison in §2.4 and §3 and the Mini Evaluation are no longer active plans. C7 "CLI first" is superseded by UI-based hub management. Effort figures in this document are historical rationale only; the active roadmap carries no estimates (D23).

**Reviewed inputs:**
- The original MOVEO assignment brief (a 1-page PDF supplied by the owner, not stored in the repo)
- [decisions.md](decisions.md) D1–D21
- [Phase 1 findings](../research/data-feasibility/findings.md)
- The [FEMA v1.20 documentation check](../research/data-feasibility/evidence/docs/fema_v1.20_techdoc_findings.md)
- The research scripts and results

The Phase 1 closeout was already committed (`918f2b3`); there were no uncommitted local changes.

**How claims are labelled:**

| Label | Meaning |
|---|---|
| **[doc]** | Read on the official Pydantic AI docs (now served at `pydantic.dev/docs/ai/…`; `ai.pydantic.dev` redirects there) on 2026-12-02 |
| **[src]** | Confirmed in the Pydantic AI source at tag `v2.77.0` (commit `435f94c`) |
| **[doc-summary]** | Taken from a summarised page section, not verbatim text |
| **[live]** | Needs a live API test, not yet done (no credentials, no paid calls) |
| **[judgement]** | My engineering estimate |

---

## 1. Summary

1. **Use Pydantic AI as the agent runtime and provider boundary (A1).** It already provides, and tests, most of what Option A would build by hand:
   - the iterative tool loop
   - tool schemas from type hints, with argument validation and retry prompts
   - concurrent execution of parallel tool calls
   - structured output with validators and repair
   - usage limits and a run deadline that keeps partial messages
   - provider-agnostic message history
   - a test model and a scripted model
   - OpenAI, Anthropic and Google adapters behind one model string

   It also makes the D17 Mini Evaluation across three providers a configuration change instead of three adapters.
2. **Options B and C are the same for this project.** "Use Pydantic AI selectively" means: use the agent, tools, output, limits and test models, and do not adopt its optional platforms (Logfire, MCP, durable execution, graph API, AG-UI, realtime). That is simply how Option B should be done, so this review recommends **B, used minimally**.
3. **These stay application-specific:**
   - Metric Registry and Hub Registry
   - deterministic engine
   - FEMA and Open-Meteo clients with caching and request consolidation
   - evidence handling and evidence-reference validation
   - presentation assembly (numbers resolved from evidence, never from the LLM)
   - SQLite persistence
   - Analysis Trace
   - deterministic partial-failure response
   - FastAPI layer and React UI
4. **Remove or defer:**
   - Custom loop, dispatch and provider adapters: **replaced** by Pydantic AI
   - Context Builder: **replaced** by stored message history (A4)
   - `hazard_loss_rate_percentile`: **removed** (A2)
   - Building-only national percentile: **deferred**
   - Multi-layer caching: **simplified** to request-scoped de-duplication plus one SQLite cache
   - Fallback model: **config hook only**, disabled
   - Streaming, history trimming, deployment, voice and alerts: **deferred**
5. **Add (missing from the current design):**
   - deterministic relative-period resolution with an injected clock (A7)
   - region-based hub selection ("Midwest")
   - data-availability validation (ERA5 starts 1940; ~5-day lag)
   - a deterministic degraded response when the run fails
   - a cache warm-up command for a reliable live demo
   - attribution in the UI
   - an explicit deliverable for exporting the AI session

---

## 2. Pydantic AI: what was verified

**Release:** `pydantic-ai` **2.77.0**, published 2026-11-28, MIT licence, Python ≥ 3.11. Source: [PyPI](https://pypi.org/project/pydantic-ai/).

**Release cadence:** eight releases between 2026-11-17 and 2026-11-28 (2.70 → 2.77). A maintained 1.x line also exists (1.107.11). The retries page already marks some classes as "removed in v3".

**Install:** `pydantic-ai-slim[openai,anthropic,google]`. The full `pydantic-ai` package also pulls in the CLI, MCP, Evals, the web UI and Logfire, which we do not need ([install](https://pydantic.dev/docs/ai/overview/install/)).

**Slim core dependencies:** `pydantic>=2.12`, `pydantic-graph`, `httpx2`, `anyio`, `griffelib`, `genai-prices`, `opentelemetry-api`, `typing-inspection`, `truststore` [src].

### 2.1 Agent functionality

| Requirement | Pydantic AI capability | Level | Source |
|---|---|---|---|
| Native tool calling | `@agent.tool` / `@agent.tool_plain`, `Tool(...)`, `FunctionToolset` | [doc] | [tools](https://pydantic.dev/docs/ai/tools-toolsets/tools/) |
| Tool descriptions and schemas | Generated from the signature and docstring (griffe); `require_parameter_descriptions=True`; `Tool.from_schema` | [doc] | [tools](https://pydantic.dev/docs/ai/tools-toolsets/tools/), [advanced](https://pydantic.dev/docs/ai/tools-toolsets/tools-advanced/) |
| Dynamic tools | Per-tool `prepare` can modify or omit a tool for each step; agent-wide `PrepareTools` capability | [doc] [src] | [advanced](https://pydantic.dev/docs/ai/tools-toolsets/tools-advanced/) |
| Argument validation | A Pydantic `ValidationError` is answered automatically as a retry prompt to the model; `ModelRetry` lets our code request a corrected call; `ToolFailed` reports failure without spending the retry budget; `args_validator=` | [doc] [src] | [advanced](https://pydantic.dev/docs/ai/tools-toolsets/tools-advanced/) |
| Iterative execution | The loop runs until an output type is produced; `agent.iter()` gives node-by-node control | [doc] | [agent](https://pydantic.dev/docs/ai/core-concepts/agent/) |
| Parallel tool calls | "schedules them concurrently using `asyncio.create_task`"; sync tools run on worker threads | [doc] | [advanced](https://pydantic.dev/docs/ai/tools-toolsets/tools-advanced/) |
| Sequential dependencies | Dependent steps happen naturally across model turns. A `sequential=True` tool acts as a barrier; whole-run sequential mode also exists | [doc] [src] (`tools.py`) | [advanced](https://pydantic.dev/docs/ai/tools-toolsets/tools-advanced/) |
| Dependency injection | `deps_type` plus `RunContext.deps` per run; `agent.override(deps=…)` in tests | [doc] | [dependencies](https://pydantic.dev/docs/ai/core-concepts/dependencies/) |
| Structured tool results | Tools can return anything Pydantic can serialise. `ToolReturn` separates `return_value` (sent to the model) from `metadata` (not sent) | [doc] [src] | [advanced](https://pydantic.dev/docs/ai/tools-toolsets/tools-advanced/) |
| Structured final response | `output_type=<PydanticModel>` with Tool Output (default), Native Output or Prompted Output | [doc] | [output](https://pydantic.dev/docs/ai/core-concepts/output/) |
| Output validation and repair | `@agent.output_validator` (with `RunContext`) raises `ModelRetry` to ask for a corrected output; output retry budget `retries={'output': N}`, default 1 | [doc] | [output](https://pydantic.dev/docs/ai/core-concepts/output/), [agent API](https://pydantic.dev/docs/ai/api/pydantic-ai/agent/) |
| Message history | `message_history=`, `all_messages()` / `new_messages()`, `ModelMessagesTypeAdapter` for JSON round-trips; history trimming via the `ProcessHistory` capability | [doc] [src] | [message history](https://pydantic.dev/docs/ai/core-concepts/message-history/) |
| Provider independence of history | "The message format is independent of the model used"; provider-specific signed data is only sent back to compatible providers | [doc-summary] | same |
| Dynamic instructions | `@agent.instructions` functions using `RunContext`, for a catalog generated at run time | [doc] | [dependencies](https://pydantic.dev/docs/ai/core-concepts/dependencies/) |

### 2.2 Reliability and execution control

| Requirement | Capability | Level | Source |
|---|---|---|---|
| Request and tool limits | `UsageLimits(request_limit=50 default, tool_calls_limit, input/output/total token limits, cost_limit)`. Exceeding one raises `UsageLimitExceeded`. `request_limit` counts committed model responses, not SDK retries. `tool_calls_limit` counts successful calls and is checked before a parallel batch runs | [doc] [src] (`usage.py`) | [usage](https://pydantic.dev/docs/ai/api/pydantic-ai/usage/) |
| Tool concurrency cap within a run | **Not provided.** `max_concurrency` limits concurrent *agent runs*, not tools | [doc] | [agent API](https://pydantic.dev/docs/ai/api/pydantic-ai/agent/) |
| Overall deadline | `run(..., timeout=seconds)` raises `RunTimedOut` (a `TimeoutError`) "with everything it completed"; `exc.all_messages()` includes completed tool results. `RunContext.remaining_time()` is available to tools | [doc] [src] (`exceptions.py`) | [timeouts](https://pydantic.dev/docs/ai/core-concepts/timeouts/) |
| Per-request timeouts | `ModelSettings.timeout` applies per attempt; `request_timeout` covers all attempts; tool timeouts via `tool_timeout=` | [doc] | [timeouts](https://pydantic.dev/docs/ai/core-concepts/timeouts/), [settings](https://pydantic.dev/docs/ai/api/pydantic-ai/settings/) |
| Provider retries | Provider SDK retries stay active by default: 2 for OpenAI and Anthropic, **0 for Google**. `ModelSettings.max_retries` controls them. The docs warn that stacked retry layers multiply attempts (their example: 18 wire requests) | [doc] | [retries](https://pydantic.dev/docs/ai/advanced-features/retries/), [settings](https://pydantic.dev/docs/ai/api/pydantic-ai/settings/) |
| Tool vs output retries | Separate budgets (`retries={'tools': N, 'output': N}`, default 1). An exhausted tool retry budget raises `UnexpectedModelBehavior` | [doc] | [advanced](https://pydantic.dev/docs/ai/tools-toolsets/tools-advanced/) |
| Fallback models | `ModelFallback` capability (recommended for agents) or `FallbackModel(default, *fallbacks, fallback_on=…)`. No fallback on timeouts or usage limits. Cross-provider is documented; **same-provider is not explicitly documented** | [doc] [src]; same-provider [live] | [model fallback](https://pydantic.dev/docs/ai/capabilities/model-fallback/), [FallbackModel](https://pydantic.dev/docs/ai/api/models/fallback/) |
| Partial results on other failures | `capture_run_messages()` exposes messages after an exception [src]. Exactly what survives `UsageLimitExceeded` / `UnexpectedModelBehavior` is not fully documented | [src]; details [live] | [agent](https://pydantic.dev/docs/ai/core-concepts/agent/) |
| Streaming and events | `run_stream`, `run_stream_events`, `event_stream_handler`, `FunctionToolCallEvent` / `FunctionToolResultEvent`. Caveat: consuming events turns every model request into a streamed one | [doc] | [agent](https://pydantic.dev/docs/ai/core-concepts/agent/), [testing](https://pydantic.dev/docs/ai/guides/testing/) |

### 2.3 Testing and observability

| Requirement | Capability | Level |
|---|---|---|
| Tests without real LLM calls | `TestModel` (calls every tool, then returns schema-valid output) and `FunctionModel` (a function receives the message history and returns scripted tool calls or output; supports deterministic multi-step scripts) | [doc] ([testing](https://pydantic.dev/docs/ai/guides/testing/), [TestModel](https://pydantic.dev/docs/ai/api/models/test/), [FunctionModel](https://pydantic.dev/docs/ai/api/models/function/)) |
| Safety net | `models.ALLOW_MODEL_REQUESTS = False`; `agent.override(model=…, deps=…)`; `capture_run_messages()` | [doc] [src] |
| Usage and cost | `RunUsage` (requests, tool_calls, input/output/cache tokens) with best-effort USD `cost` via bundled `genai-prices` (`None` if unknown) | [doc] ([usage](https://pydantic.dev/docs/ai/api/pydantic-ai/usage/)) |
| External observability | Logfire and OpenTelemetry are **optional**: "Otherwise there's virtually no overhead and nothing is sent" | [doc] ([logfire](https://pydantic.dev/docs/ai/integrations/logfire/)) |
| Own SQLite trace | Fully possible. Our tool functions run in-process, so they can record their own inputs, outputs, timings and errors; model usage and timestamps come from the run messages | [judgement] |

### 2.4 Providers and the shortlisted models

**Provider support in Pydantic AI 2.77** ([overview](https://pydantic.dev/docs/ai/models/overview/)):

| Provider | Model string | Notes |
|---|---|---|
| OpenAI | `openai:` | Uses the Responses API; `openai-chat:` uses Chat Completions |
| Anthropic | `anthropic:` | — |
| Google (Gemini API) | `google:` | Via `google-genai`; Google Cloud is `google-cloud:` |

- **Any model ID** the provider API accepts can be used, even if it is not in the autocomplete list [doc].
- **Reasoning settings:** each provider has its own setting (`openai_reasoning_effort`, `anthropic_effort` / `anthropic_thinking`, `google_thinking_config`), and there is a provider-agnostic `Thinking(effort=…)` capability [doc] [src].

**Shortlisted models.** Each identifier appears in the vendor's own catalog. Whether each model works with tools, structured output and parallel calls through Pydantic AI is still **[live]**.

| Model | Pydantic AI string | Catalog |
|---|---|---|
| GPT-6.2 Sol | `openai:gpt-6.2-sol` | [OpenAI models](https://developers.openai.com/api/docs/models) |
| Claude Sonnet 5.5 | `anthropic:claude-sonnet-5-5` | [Claude models](https://platform.claude.com/docs/en/about-claude/models) (1M context, $2/$10 per MTok) |
| Gemini 4 Hydrogen | `google:gemini-4-hydrogen` | [Gemini models](https://aistudio.google.com/docs/models) |

**Known provider trap (Claude Sonnet 5.5).** Sonnet 5.5 **rejects a forced tool choice** (HTTP 400) and always thinks. Pydantic AI's Anthropic page documents its handling: it uses Native Output "whenever the request thinks", and it documents that Sonnet 5.5 rejects forced tool choice [doc]. This must still be confirmed for all three models in the Mini Evaluation [live].

---

## 3. Options compared

All effort and line-count figures are **[judgement]** estimates for one developer, for this project only.

| Criterion | A: native SDK + custom loop | B: Pydantic AI (minimal use) | C: selective hybrid |
|---|---|---|---|
| Implementation effort (agent layer) | ~5–7 h for one provider; the Mini Evaluation needs 3 adapters (+3–5 h) | ~1.5–2.5 h | Same as B |
| Custom agent-layer code | ~700–1,000 LOC: loop, dispatch, schema generation, validation retries, repair, limits, deadline, history serialisation, test doubles | ~150–250 LOC: agent definition, tool wrappers, output validator, run wrapper | Same as B |
| Flexibility | Full control | Full model-driven tool choice; `prepare` for per-step changes; `iter()` if needed | Same as B |
| Tool execution | Must implement parallelism and partial failure ourselves | Concurrent parallel calls, validation retries, limits, deadline with partial messages | Same as B |
| Reliability | Custom code without tests yet | Mature, widely used library; behaviour documented and inspectable in source | Same as B |
| Structured output | Must handle each provider's quirks (e.g. Sonnet 5.5's forced-tool-choice 400) | Tool, Native and Prompted modes plus validators; provider quirks handled by the library | Same as B |
| Testability | Must write fake providers | `TestModel`, `FunctionModel`, `override`, `ALLOW_MODEL_REQUESTS` | Same as B |
| Observability | Build everything | Usage, cost and messages provided; our trace still needs app code (as in A) | Same as B |
| Provider portability | Weak in practice: one adapter | Model string swap; enables the Mini Evaluation | Same as B |
| Performance overhead | Minimal | Negligible next to LLM latency [judgement, not measured] | Same as B |
| Dependency risk | Lowest (3 SDKs) | Fast release cadence and v3 deprecations ahead → **pin the exact version**; no upgrades during the assignment | Same as B |
| Fit for a 24-h assignment | Poor: spends the budget on plumbing | Good | Same as B |

**Recommendation: B, used minimally.** The two strongest arguments for this project are:
1. **Time.** It removes roughly 3–5 hours of undifferentiated plumbing from a 24-hour budget.
2. **The approved Mini Evaluation.** D17 requires comparing three providers. Option A would need three provider adapters for that, while B needs a string change.

Every D17 goal still holds:
- **One configured provider:** the product configures one model, even though the library could use others.
- **Independent orchestration:** the agent chooses tools.
- **Small provider boundary:** the model string plus settings.
- **Configurable model and reasoning:** both are configuration.
- **No dynamic routing:** none is used.

**When A would be better:** if the owner required zero framework dependencies, or a control flow Pydantic AI cannot express. Neither applies here.

---

## 4. Simplification review of the components

| Component (original design) | Verdict | Reason |
|---|---|---|
| Custom agent orchestration loop | **REPLACE** | Pydantic AI agent loop (§2.1) |
| Custom provider adapters | **REPLACE** | Pydantic AI model classes; one configured model string |
| Tool dispatch infrastructure | **REPLACE** | Tool registration, argument validation and parallel scheduling are built in |
| Context Builder | **REPLACE** (A4) | Store `new_messages()` JSON per run and pass the conversation history as `message_history`. Tool returns are compact (numbers, units, evidence IDs), so history stays small. Trimming via `ProcessHistory` is **deferred** until measured |
| Schema generation and validation layers | **SIMPLIFY** | One set of Pydantic models (`contracts.py`) drives tool schemas, the LLM output schema, FastAPI/OpenAPI and the generated TypeScript types. No hand-written JSON Schema |
| Retry mechanisms | **SIMPLIFY** (A6) | Model calls: provider SDK only (`max_retries=2`; set it explicitly for Google). Tool argument and semantic errors: `ModelRetry`. Data sources: one small retry in our HTTP helper. Do **not** add `RetryOnModelErrors` or tenacity transports |
| Fallback mechanism | **DEFER** | Config hook that adds the `ModelFallback` capability, disabled by default as D21 approves. No custom code. Untested until credentials exist |
| Evidence Store | **KEEP, SIMPLIFY** (A5) | Each successful tool execution is persisted at once as one `tool_calls` row with a stable `evidence_id`. That row is also the trace entry and the partial result |
| Conversation storage | **KEEP, SIMPLIFY** (A5) | `conversations` + `runs`. A run holds the user question, final response, status, usage and serialised model messages. UI messages are derived from runs |
| Execution Trace | **KEEP, SIMPLIFY** (A8) | Built from `tool_calls` rows (name, validated args, status, timing, cache hit, error, evidence ID) plus per-request model usage. No event-stream handler, because it would force streamed requests and complicate `FunctionModel` tests |
| Response Builder | **KEEP** | Deterministic: turns the LLM's component references into renderable payloads using stored evidence, and adds sources, periods, versions and limitations from the registry. It also produces the **degraded response** when a run fails (no LLM needed) |
| Multiple caching layers | **SIMPLIFY** | Two only: (1) request-scoped de-duplication of in-flight source requests; (2) a persistent SQLite `source_cache`. FEMA is cached per `NRI_VER`. Open-Meteo is cached for days older than 7, and recent days are refetched |
| Tool registry | **REMOVE** (as a separate component) | The Pydantic AI agent/toolset is the tool registry |
| Metric Registry | **KEEP** | Single source of truth (D16) |
| Hub Registry | **KEEP, SIMPLIFY** | One JSON file plus a loader with validation. It includes Census region, timezone and FIPS from Phase 1 |
| Frontend presentation contracts | **KEEP, SIMPLIFY** | A small discriminated union of component types; TypeScript types generated from OpenAPI |
| FastAPI | **KEEP** | Native Pydantic, OpenAPI for free, async |
| Streaming (SSE) | **DEFER** | A synchronous response under 90 s with a loading state is enough for the MVP |
| Persistent long-term memory, vector store, RAG | **REMOVE** | Already excluded by D18 |
| Relative period resolution with injected clock | **ADD** (A7) | Needed for "last year" and reproducible evaluations |
| Region hub selector | **ADD** | "Hubs in the Midwest" must resolve deterministically from the Hub Registry |
| Data-availability validation | **ADD** | ERA5 starts in 1940 and lags about 5 days; FEMA is release-based. Requests outside availability are rejected with an explanation |
| Degraded response on failure | **ADD** | D21 partial results without depending on the LLM |
| Cache warm-up command | **ADD** | Live-demo resilience: prefetch FEMA for the configured hubs and the common weather periods |
| Attribution in UI | **ADD** | FEMA terms require a citation statement; Open-Meteo requires CC BY attribution |
| AI-session export | **ADD** (process) | Mandatory deliverable in the assignment |

### 4.1 Tool review (D16)

| Tool | Verdict | Notes |
|---|---|---|
| `get_hubs` | KEEP | Supports a `region` filter. The hub list (8) is also in the dynamic instructions, so the tool is optional for most questions |
| `get_metrics` | KEEP | A concise catalog goes into the instructions. The tool returns full definitions and limitations on demand |
| `rank_hubs` | KEEP (A3) | Thin wrapper over the shared `metric_matrix()`; ranks one metric (equal-rank ties, D-closeout policy) |
| `compare_hubs` | KEEP (A3) | The same engine, several metrics × a few hubs |
| `analyze_hub` | KEEP (A3) | One hub, all hazards; dominant hazard, category totals and ranks among peers, from the same engine |

### 4.2 Metric Registry review against the final Phase 1 research

| Metric | Verdict | Definition and constraints |
|---|---|---|
| `building_loss_rate` | KEEP | FEMA `{HZ}_ALRB`, fraction per year of total county building value (Tech Doc Eq. 15). Param `hazard` (10 values). Statuses: N/A, Insufficient Data, real zero |
| `aggregate_building_loss_rate` | KEEP, extend | Sum of the hazard ALRBs. Optional `category` param (Winter, Flood, Hurricane, Severe Storm, Heat) covers category ranking. N/A counts as 0 and is flagged; Insufficient Data → incomplete. Always returns the dominant hazard and its share. Label: *building-loss prioritization index* |
| `building_expected_annual_loss` | KEEP | `{HZ}_EALB`, USD per year, for the community, not the company |
| `building_exposure` | KEEP (low priority) | `{HZ}_EXPB`, USD; shown with its share of county building value |
| `hazard_frequency` | KEEP, constrained | `{HZ}_AFREQ`, with the unit and period of record from the registry (v1.20 Table 5 / Appendix B). **Never aggregated or ranked across hazards**; `rank_hubs` rejects cross-hazard frequency sums. Disruption Exposure dimension |
| `hazard_loss_rate_percentile` | **REMOVE** (A2) | It would expose `_ALR_NPCTL`, a building + population + agriculture blend. Misleading next to our index |
| `building_loss_rate_national_percentile` (new) | **DEFER** | The Phase 1 building-only percentile. Useful national context for premise checks (Dallas at the 53.3rd percentile), but it needs a 3,232-county snapshot (~2.2 MB) and more explanation. Ranks among hubs answer the four questions |
| `snowfall_days`, `snowfall_percentage`, `total_snowfall` | KEEP | ERA5, explicit `models=era5`, hub timezone. A day counts when snowfall > 0 (D6). Coverage and full-period bounds are returned. Label: *modelled* |
| `freezing_days` | KEEP | Days with `temperature_2m_min` < 0 °C |
| `total_precipitation` | KEEP | `precipitation_sum`, mm |
| `maximum_wind_gust` | KEEP | `wind_gusts_10m_max`, km/h, with its date |

All weather metrics for one hub and one period come from **one** Open-Meteo request (all 7 daily variables), so they are consolidated by construction.

---

## 5. Key risks and trade-offs

| Risk | Impact | Mitigation |
|---|---|---|
| Pydantic AI release velocity (8 releases in 11 days; v3 deprecations announced) | Behaviour changes mid-assignment | Pin `==2.77.0`; no upgrades until after submission; our code depends only on the core APIs in §2 |
| Structured output differs by provider (Sonnet 5.5 forced-tool-choice 400; thinking always on) | Output failures for one model | Library handling is documented for Anthropic; verify all three models in the Mini Evaluation; keep the output model small and flat |
| 90 s deadline vs reasoning latency | Timeouts on multi-step questions | Medium or low reasoning effort; parallel tools; cached data; measure in the Mini Evaluation; degraded response on timeout |
| Narrative numbers drift from evidence | Wrong text beside correct tables | Rendered numbers always come from evidence (D19). Evaluations check narrative numbers against golden values. An automatic numeric consistency check is optional later |
| Reviewer expects one "risk score" | Acceptance risk | The KPI is the building-loss prioritization index for asset risk, plus separate disruption indicators. The UI and docs explain why there is no composite (D8) |
| External API outage during the live interview | Demo failure | Cache warm-up; SQLite cache served with freshness disclosed; degraded response |
| Open-Meteo free tier is non-commercial (D12) | Licensing | Demo and evaluation only; documented |
| Documentation volume vs "short design document" | Reviewer fatigue | `architecture.md` is the short submission document; the review and plan are supporting material |

---

## 6. What the current design was missing

1. **A clock and relative-period contract** (A7). Without it, "last year" depends on the LLM's date arithmetic, and evaluations are not reproducible.
2. **Region selection** for "Midwest", from the Census region in the Hub Registry.
3. **Data-availability rules:** the ERA5 range, the recent-day lag, and FEMA release semantics. Release estimates are never presented as statistics for a given year.
4. **A deterministic degraded response path** when the run fails or times out.
5. **Demo resilience:** cache warm-up and a no-API-key test mode using `FunctionModel` scripts for UI development and end-to-end tests.
6. **Attribution and the FEMA citation statement** in the UI.
7. **The AI-session export** as an explicit deliverable.
8. **The assignment brief is not in the repository.** I recommend adding a short paraphrased requirements list (done in [implementation-plan.md](implementation-plan.md) §5) rather than the company PDF.

---

## 7. Proposed changes to approved decisions

### A1: D17 implementation approach
| Aspect | Detail |
|---|---|
| Original decision | Native provider SDK; independent orchestration; small provider boundary |
| Proposed change | Pydantic AI (`pydantic-ai-slim[openai,anthropic,google]==2.77.0`) as the agent runtime and provider boundary. Pydantic AI types stay inside `agent.py`; the rest of the app does not import them |
| Reason | It covers the loop, tools, validation, output, limits, deadline, history and testing (§2). It makes the three-provider Mini Evaluation feasible |
| Benefits | About 3–5 hours and ~600+ LOC less custom code; mature, tested behaviour; one-line model swap |
| Trade-offs | A fast-moving dependency (mitigated by pinning); less control over loop internals; must learn its semantics (e.g. how `request_limit` is counted) |
| Evidence | §2, §3 |
| Approval | **Required** |

### A2: remove `hazard_loss_rate_percentile`; defer the building-only percentile
| Aspect | Detail |
|---|---|
| Original decision | D16 initial metric list includes `hazard_loss_rate_percentile` |
| Proposed change | Remove it from the MVP. Add `building_loss_rate_national_percentile` only as an optional milestone |
| Reason | The FEMA field it maps to (`_ALR_NPCTL`) blends building, population and agriculture rate percentiles (Tech Doc v1.20 Eq. 17–19); Phase 1 C3 withdrew it |
| Benefits | Avoids a misleading metric; smaller MVP |
| Trade-offs | No national context in the MVP; premise checks use ranks among hubs instead |
| Evidence | [fema_v1.20_techdoc_findings.md](../research/data-feasibility/evidence/docs/fema_v1.20_techdoc_findings.md) §3; findings C3–C5 |
| Approval | **Required** |

### A3: one engine behind the analytical tools
| Aspect | Detail |
|---|---|
| Original decision | D16 five tools; no duplicated calculations |
| Proposed change | Keep the tool names; implement them over a shared `metric_matrix(hubs, metric_requests, period)` plus `rank()` |
| Reason | Satisfies D16's no-duplication rule structurally |
| Benefits | One place to test; consistent numbers across tools |
| Trade-offs | None significant |
| Approval | Recommended |

### A4: replace the Context Builder with persisted message history
| Aspect | Detail |
|---|---|
| Original decision | D18 hybrid memory with a Context Builder |
| Proposed change | Store each run's `new_messages()` (via `ModelMessagesTypeAdapter`) in SQLite. Pass the conversation's accumulated messages as `message_history`. Tool returns are compact and include `evidence_id`, so follow-ups can reference earlier evidence, which the output validator checks for conversation scope |
| Reason | The runtime already handles history, provider-neutrally [doc-summary]. A separate builder duplicates it |
| Benefits | Less code; exact replay of what the model saw |
| Trade-offs | History grows over long conversations; acceptable at the MVP scale, with `ProcessHistory` trimming available later. Provider-specific thinking blocks are not portable across providers, which is irrelevant because there is no dynamic routing (D17) |
| Approval | **Required** |

### A5: minimal persistence schema
| Aspect | Detail |
|---|---|
| Original decision | D18: messages, runs, tool executions and structured results |
| Proposed change | `conversations`, `runs`, `tool_calls` (the evidence and the trace), plus `source_cache` |
| Reason | Separate message and evidence tables would duplicate run and tool-call data |
| Benefits | Simpler queries and tests; each fact has one row |
| Trade-offs | `runs` stores the final response JSON and the model-message JSON as blobs (fine locally) |
| Approval | Recommended |

### A6: map the D21 limits onto the runtime
| Aspect | Detail |
|---|---|
| Original decision | D21 abstract limits |
| Proposed change | `UsageLimits(request_limit=10, tool_calls_limit=24)`; `run(timeout=90)`; `retries={'tools': 1, 'output': 1}`; model `max_retries=2` (explicit for all providers); data HTTP timeout 10 s with ≤2 retries on timeouts, 429 and 5xx only; `asyncio.Semaphore(5)` around outbound source requests |
| Reason | "Tool rounds" does not exist as a runtime concept. `request_limit` counts model responses: 8 tool rounds + 1 final + 1 repair = 10. Pydantic AI has no per-run tool concurrency cap |
| Benefits | The limits are enforced by tested code, and retries are not stacked |
| Trade-offs | The semantics of a "round" are slightly redefined. If the model mixes tool calls with its final answer, the bound is approximate |
| Approval | **Required** |

### A7: deterministic relative periods
| Aspect | Detail |
|---|---|
| Original decision | D9/D16 dynamic periods |
| Proposed change | Weather tools accept `{start, end}` **or** `relative: last_calendar_year \| year_to_date \| last_n_days(n)`, resolved on the server with an injected clock (`deps.today`). Responses echo the resolved dates |
| Reason | Removes date arithmetic from the LLM; makes evaluations reproducible |
| Benefits | Correct "last year" (= 2025 on 2026-12-02); testable |
| Trade-offs | A slightly larger tool schema |
| Approval | Recommended |

### A8: trace from application records; streaming deferred
| Aspect | Detail |
|---|---|
| Original decision | D15 Analysis Trace; D21 optional streaming |
| Proposed change | The trace is assembled from `tool_calls` rows plus per-request model usage. There is no `event_stream_handler` in the MVP |
| Reason | Event consumption turns model requests into streamed ones and complicates `FunctionModel` tests [doc] |
| Benefits | A simpler, deterministic trace that also survives failures |
| Trade-offs | No live progress events; the UI shows a loading state until the response arrives |
| Approval | Recommended |

---

# Phase 3: product consolidation (2026-12-02)

## 8. Phase 2 statements superseded or refined

| Phase 2 statement | Phase 3 status | Why |
|---|---|---|
| §4 / A5: "`tool_calls` table: evidence + trace" with exactly four tables | **Superseded by C2:** a `run_events` table holds model requests, tool calls, validation and repair events, fallbacks and errors. Successful tool events carry the evidence. `hubs` is added only with P3 | The owner's A5 conditions require model calls, retries, fallbacks and failures before any tool runs to be observable |
| §4 / A8: trace "from `tool_calls` rows plus model usage, not from runtime events" | **Refined by C3:** use the Pydantic AI **`Hooks` capability**. Its before/after/error hooks are non-streaming. Still no `event_stream_handler` | The owner asked to use library hooks where practical; v2.77 has them [src] (§9.2) |
| §4: Context Builder **REPLACE** by message history only | **Refined by C4:** message history **plus** immutable evidence records, a request key for reuse, and a small evidence index in the dynamic instructions | A4 condition: follow-ups, reuse and view changes must not depend only on the raw transcript |
| §4.2: `aggregate_building_loss_rate` "with optional `category`" and per-tool result kinds | **Extended by C1 and C5:** one `Matrix` result shape; filters, `limit`, `group_by`, `last_n_years` | P4 and P6 |
| §2.1 dynamic instructions: catalog only | **Extended:** catalog + active hubs (from the registry) + evidence index | P3 (new hubs reach the agent automatically), C4 |
| Implementation plan: one evaluation milestone (M7) also used as the Mini Evaluation | **Superseded:** an **early** Mini Evaluation (M0, fixture-backed) plus a separate final product evaluation (M7) | Phase 3 owner instruction |

## 9. New evidence gathered in Phase 3

### 9.1 How Pydantic AI 2.77.0 counts (A6 verification)

Source: `pydantic_ai_slim/pydantic_ai/usage.py` at `v2.77.0` [src]. The only exception is the parallel-batch row, which is [doc-summary].

| Event | Counts toward `request_limit` (`RunUsage.requests`) | Counts toward `tool_calls_limit` (`RunUsage.tool_calls`) | Evidence |
|---|---|---|---|
| A model response committed to the run (one per agent-loop step) | **Yes**: "one per step of the agent loop"; checked at the start of each step | — | `RunUsage.requests` docstring |
| An output repair (output validator raises `ModelRetry`) | **Yes**: the corrected output is a new committed response | — | Same rule (each repair is a further loop step) [src + inference] |
| A tool-argument validation failure or tool `ModelRetry` | **Yes, for the model's next response** | **No**: only *successful* calls count | `tool_calls`: "Number of successful tool calls executed" |
| Parallel tool calls in one response | One request | Each successful call counts individually. The limit is checked before the batch; a batch that would exceed it does not run | [doc-summary] (tools-advanced page) |
| Provider SDK or HTTP transport retries | **No** | — | `request_limit` docstring: "provider SDK or HTTP transport retries aren't counted" |
| Fallback attempts a `FallbackModel` / `ModelFallback` moved on from | **No**. Their tokens and cost *do* count toward token and cost limits. They are listed in `ModelResponse.failed_attempts` | — | `requests` / `request_limit` docstrings |

**Consequences for D21 / A6:**
- `request_limit` bounds **agent-loop steps**, including repairs. The approved initial value **10** = up to 8 tool rounds + 1 final answer + 1 repair. A run that needs repairs has proportionally fewer tool rounds. It stays **configurable** (`REQUEST_LIMIT`).
- `tool_calls_limit=24` bounds **successful** executions. Rejected calls are bounded separately by the tool retry budget (`retries={'tools': 1}`) and by `request_limit`.
- Provider retries live only in the SDK (`ModelSettings.max_retries=2`, set explicitly because Google's default is 0). Data-source retries live only in our HTTP helper. `RetryOnModelErrors` and tenacity transports are not added, so no retry layer is duplicated.
- Fallback stays disabled by default. If it is enabled, its attempts are visible in `failed_attempts` and get recorded as `fallback` events (C3).
- The deadline is `run(timeout=90)`. `RunTimedOut.all_messages()` keeps the completed work [src].

### 9.2 Execution hooks for the Analysis Trace (A8)

**Hooks available.** `pydantic_ai.capabilities` 2.77.0 includes `Hooks` (decorator registration, e.g. `@hooks.on.before_model_request`). Hooks on `AbstractCapability` [src, `capabilities/abstract.py`]:

| Stage | Hooks |
|---|---|
| Run | `before_run`, `after_run`, `on_run_error` |
| Model request | `before_model_request`, `after_model_request`, `on_model_request_error` |
| Tool validation | `before_tool_validate`, `after_tool_validate`, `on_tool_validate_error` |
| Tool execution | `before_tool_execute`, `after_tool_execute`, `on_tool_execute_error` |
| Output validation | `before_output_validate`, `after_output_validate`, `on_output_validate_error` |

These are not event-stream consumers, so they should not force streamed requests (unlike `on_event` / `event_stream_handler`). **Verify in M1** with a non-streaming `FunctionModel` test [live/test].

**Hook to trace mapping:**

| Hook | Recorded as | Contents |
|---|---|---|
| `after_model_request` / `on_model_request_error` | `model_request` events | Duration, usage, model name, `failed_attempts` → `fallback` events |
| `on_tool_validate_error` | `tool_validation` events | Rejected arguments |
| `before` / `after` / `on_tool_execute_error` | `tool_call` events | Timing, status, evidence |
| `on_output_validate_error` | `output_repair` events | — |
| `on_run_error` | `run_error` events | — |

The tool wrapper adds evidence, cache use and source retries to the `tool_call` payload. Only real executions are recorded; no chain-of-thought is stored.

### 9.3 Hub onboarding feasibility (P3)

**Method.** Free, unauthenticated APIs, run on 2026-12-02. Script: [research/hub-onboarding-feasibility/scripts/check_onboarding.py](../research/hub-onboarding-feasibility/scripts/check_onboarding.py). Raw responses: `research/hub-onboarding-feasibility/evidence/`.

| Step | Result |
|---|---|
| Place search: Open-Meteo Geocoding `search?name=Columbus&countryCode=US` | 200. **10 candidates** across OH, GA, IN, MS, NE, TX, KS, MT, NC, NJ, each with `admin1` (state), `admin2` (county name), coordinates, **IANA `timezone`** and population, so ambiguity is explicit |
| Coordinates → county: Census `geographies/coordinates` (Memphis candidate) | 200. Shelby County, FIPS **47157** |
| FEMA availability: NRI `STCOFIPS='47157'` | 200. Record present, NRI v1.20 ("December 2025") |
| Street address: Census `onelineaddress` "125 N Main St, Memphis, TN 38103" | 200. One match, coordinates plus county 47157 in one call |
| Non-US place: "Toronto" → `country_code: CA`; Census coordinates | 200. **No county**, so it is rejected deterministically |

**Conclusion:** feasible without GIS infrastructure, using the clients the product already needs. The workflow:
1. Search (place via Open-Meteo, or address via Census).
2. The user **selects** a candidate. The app never auto-picks when several match.
3. Census county FIPS.
4. Region from the official Census state→region table (a static mapping, no extra call).
5. Timezone from the geocoding candidate, or Open-Meteo `timezone=auto` for addresses.
6. FEMA record check.
7. Weather availability check.

The LLM is never involved. **Effort:** backend + CLI ~1.5–2 h; UI ~1.5–2 h [judgement].

**Note:** Open-Meteo Geocoding is part of the Open-Meteo service, so D12's non-commercial terms apply. Its data attribution requirements were **not** checked here; verify them before shipping the UI.

## 10. Reconciling the architecture with P1–P9

### 10.1 Component verdicts

| Component | Verdict | Change for P1–P9 | Reuses |
|---|---|---|---|
| Pydantic AI agent (A1) | **KEEP** | Dynamic instructions now include active hubs and the evidence index | — |
| Five tools (D16) | **EXTEND** (no new tools) | `HubSelector.filters`, `rank_hubs.limit`, `compare_hubs.group_by`, several periods per comparison, `last_n_years` (C5) | Shared engine |
| Shared engine (A3) | **EXTEND** | Filters, grouping by year or month, descriptive period statistics, all producing a `Matrix` (C1) | Metric Registry |
| Metric Registry | **KEEP** | Weather metrics declare `groupable: true`; FEMA metrics declare `release_based: true` (no periods, no grouping) | — |
| Hub Registry | **EXTEND** (Priority 2) | JSON-backed in Priority 1 behind the same interface. P3 moves it to a `hubs` table seeded from `hubs.json`, with revisions and archive status | Welcome overview, region selection, agent catalog, onboarding |
| Geographic resolution | **ADD** (Priority 2) | Inside `hubs.py` (workflow) + `sources.py` (geocoding clients). No new module or service (C7) | Existing Census client |
| Evidence handling | **EXTEND** | Immutable records with a request key, hub snapshots and dataset versions; reused for view changes, CSV and follow-ups (C4) | `run_events` |
| Context Builder | **REMOVED** (stays removed) | Replaced by message history + evidence index (a ~20-line instruction function, not a subsystem) | — |
| Persistence | **SIMPLIFY / EXTEND** | 4 tables + `hubs` with P3 (C2) | — |
| Cache | **SIMPLIFY** | One SQLite cache. FEMA per county × NRI version; weather per requested range in P1, per hub coordinates × year with Q2 (C6). Plus request-scoped de-duplication | — |
| Presentation builder | **SIMPLIFY** | One `Matrix` renderer: 5 component types (`table`, `bar_chart`, `line_chart`, `metric_cards`, `breakdown`) with view options (`columns`, `top_n`, `sort`) | Evidence |
| CSV export | **ADD** (Priority 2) | One endpoint serialises the same resolved `Matrix` the UI renders | Presentation builder |
| Reporting subsystem / PDF | **REMOVED / DEFERRED** | Executive summaries are ordinary answers (P7) | — |
| Live progress | **DEFER** (Priority 2) | Background run + polling `run_events`; same contract (C8) | `run_events` |
| Streaming (SSE) | **DEFER** (Priority 3) | — | — |
| Follow-up suggestions | **ADD** (Priority 2, tiny) | Optional `suggestions` field (0–3) in `AgentAnswer`; rendered as chips | — |
| Recommendations (P5) | **KEEP in the narrative** | No new component; instructions + output fields `premise_check` / `caveats`; evaluation checks forbid fabricated figures | — |
| Welcome screen (P2) | **ADD** (Priority 1, small) | Uses `GET /api/hubs` + `GET /api/health`; static starter prompts; **no LLM call** | Hub Registry |
| Separate hub-management service, GIS, map, authentication, reporting, background workers | **REMOVE** | Not needed | — |

### 10.2 One mechanism, several requirements

| Mechanism | Requirements it serves |
|---|---|
| `Matrix` evidence | Ranking, comparison, filtered ranking, time series, hub breakdown; tables, bar and line charts, metric cards; CSV; view changes; follow-ups; evidence inspection |
| Shared engine | `rank_hubs`, `compare_hubs`, `analyze_hub`, threshold filters, grouping, the CLI and the evaluation golden checks |
| Hub Registry | Welcome overview, region selection, agent catalog, hub onboarding, evidence hub snapshots |
| `run_events` | Analysis Trace, partial results, failures before tools, retries and fallbacks, live progress (polling), the evidence store |
| Pydantic AI message history + evidence index | Follow-ups, resume after reload, view changes without re-retrieval |
| Evaluation runner (one script, two suites) | Early Mini Evaluation (fixture tools) and final product evaluation (live tools) |

### 10.3 Conflicts found and recommended resolutions

| # | Conflict | Resolution |
|---|---|---|
| 1 | **Scope vs time.** P1–P9 roughly double the Phase 2 scope; the estimate exceeds the plausible remaining time ([implementation-plan.md](implementation-plan.md) §3) | Deliver Priority 1 first. Pick Priority 2 items in the stated order. Hub onboarding as a CLI before any UI (C7) |
| 2 | A5 "four tables" vs the A5 observability conditions and P3 | `run_events` instead of `tool_calls` (same count); `hubs` only with P3 (C2) |
| 3 | P6 "reuse results" vs D15 agent autonomy (the agent may still call tools) | The evidence index and instructions favour referencing; C4 request-key reuse and the C6 cache make an unnecessary call cheap and free of source requests. The trace shows it |
| 4 | P5 mitigation suggestions vs D20 no fabrication | General considerations clearly labelled as such; no numbers for costs, probabilities or returns; the facility data needed is listed; evaluation checks this |
| 5 | P3 "remove hub" vs "preserve historical evidence" | Archive, don't delete; evidence stores hub snapshots and revisions |
| 6 | P7 "delete conversation" vs evidence preservation | Deleting a conversation deletes its runs and evidence (the user's intent); the source cache and hubs are unaffected. No conflict once stated |
| 7 | P4 trends vs D20/D8 caution | Descriptive statistics only, with a fixed limitation; no regression or significance testing |
| 8 | P8 proactive investigation vs the D21 budget | Within `request_limit` and `tool_calls_limit`; instructions allow at most one extra relevant check |
| 9 | Live progress (P9 P2) vs the synchronous API (C8) | Same `RunView` contract; switching to background + polling later changes no contract |

### 10.4 Remaining unnecessary complexity removed in this phase

- **Separate component types** (ranking table, comparison table, hub breakdown) → one `table` with view options, plus `breakdown`.
- **Per-kind result schemas** → one `Matrix`.
- **A separate geo module or service** → a function in `hubs.py`.
- **A separate trace store** → `run_events`.
- **Per-period cache entries** → year chunks.
- **A dedicated Mini Evaluation harness** → the product agent with a fixture toolset.
- **A network-summary endpoint** → computed from `GET /api/hubs`.
- **A reporting subsystem** → the conversation.
