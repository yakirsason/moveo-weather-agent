"""Step 3b - supplementary cross-check of modelled Denver snowfall against NOAA NCEI GHCN-Daily
station observations (Denver International Airport, USW00003017; ~30 km NE of the hub coordinate).
One request, no token. Not a replacement for Open-Meteo - only a modelled-vs-measured sanity check.
Usage:  python -I scripts/03b_noaa_crosscheck.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from _http import fetch  # noqa: E402

fetch("https://www.ncei.noaa.gov/access/services/data/v1",
      {"dataset": "daily-summaries", "stations": "USW00003017", "startDate": "2025-01-01", "endDate": "2025-12-31",
       "dataTypes": "SNOW,PRCP", "format": "json", "units": "metric", "includeAttributes": "true"},
      "noaa", "ghcnd_USW00003017_2025_snow.json", timeout=90)
