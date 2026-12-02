"""Step 2b - official FEMA (ArcGIS Online, owner FEMA_NationalRiskIndex) item metadata for the
per-hazard 'Annualized Frequency' layers; used as documentation of frequency units/periods because
hazards.fema.gov reset every TLS connection from this network during the study.
Usage:  python -I scripts/02b_fema_frequency_docs.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from _http import fetch  # noqa: E402

ITEMS = {"SWND": "777b28b6ca9249d2a6eb7ec338a93ac2", "HWAV": "014e8bbbc9be4ba7965612d59af522cb",
         "HRCN": "5932ad5fe2884352be6baacac965a7ea", "CFLD": "dec29df985c84fb2b2c6ed2c429670ab",
         "WNTW": "03e4958510f74872ab4fe5a0ac8485d1", "IFLD_riverine_item": "8e5be1477a9644978f45f753fc47b723",
         "TRND": "fbb6914cabe4446e88ca5cace1bcd28c", "HAIL": "ac07ec5e54cd43aba5494cf74f1497cf",
         "ISTM": "18fbab9d5bc247f081d46b7ba160262e", "CWAV": "290343e0b0d249f2aee523f3af5013c1"}
for hz, item in ITEMS.items():
    fetch(f"https://www.arcgis.com/sharing/rest/content/items/{item}", {"f": "json"}, "fema/frequency_items", f"item_{hz}.json")
