"""Step 1 - verify hub coordinates -> county / FIPS / state / Census region / timezone.

Sources (all live, unauthenticated):
  * US Census Geocoder  geographies/coordinates (benchmark Public_AR_Current, vintage Current_Current)
  * Census TIGERweb tigerWMS_Current MapServer layers 62 (Census Regions) and 60 (Census Divisions)
  * IANA tz database zone1970.tab (validates the zone identifiers)
Timezone point lookup itself is cross-checked in 03_openmeteo.py via Open-Meteo timezone=auto.
Usage:  python -I scripts/01_geography.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _http import fetch  # noqa: E402

HUBS = json.loads((Path(__file__).parent / "hubs_proposed.json").read_text())
GEOCODER = "https://geocoding.geo.census.gov/geocoder/geographies/coordinates"
TIGER = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/tigerWMS_Current/MapServer/{layer}/query"

for h in HUBS:
    fetch(GEOCODER, {"x": h["lon"], "y": h["lat"], "benchmark": "Public_AR_Current",
                     "vintage": "Current_Current", "layers": "Counties,States", "format": "json"},
          "census", f"geocoder_{h['hub_id']}.json")
    for layer, tag in ((62, "region"), (60, "division")):
        fetch(TIGER.format(layer=layer),
              {"geometry": f"{h['lon']},{h['lat']}", "geometryType": "esriGeometryPoint", "inSR": "4326",
               "spatialRel": "esriSpatialRelIntersects", "outFields": "*", "returnGeometry": "false", "f": "json"},
              "census", f"tigerweb_{tag}_{h['hub_id']}.json")

# St. Louis City vs St. Louis County: query both county records from TIGERweb Counties (layer 82)
fetch(TIGER.format(layer=82), {"where": "STATE='29' AND COUNTY IN ('510','189')", "outFields": "GEOID,NAME,BASENAME,LSADC,FUNCSTAT",
                               "returnGeometry": "false", "f": "json"}, "census", "tigerweb_stlouis_city_vs_county.json")

# Safe invalid input: a point in the Atlantic Ocean (no county expected)
fetch(GEOCODER, {"x": -60.0, "y": 30.0, "benchmark": "Public_AR_Current", "vintage": "Current_Current",
                 "layers": "Counties", "format": "json"}, "census", "geocoder_invalid_ocean_point.json")

# IANA tz database zone list (identifier validation)
fetch("https://data.iana.org/time-zones/tzdb/zone1970.tab", None, "docs", "iana_zone1970.tab")
