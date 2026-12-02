"""Step 2c (closeout) - national per-county building ALRB + EALR for the 10 selected hazards.

Why: FEMA's _ALR_NPCTL mixes building, population and agriculture loss-rate percentiles
(Technical Documentation v1.20, Eq. 17-19), so it cannot place our building-only index nationally.
These 2 paginated requests let 04_analyze.py compute a transparent building-only national percentile.
Usage:  python -I scripts/02c_fema_national_alrb.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _http import fetch  # noqa: E402

LAYER = "https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0/query"
HAZ = ["WNTW", "CWAV", "ISTM", "IFLD", "CFLD", "HRCN", "TRND", "HAIL", "SWND", "HWAV"]
FIELDS = ",".join(["OBJECTID", "STCOFIPS", "NRI_VER"] + [f"{h}_ALRB" for h in HAZ] + [f"{h}_EALR" for h in HAZ])
for page, offset in enumerate((0, 2000)):  # 3,232 counties; maxRecordCount = 2000
    fetch(LAYER, {"where": "1=1", "outFields": FIELDS, "returnGeometry": "false", "orderByFields": "OBJECTID",
                  "resultOffset": offset, "resultRecordCount": 2000, "f": "json"},
          "fema", f"national_alrb_page{page}.json", post=True)
