"""Step 0 - snapshot official documentation pages as raw evidence (HTML saved unmodified).
hazards.fema.gov is attempted and its failure is logged (TLS reset from this network on 2026-12-02).
Usage:  python -I scripts/00_docs_snapshot.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from _http import fetch  # noqa: E402

PAGES = {
    "openmeteo_historical_weather_api.html": "https://open-meteo.com/en/docs/historical-weather-api",
    "openmeteo_terms.html": "https://open-meteo.com/en/terms",
    "openmeteo_licence.html": "https://open-meteo.com/en/licence",
    "openmeteo_pricing.html": "https://open-meteo.com/en/pricing",
    "census_geocoding_services_api.html": "https://geocoding.geo.census.gov/geocoder/Geocoding_Services_API.html",
    "fema_nri_home.html": "https://hazards.fema.gov/nri/",
    "fema_nri_expected_annual_loss.html": "https://hazards.fema.gov/nri/expected-annual-loss",
    "fema_nri_data_resources.html": "https://hazards.fema.gov/nri/data-resources",
    "fema_gov_nri_landing.html": "https://www.fema.gov/flood-maps/products-tools/national-risk-index",
}
for name, url in PAGES.items():
    fetch(url, None, "docs", name, timeout=30)
