# Hub onboarding feasibility check (P3, Phase 3)

A time-boxed check, run on 2026-12-02 at about 11:00 UTC. The question: can a new distribution hub be resolved deterministically, using only the APIs the product already uses and no GIS infrastructure?

**Run:** `python -I research/hub-onboarding-feasibility/scripts/check_onboarding.py`. It uses the Python standard library only and free, unauthenticated APIs, with 7 requests.

**Outputs:**
- `evidence/`: raw responses, saved unmodified;
- `evidence/request_log.jsonl`: request metadata;
- `summary.json`: the extracted facts.

## Findings

| Step | Result |
|---|---|
| Open-Meteo Geocoding, "Columbus", US only | 10 candidates in 10 states, each with county name, coordinates, IANA timezone and population. Ambiguity is explicit, so the user must choose |
| Census `geographies/coordinates` (Memphis) | Shelby County, FIPS `47157` |
| FEMA NRI `STCOFIPS='47157'` | Record present, NRI "December 2025" |
| Census `onelineaddress`, "125 N Main St, Memphis, TN 38103" (a public building) | One match: coordinates + county `47157` |
| "Toronto" | `country_code: CA`; Census returns no county, so it is rejected |

**Conclusion:** feasible. The design is in [docs/architecture.md](../../docs/architecture.md) §4.3; the rationale is in [docs/architecture-review.md](../../docs/architecture-review.md) §9.3.

**Not checked:** the attribution requirements of Open-Meteo Geocoding data. Verify before shipping the hub-management UI.
