"""Step 2 - FEMA National Risk Index (county layer) live validation.

Endpoint (FEMA-owned ArcGIS Online feature service, no auth):
  https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0
Saves: layer schema, ArcGIS item metadata (version / terms), per-hub records,
a combined 8-hub query, national missing-data statistics, and invalid-input responses.
Usage:  python -I scripts/02_fema_nri.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _http import fetch  # noqa: E402

HUBS = json.loads((Path(__file__).parent / "hubs_proposed.json").read_text())
LAYER = "https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0"
ITEM = "https://www.arcgis.com/sharing/rest/content/items/39485e8035d446a5bff03259508ae355"
HAZ = ["WNTW", "CWAV", "ISTM", "IFLD", "CFLD", "HRCN", "TRND", "HAIL", "SWND", "HWAV"]
SUFFIX = ["EVNTS", "AFREQ", "EXP_AREA", "EXPB", "HLRB", "HLRR", "EALB", "EALT", "EALS", "EALR",
          "ALRB", "ALR_NPCTL", "RISKV", "RISKS", "RISKR"]
GENERAL = ["OBJECTID", "NRI_ID", "STCOFIPS", "STATEFIPS", "COUNTYFIPS", "COUNTY", "COUNTYTYPE", "STATE",
           "STATEABBRV", "POPULATION", "BUILDVALUE", "AREA", "EAL_VALB", "ALR_VALB", "ALR_NPCTL",
           "RISK_SCORE", "RISK_RATNG", "EAL_SCORE", "EAL_RATNG", "NRI_VER"]
OUT = ",".join(GENERAL + [f"{h}_{s}" for h in HAZ for s in SUFFIX])

# 1. metadata
fetch(LAYER, {"f": "json"}, "fema", "layer_metadata.json")
fetch(ITEM, {"f": "json"}, "fema", "item_metadata.json")
fetch(LAYER.rsplit("/", 1)[0], {"f": "json"}, "fema", "service_metadata.json")

# 2. one request per hub (latency per request) - all attributes, no geometry
for h in HUBS:
    fetch(LAYER + "/query", {"where": f"STCOFIPS='{h['proposed_fips']}'", "outFields": "*",
                             "returnGeometry": "false", "f": "json"}, "fema", f"county_{h['hub_id']}_allfields.json")

# 3. one combined request for the 8 hubs, selected fields only
fips = ",".join(f"'{h['proposed_fips']}'" for h in HUBS)
fetch(LAYER + "/query", {"where": f"STCOFIPS IN ({fips})", "outFields": OUT, "returnGeometry": "false",
                         "orderByFields": "STCOFIPS", "f": "json"}, "fema", "hubs_selected_fields.json")

# 4. uniqueness / dataset-wide checks
fetch(LAYER + "/query", {"where": "1=1", "returnCountOnly": "true", "f": "json"}, "fema", "count_all.json")
# (first attempt with statisticType countDistinct is kept as evidence: the service rejects it with
#  HTTP 200 + {"error":{"code":400,..."'outStatistics' parameter is invalid"}})
fetch(LAYER + "/query", {"where": "1=1", "returnGeometry": "false", "f": "json",
                         "outStatistics": json.dumps([
                             {"statisticType": "count", "onStatisticField": "STCOFIPS", "outStatisticFieldName": "n"},
                             {"statisticType": "countDistinct", "onStatisticField": "STCOFIPS", "outStatisticFieldName": "n_distinct"}])},
      "fema", "stcofips_distinct.json")
fetch(LAYER + "/query", {"where": "1=1", "outFields": "STCOFIPS", "returnDistinctValues": "true",
                         "returnCountOnly": "true", "returnGeometry": "false", "f": "json"},
      "fema", "stcofips_distinct_count.json")
fetch(LAYER + "/query", {"where": "1=1", "returnGeometry": "false", "f": "json", "groupByFieldsForStatistics": "STCOFIPS",
                         "having": "COUNT(OBJECTID) > 1",
                         "outStatistics": json.dumps([{"statisticType": "count", "onStatisticField": "OBJECTID",
                                                       "outStatisticFieldName": "n"}])},
      "fema", "stcofips_duplicates.json", post=True)
fetch(LAYER + "/query", {"where": "1=1", "returnGeometry": "false", "groupByFieldsForStatistics": "NRI_VER", "f": "json",
                         "outStatistics": json.dumps([{"statisticType": "count", "onStatisticField": "OBJECTID",
                                                       "outStatisticFieldName": "n"}])},
      "fema", "nri_ver_distribution.json")
fetch(LAYER + "/query", {"where": "STCOFIPS IN ('29510','29189')", "outFields": "STCOFIPS,COUNTY,COUNTYTYPE,BUILDVALUE,NRI_VER",
                         "returnGeometry": "false", "f": "json"}, "fema", "stlouis_city_vs_county.json")

# 5. national missing-data semantics per hazard: rating categories vs ALRB / EALB / AFREQ null-ness
for hz in HAZ:
    stats = [{"statisticType": "count", "onStatisticField": "OBJECTID", "outStatisticFieldName": "n_rows"}]
    for s in ("ALRB", "EALB", "AFREQ", "EXPB", "RISKS"):
        stats += [{"statisticType": "count", "onStatisticField": f"{hz}_{s}", "outStatisticFieldName": f"nonnull_{s}"},
                  {"statisticType": "min", "onStatisticField": f"{hz}_{s}", "outStatisticFieldName": f"min_{s}"},
                  {"statisticType": "max", "onStatisticField": f"{hz}_{s}", "outStatisticFieldName": f"max_{s}"}]
    fetch(LAYER + "/query", {"where": "1=1", "returnGeometry": "false", "f": "json",
                             "groupByFieldsForStatistics": f"{hz}_EALR,{hz}_RISKR",
                             "outStatistics": json.dumps(stats)}, "fema", f"national_semantics_{hz}.json", post=True)

# 6. invalid / edge inputs (safe)
fetch(LAYER + "/query", {"where": "STCOFIPS='99999'", "outFields": "STCOFIPS", "f": "json"}, "fema", "invalid_unknown_fips.json")
fetch(LAYER + "/query", {"where": "STCOFIPS=17031", "outFields": "STCOFIPS", "f": "json"}, "fema", "invalid_numeric_fips_no_quotes.json")
fetch(LAYER + "/query", {"where": "STCOFIPS='8031'", "outFields": "STCOFIPS", "f": "json"}, "fema", "invalid_fips_without_leading_zero.json")
fetch(LAYER + "/query", {"where": "STCOFIPS='17031'", "outFields": "NOT_A_FIELD", "f": "json"}, "fema", "invalid_unknown_field.json")
fetch(LAYER + "/query", {"where": "STCOFIPS=='17031", "outFields": "STCOFIPS", "f": "json"}, "fema", "invalid_malformed_where.json")
fetch(LAYER.replace("/FeatureServer/0", "/FeatureServer/7"), {"f": "json"}, "fema", "invalid_layer_id.json")
