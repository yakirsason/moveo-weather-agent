# Official documentation references (retrieved 2026-12-02 UTC)

| Source | URL | Status | Used for |
|---|---|---|---|
| FEMA NRI Counties feature layer (REST schema) | https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0?f=json | 200, saved `evidence/fema/layer_metadata.json` | Field names, types, aliases, `editingInfo` timestamps |
| FEMA NRI Counties ArcGIS item (owner `FEMA_NationalRiskIndex`) | https://www.arcgis.com/sharing/rest/content/items/39485e8035d446a5bff03259508ae355?f=json | 200, saved `evidence/fema/item_metadata.json` | **Version "December 2025 (1.20.0)"**, description, **FEMA Terms & Conditions and citation requirement** (`licenseInfo`) |
| FEMA NRI "Annualized Frequency <hazard>" ArcGIS items (10) | https://www.arcgis.com/sharing/rest/content/items/{id}?f=json | 200, saved `evidence/fema/frequency_items/` | Hazard definitions and **annualized-frequency units, documented for NRI v1.19 (March 2023) only** |
| FEMA_NationalRiskIndex item search | https://www.arcgis.com/sharing/rest/search?q=owner:FEMA_NationalRiskIndex | 200, saved `evidence/fema/arcgis_owner_items_search.json` | Inventory of official FEMA NRI services |
| FEMA NRI website (home, Expected Annual Loss, Data Resources) | https://hazards.fema.gov/nri/ … | **FAILED**: TLS connection reset (WinError 10054) on every attempt from curl, Python and a separate web-fetch agent. 0-byte files are kept in `evidence/docs/fema_nri_*.html` and the errors are in `request_log.jsonl` | The v1.20 Technical Documentation could **not** be retrieved |
| **FEMA NRI v1.20 Technical Documentation (closeout)** | https://www.fema.gov/sites/default/files/documents/fema_national-risk-index_technical-documentation.pdf | HTTP 403 to scripts. **Retrieved through the owner's Chrome with approval** (15,200,888 bytes, SHA-256 `dab49d31…e1e0`). Saved unmodified as `fema_national-risk-index_technical-documentation_v1.20.pdf` | Frequency units (Table 5, Appendix B), ALRB Eq. 15–16, `ALR_NPCTL` Eq. 17–19, peril mapping (Table 8). See `fema_v1.20_techdoc_findings.md` |
| FEMA.gov NRI landing page | https://www.fema.gov/flood-maps/products-tools/national-risk-index | **HTTP 403** (bot protection), even with a browser User-Agent | Not available |
| Open-Meteo Historical Weather API docs | https://open-meteo.com/en/docs/historical-weather-api | 200, saved `openmeteo_historical_weather_api.html` | Variables, units, models (`era5`, `era5_land`, `era5_seamless`, `era5_ensemble`, `ecmwf_ifs`, …), ERA5 0.25° from 1940 with a 5-day delay, `timezone` semantics, DST note, `elevation` and `cell_selection` |
| Open-Meteo Terms | https://open-meteo.com/en/terms | 200, saved `openmeteo_terms.html` | Free tier is **non-commercial only**: <10,000 calls/day, 5,000/hour, 600/minute |
| Open-Meteo Licence | https://open-meteo.com/en/licence | 200, saved `openmeteo_licence.html` | Data under **CC BY 4.0**, attribution required ("Weather data by Open-Meteo.com") |
| Open-Meteo Pricing | https://open-meteo.com/en/pricing | 200, saved `openmeteo_pricing.html` | Free tier for "evaluation and prototyping"; 300k calls/month |
| US Census Geocoding Services API | https://geocoding.geo.census.gov/geocoder/Geocoding_Services_API.html | 200, saved `census_geocoding_services_api.html` | `geographies/coordinates`, benchmark `Public_AR_Current`, vintage `Current_Current` |
| Census TIGERweb tigerWMS_Current MapServer | https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/tigerWMS_Current/MapServer | 200 | Layer 62 Census Regions, layer 60 Census Divisions, layer 82 Counties |
| IANA tz database `zone1970.tab` | https://data.iana.org/time-zones/tzdb/zone1970.tab | 200, saved `iana_zone1970.tab` | Validates timezone identifiers |
| NOAA NCEI Access Data Service, GHCN-Daily | https://www.ncei.noaa.gov/access/services/data/v1 | 200, saved `evidence/noaa/` | Supplementary check of modelled snowfall against station observations (Denver Intl, USW00003017) |

## Statements from the FEMA terms (item `licenseInfo`, verbatim excerpts)

- "The National Risk Index data are meant for planning purposes only. This National Risk Index dataset was created for broad nationwide comparisons and is not a substitute for localized risk assessment analysis."
- Required citation: "This product uses the Federal Emergency Management Agency's National Risk Index dataset API or downloadable datasets but is not endorsed by FEMA. The Federal Government or FEMA cannot vouch for the data or analyses derived from these data after the data have been retrieved from the Agency's website(s)."
- "Users should cite the specific API endpoint or downloadable dataset (including the version) … Users should cite the date and preferably the time when the FEMA data are accessed."
- "…agree not to reverse engineer, decompile, or attempt to access or derive the underlying datasets…" Recomputing ALRB from published fields is arithmetic on published values, not derivation of underlying inputs. Owner awareness is still recommended.
- FEMA and DHS logos and seals must not be used without written authorization.
