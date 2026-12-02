---
paths:
  - "backend/**/*.py"
---
# Backend rules

- **Pure core:** `engine.py` and `metrics.py` are pure and deterministic. They do no I/O, import neither `store` nor `agent`, and take a clock instead of calling `now()`.
- **SQL:** all of it lives in `store.py`, as named functions with parameterised queries. Each action uses a fixed number of queries, with no N+1 (`docs/dev-workflow.md` §6).
- **Tool wrappers:** validate → resolve the period with the clock → check reuse via `request_key` → engine → store immutable evidence → return a compact `Matrix`.
- **Bad tool requests:** raise `ModelRetry` with a corrective message. Never guess hub IDs, coordinates or FIPS.
- **Adding a metric** takes four things: a registry entry, a calc function, a golden unit test, and an eval case if it is user-facing.
- **Typing:** use the typed models from `contracts.py` at every boundary; no ad-hoc dicts cross modules.
- **Secrets:** never log or trace them. Config values for keys are read from env and redacted when printed.
