# Product decisions (P1–P9)

**Status:** approved by the owner on 2026-12-02 after the owner and ChatGPT held a product design discussion following Phase 2.
- These decisions describe the **user experience**. How each one is implemented is defined once, in [architecture.md](architecture.md); this file only points there.
- Scope and order are in [implementation-plan.md](implementation-plan.md).
- Technical decisions D1–D21 and amendments A1–A8 are in [decisions.md](decisions.md).

| ID | Decision (summary) | Priority | Implemented by (see architecture.md) |
|---|---|---|---|
| P1 | **Product identity.** An *AI Weather Risk Analyst* for logistics resilience planning. The primary user is a risk analyst, and it is also useful to operations managers and decision-makers. The main interface is a conversational analytical workspace (like ChatGPT) with dynamic visualizations, **not** a large fixed dashboard | 1 | §1, §9 |
| P2 | **Welcome experience.** A clean chat screen, a concise overview of the configured network (computed from the registries), suggested starter questions that are ordinary prompts, and free-form input. **No LLM call when the app opens** | 1 | §9.1 |
| P3 | **Distribution hub management.** Starts with the 8 verified hubs. Add, edit and remove hubs through the UI, with a deterministic location workflow (Open-Meteo Geocoding, US Census Geocoder, county FIPS, coordinates, timezone). Ambiguity is shown explicitly; FEMA and weather data availability are verified; new hubs reach the agent automatically; history is preserved on edit or removal. No GIS infrastructure, and the LLM never invents coordinates or FIPS. **If this threatens core delivery, keep the configuration-driven registry and defer the UI** | 2 | §4.3, §6, §9.4 |
| P4 | **Flexible investigations.** Rank, compare (hubs, hazards, periods), select by region, filter by numeric thresholds, use arbitrary supported date ranges, compare periods, group by year (or another justified interval), describe trends, combine operations, and feed previous results into the next step. Composed from general tools; no question-specific tools. All filtering, aggregation and ranking is deterministic; short-term fluctuations are never presented as established trends | 1 (ranking, comparison, region, arbitrary periods) · 2 (thresholds, grouping and trends) | §4, §5 |
| P5 | **Evidence-grounded recommendations.** Prioritise hubs for resilience assessments, explain why, name the hazard drivers, suggest mitigation and preparedness *considerations*, and say what facility-specific data is needed. No fabricated company losses, shutdown probabilities, shipment delays, mitigation costs, returns or budget allocations | 1 | §4.4, §5.4 |
| P6 | **Dynamic presentation.** The agent chooses the presentation components and references existing evidence. The application builds all numeric presentation data. Requests like "show as a table", "as a line chart" or "only the top three" reuse existing results without new data retrieval. No fixed template | 1 (line charts need grouped results, Priority 2) | §5.4, §5.5, §9.2 |
| P7 | **Conversation history and export.** Multiple conversations, persistent history, resume, rename, delete, copy a response, CSV export of validated results. Executive summaries are written conversationally from evidence; there is no reporting subsystem; PDF is deferred | 1 (history, resume, copy) · 2 (rename, delete, CSV) | §6, §5.1, §9.3 |
| P8 | **Proactive insights.** The agent may look for extra relevant evidence, point out drivers and patterns, and suggest follow-ups. Suggestions are contextual and optional, within the execution budget. No background investigations | 1 (within budget) · 2 (follow-up suggestion chips) | §4.4, §5.4 |
| P9 | **Scope and priorities.** Priority 1: core product + all mandatory deliverables. Priority 2: product completeness after the core slice works. Priority 3: optional bonuses. Deferred: PDF, forecasting, authentication, multi-organization, budget optimisation, enterprise integrations, national building-loss percentiles, background processing infrastructure. Local execution only | — | [implementation-plan.md](implementation-plan.md) §2–§3 |

## Interpretation notes

These are proposals; they do not change P1–P9.

1. **P4 "trend analysis"** is implemented as **descriptive** period comparison: per-period values, first-to-last change, minimum and maximum. No regression, significance testing or projection. Every grouped result carries a fixed limitation saying it is descriptive and not a statistically established trend.
2. **P5 mitigation suggestions** come from the model's general knowledge, so they are presented as *general considerations, not site-specific engineering advice*. The facility data needed before investing is listed explicitly. Evaluations reject cost, probability, return and budget figures (implementation-plan §6).
3. **P3 "remove a hub"** means **archive**: the hub disappears from analysis and the agent's catalog, but old evidence keeps its snapshot of the hub. Editing a hub's location creates a new hub revision, so old evidence is never re-interpreted.
4. **P6 visualization changes** are honoured by referencing existing evidence. The agent can still call a tool if the change truly needs new data, for example a different period.

## Phase 3 review clarifications (owner, 2026-12-02; see D22–D30 in [decisions.md](decisions.md))

- **Scope:** all approved P1–P9 capabilities stay in scope. Priorities set the implementation **order**; features are not deferred automatically because of time estimates (D23).
- **P3:** hub management is built **through the UI** over one shared backend resolution and validation mechanism, after the vertical slice. The "defer the UI" fallback and any CLI-first workflow are **superseded by D26**.
- **P4:** numeric filters and top-N are built with ranking and comparison (M2). Grouping, period comparison, descriptive trends and line charts are built with historical weather (M3) (D25).
- **P9:** cloud deployment, voice, scheduled alerts, PDF reports and national building-loss percentiles stay outside the immediate scope. Streaming and live progress come after the core is stable (D30).
