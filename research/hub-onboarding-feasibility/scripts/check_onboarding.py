"""P3 feasibility check (Phase 3, time-boxed): can a new hub be resolved without GIS infrastructure?
Flow tested: place name -> Open-Meteo Geocoding candidates (ambiguity) -> chosen lat/lon ->
US Census Geocoder county FIPS -> FEMA NRI county record availability. Also: street address via
Census onelineaddress, and a non-US place. Free, unauthenticated APIs; raw responses saved unmodified.
Usage: python -I research/hub-onboarding-feasibility/scripts/check_onboarding.py
"""
import json, time, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

EV = Path(__file__).resolve().parents[1] / "evidence"
LOG = EV / "request_log.jsonl"

def fetch(url, params, name):
    full = url + "?" + urllib.parse.urlencode(params)
    t0, started = time.perf_counter(), datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    try:
        with urllib.request.urlopen(urllib.request.Request(full, headers={"User-Agent": "hub-onboarding-feasibility/0.1"}), timeout=30) as r:
            status, body, err = r.status, r.read(), None
    except Exception as e:
        status, body, err = getattr(e, "code", None), b"", f"{type(e).__name__}: {e}"
    (EV / name).write_bytes(body)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"request_utc": started, "url": full, "http_status": status,
                            "duration_ms": round((time.perf_counter() - t0) * 1000, 1), "bytes": len(body), "error": err,
                            "raw_response": f"evidence/{name}"}) + "\n")
    print(f"[{status}] {name}")
    return json.loads(body) if body else None

GEO = "https://geocoding-api.open-meteo.com/v1/search"
CENSUS = "https://geocoding.geo.census.gov/geocoder/geographies/"
FEMA = "https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0/query"

amb = fetch(GEO, {"name": "Columbus", "count": 10, "language": "en", "format": "json", "countryCode": "US"}, "om_geocode_columbus_us.json")
mem = fetch(GEO, {"name": "Memphis", "count": 5, "language": "en", "format": "json", "countryCode": "US"}, "om_geocode_memphis_us.json")
tor = fetch(GEO, {"name": "Toronto", "count": 3, "language": "en", "format": "json"}, "om_geocode_toronto.json")
c = mem["results"][0]
cty = fetch(CENSUS + "coordinates", {"x": c["longitude"], "y": c["latitude"], "benchmark": "Public_AR_Current",
                                     "vintage": "Current_Current", "layers": "Counties,States", "format": "json"}, "census_coords_memphis.json")
fips = cty["result"]["geographies"]["Counties"][0]["GEOID"]
fema = fetch(FEMA, {"where": f"STCOFIPS='{fips}'", "outFields": "STCOFIPS,COUNTY,STATEABBRV,COUNTYTYPE,NRI_VER,BUILDVALUE",
                    "returnGeometry": "false", "f": "json"}, f"fema_county_{fips}.json")
addr = fetch(CENSUS + "onelineaddress", {"address": "125 N Main St, Memphis, TN 38103", "benchmark": "Public_AR_Current",
                                         "vintage": "Current_Current", "layers": "Counties", "format": "json"}, "census_address_memphis_city_hall.json")
tor_c = tor["results"][0]
off = fetch(CENSUS + "coordinates", {"x": tor_c["longitude"], "y": tor_c["latitude"], "benchmark": "Public_AR_Current",
                                     "vintage": "Current_Current", "layers": "Counties", "format": "json"}, "census_coords_toronto.json")

summary = {
    "columbus_candidates": [{k: r.get(k) for k in ("name", "admin1", "admin2", "latitude", "longitude", "timezone", "population", "feature_code")}
                            for r in amb.get("results", [])],
    "memphis_top": {k: c.get(k) for k in ("name", "admin1", "admin2", "latitude", "longitude", "timezone", "population")},
    "memphis_county": {k: cty["result"]["geographies"]["Counties"][0].get(k) for k in ("GEOID", "NAME", "LSADC")},
    "fema_record": fema["features"][0]["attributes"] if fema.get("features") else None,
    "address_match": [{"matchedAddress": m["matchedAddress"], "coordinates": m["coordinates"],
                       "county": m["geographies"]["Counties"][0]["GEOID"]} for m in addr["result"]["addressMatches"]],
    "toronto_top": {k: tor_c.get(k) for k in ("name", "country_code", "admin1", "timezone")},
    "toronto_census_counties": off["result"]["geographies"].get("Counties"),
}
(EV.parent / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
print(json.dumps(summary, indent=2))
