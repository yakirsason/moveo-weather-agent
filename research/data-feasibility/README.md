# Phase 1: Data feasibility and risk methodology validation

This directory is research only. It contains no product code. The report is in [findings.md](findings.md).

## Layout

| Path | Contents |
|---|---|
| `scripts/` | Small, reproducible research scripts. They use the Python 3 standard library only (no pip installs) |
| `scripts/hubs_proposed.json` | The 8 MVP hubs. To add a hub, append an entry and re-run the scripts |
| `evidence/` | Unmodified raw API responses, plus `request_log.jsonl`, which records one line per request: UTC time, method, URL/body, status, duration, bytes, error |
| `evidence/docs/` | Snapshots of the official documentation and [references.md](evidence/docs/references.md) |
| `results/` | Processed, machine-readable JSON/CSV and `tables.md` |

## Reproduce

Run from this directory with Python ≥ 3.10. The scripts need internet access. No API keys or credentials are used.

```bash
python -I scripts/00_docs_snapshot.py      # official docs (FEMA site currently fails: TLS reset)
python -I scripts/01_geography.py          # Census Geocoder + TIGERweb region/division + IANA zones
python -I scripts/02_fema_nri.py           # FEMA NRI live queries, schema, semantics, invalid inputs (~40 calls)
python -I scripts/02b_fema_frequency_docs.py
python -I scripts/02c_fema_national_alrb.py   # closeout: 3,232-county ALRB for building-only percentiles (2 calls)
python -I scripts/03_openmeteo.py          # Open-Meteo ERA5, Denver + 8 hubs, invalid inputs (16 calls)
python -I scripts/03b_noaa_crosscheck.py   # 1 NOAA GHCN-D call (supplementary)
python -I scripts/04_analyze.py            # OFFLINE: evidence/ -> results/
python -I scripts/05_tables.py             # OFFLINE: results/ -> results/tables.md
```

The FEMA v1.20 Technical Documentation PDF cannot be fetched by script (fema.gov returns HTTP 403). It was saved through a browser at closeout; its SHA-256 and retrieval details are in `evidence/docs/fema_v1.20_techdoc_findings.md`.

`04_analyze.py` and `05_tables.py` read only the saved evidence. They reproduce every number in the report without any network access. Re-running steps 00–03 overwrites the raw files and appends new lines to `request_log.jsonl`.

## Key results files

| Question | File |
|---|---|
| Verified hub registry | `results/hub_registry.json`, `.csv` |
| Full FEMA hazard profiles | `results/fema_hub_profiles.json`, `results/fema_hub_hazard_long.csv` |
| ALRB = EALB / BUILDVALUE verification | `results/alrb_verification.csv`, `results/alrb_verification_summary.json` |
| Aggregate and category rankings | `results/aggregate_rankings.json` |
| Midwest winter ranking | `results/midwest_winter_ranking.json` |
| Miami vs Houston | `results/miami_vs_houston.json` |
| Dallas breakdown | `results/dallas_breakdown.json` |
| Denver 2025 snowfall | `results/denver_snowfall_2025.json`, `results/denver_snowfall_2025_station_crosscheck.json` |
| 8-hub 2025 weather summary | `results/hub_weather_2025_summary.json`, `.csv` |
| Missing-data semantics | `results/missing_data_assessment.json` |
| Frequency basis check | `results/afreq_basis_check.csv`, `results/afreq_basis_summary.json` |
| API latency | `results/api_performance.json` |
| Building-only national percentile basis (closeout) | `results/national_building_percentile_basis.json` |
| FEMA v1.20 documentation check (closeout) | `evidence/docs/fema_v1.20_techdoc_findings.md` |

## Attribution

- This product uses the Federal Emergency Management Agency's National Risk Index dataset API or downloadable datasets but is not endorsed by FEMA. The Federal Government or FEMA cannot vouch for the data or analyses derived from these data after the data have been retrieved from the Agency's website(s). Source: NRI Counties FeatureServer (https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0), version December 2025 (1.20.0), accessed 2026-12-02 09:39–10:18 UTC.
- Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0), using the ERA5 reanalysis from Copernicus Climate Change Service.
- Station cross-check: NOAA NCEI GHCN-Daily.
