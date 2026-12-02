"""Step 3 - Open-Meteo Historical Weather API live validation (no API key; free non-commercial tier).

Requests (bounded: ~16 calls):
  * Denver 2025 daily snowfall, models=era5, timezone=America/Denver (mandatory investigation)
  * Denver 2025 daily snowfall, default model (best_match) for model-sensitivity comparison
  * 8 hubs x 2025 x 7 daily variables, models=era5, timezone=auto (also cross-checks IANA zone)
  * invalid-input cases
Usage:  python -I scripts/03_openmeteo.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _http import fetch  # noqa: E402

HUBS = json.loads((Path(__file__).parent / "hubs_proposed.json").read_text())
API = "https://archive-api.open-meteo.com/v1/archive"
DAILY = "snowfall_sum,temperature_2m_min,temperature_2m_max,precipitation_sum,rain_sum,wind_speed_10m_max,wind_gusts_10m_max"
YEAR = {"start_date": "2025-01-01", "end_date": "2025-12-31"}

denver = {"latitude": 39.7392, "longitude": -104.9903, "timezone": "America/Denver", **YEAR}
fetch(API, {**denver, "daily": "snowfall_sum", "models": "era5"}, "openmeteo", "denver_2025_snowfall_era5.json")
fetch(API, {**denver, "daily": "snowfall_sum"}, "openmeteo", "denver_2025_snowfall_best_match.json")
fetch(API, {**denver, "daily": "snowfall_sum", "models": "era5_land"}, "openmeteo", "denver_2025_snowfall_era5_land.json")

for h in HUBS:
    fetch(API, {"latitude": h["lat"], "longitude": h["lon"], "timezone": "auto", "daily": DAILY,
                "models": "era5", **YEAR}, "openmeteo", f"hub_2025_daily_era5_{h['hub_id']}.json")

# invalid / edge inputs (safe)
fetch(API, {**denver, "daily": "snowfall_total"}, "openmeteo", "invalid_variable_name.json")
fetch(API, {**denver, "daily": "snowfall_sum", "start_date": "2025-12-31", "end_date": "2025-01-01"}, "openmeteo", "invalid_reversed_dates.json")
fetch(API, {**denver, "daily": "snowfall_sum", "models": "not_a_model"}, "openmeteo", "invalid_model.json")
fetch(API, {**denver, "daily": "snowfall_sum", "models": "era5", "start_date": "2026-11-25", "end_date": "2026-12-01"},
      "openmeteo", "edge_recent_week_era5_delay.json")
fetch(API, {"latitude": 39.7392, "longitude": -104.9903, "daily": "snowfall_sum", **YEAR}, "openmeteo", "edge_daily_without_timezone.json")
