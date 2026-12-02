# Weather Risk Intelligence Agent (MOVEO home assignment)

This agent helps a US logistics company decide which distribution hubs to prioritize for long-term weather-resilience investment. It uses FEMA National Risk Index data, with Open-Meteo historical weather for context.

## Status

| Phase | State | Where |
|---|---|---|
| 1. Data feasibility and risk methodology validation | **Done: CONDITIONAL PASS**, waiting for owner decisions | [research/data-feasibility/findings.md](research/data-feasibility/findings.md) |
| 2. Product planning, architecture and implementation | Not started. Needs explicit approval | — |

## Start here

- [Feasibility report](research/data-feasibility/findings.md): the 12 acceptance gates, numerical answers to the four example questions, and the methodology findings. **Section 11** lists the decisions that need approval.
- [Research README](research/data-feasibility/README.md): how to reproduce every request and calculation (Python standard library only).
- [Results tables](research/data-feasibility/results/tables.md) and [machine-readable results](research/data-feasibility/results/).
- [Raw evidence](research/data-feasibility/evidence/), including [request log](research/data-feasibility/evidence/request_log.jsonl) and [documentation references](research/data-feasibility/evidence/docs/references.md).

## Attribution

This product uses the Federal Emergency Management Agency's National Risk Index dataset API but is not endorsed by FEMA. Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0).
