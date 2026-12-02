---
paths:
  - "frontend/**/*.ts"
  - "frontend/**/*.tsx"
---
# Frontend rules

- **Types:** they come only from the generated OpenAPI client in `src/api/`. Regenerate it after any backend contract change; never hand-write API types.
- **Numbers:** render them exactly as `RunView` components provide them. One shared number formatter is used everywhere, including CSV, so displayed and exported values stay identical.
- **API calls:** relative `/api` base URL only. No global state library; React state and `fetch` are enough.
- **States:** every async view has loading, partial, failed and network-error states.
- **No LLM on load:** the welcome screen makes no model request; its network overview comes from `/api/hubs` and `/api/health`.
