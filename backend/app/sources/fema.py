"""FEMA National Risk Index (Counties, v1.20): consolidated query, D10 status normalisation and a
cache keyed by county x NRI version.

Cache policy: only COMPLETE, validated responses are persisted (every requested county present, no
ArcGIS error, NRI_VER known). A partial response is returned as-is (missing counties become
`unavailable` downstream) and nothing from it is cached, so the missing counties are retried next time.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from app import store
from app.contracts import (
    CacheOutcome,
    CellStatus,
    FemaCountyRecord,
    FemaHazardValues,
    HazardCode,
    SourceErrorCode,
    SourceRef,
)
from app.sources.http import Deadline, SourceError, SourceHttp

FEMA_URL = "https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/National_Risk_Index_Counties/FeatureServer/0"
FEMA_QUERY_URL = FEMA_URL + "/query"
FEMA_EXPECTED_VERSION = "December 2025"
FEMA_SOURCE_NAME = "FEMA National Risk Index (Counties)"
FEMA_ATTRIBUTION = (
    "This product uses the Federal Emergency Management Agency's National Risk Index dataset API or "
    "downloadable datasets but is not endorsed by FEMA. The Federal Government or FEMA cannot vouch for the "
    "data or analyses derived from these data after the data have been retrieved from the Agency's "
    "website(s)."
)
_HAZARD_FIELDS = ("ALRB", "EALB", "EXPB", "AFREQ", "EALR")
FEMA_FIELDS = ",".join(
    ["STCOFIPS", "COUNTY", "STATEABBRV", "BUILDVALUE", "NRI_VER"]
    + [f"{h.value}_{s}" for h in HazardCode for s in _HAZARD_FIELDS]
)
FEMA_CACHE_SOURCE = "fema_nri"
_STANDARD_RATINGS = {"Very Low", "Relatively Low", "Relatively Moderate", "Relatively High", "Very High"}


def normalise(attributes: dict[str, Any]) -> FemaCountyRecord:
    """D10 status rules: Not Applicable -> not_applicable (null values); Insufficient Data ->
    insufficient_data (never 0); No Expected Annual Losses or a reported 0 -> zero; standard rating with a
    value -> value; any inconsistent combination -> unavailable (conservative)."""
    hazards: dict[HazardCode, FemaHazardValues] = {}
    for h in HazardCode:

        def num(suffix: str, h: HazardCode = h) -> float | None:
            v = attributes.get(f"{h.value}_{suffix}")
            return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else None

        raw_label = attributes.get(f"{h.value}_EALR")
        label = raw_label if isinstance(raw_label, str) else None
        alrb = num("ALRB")
        if label == "Not Applicable":
            status = CellStatus.NOT_APPLICABLE if alrb is None else CellStatus.UNAVAILABLE
        elif label == "Insufficient Data":
            status = CellStatus.INSUFFICIENT_DATA if alrb is None else CellStatus.UNAVAILABLE
        elif label == "No Expected Annual Losses":
            status = CellStatus.ZERO if alrb == 0 else CellStatus.UNAVAILABLE
        elif label in _STANDARD_RATINGS and alrb is not None:
            status = CellStatus.ZERO if alrb == 0 else CellStatus.VALUE
        else:
            status = CellStatus.UNAVAILABLE
        usable = status in (CellStatus.VALUE, CellStatus.ZERO)
        hazards[h] = FemaHazardValues(
            status=status,
            alrb=alrb if usable else None,
            ealb=num("EALB") if usable else None,
            expb=num("EXPB") if usable else None,
            afreq=num("AFREQ") if usable else None,
            ealr_label=label,
        )
    return FemaCountyRecord(
        stcofips=str(attributes["STCOFIPS"]),
        county=str(attributes.get("COUNTY") or ""),
        state=str(attributes.get("STATEABBRV") or ""),
        nri_version=str(attributes.get("NRI_VER") or ""),
        building_value=float(attributes["BUILDVALUE"]),
        hazards=hazards,
    )


def _arcgis_retry_reason(body: dict[str, Any]) -> str | None:
    """ArcGIS reports errors inside HTTP 200; server-side (>=500) ones are retryable."""
    error = body.get("error")
    if isinstance(error, dict) and isinstance(error.get("code"), int) and error["code"] >= 500:
        return f"ArcGIS error {error['code']}: {error.get('message')}"
    return None


class FemaClient:
    def __init__(self, http: SourceHttp) -> None:
        self._http = http

    @staticmethod
    def cache_key(fips: str) -> str:
        return f"fema:county:{fips}:nri:{FEMA_EXPECTED_VERSION}"

    async def counties(
        self, fips_codes: Iterable[str], *, deadline: Deadline | None = None
    ) -> tuple[dict[str, FemaCountyRecord], SourceRef]:
        """Normalised records for the requested counties; counties FEMA did not return are absent.

        `deadline` (the run's remaining time) bounds the request and its retries (sources/http.py)."""
        wanted = sorted(set(fips_codes))
        attrs_by_fips: dict[str, dict[str, Any]] = {}
        accessed: list[str] = []
        for fips in wanted:
            key = self.cache_key(fips)
            row = await self._http.cache_get(key)
            self._http.record_cache(
                FEMA_CACHE_SOURCE, key, CacheOutcome.MISS if row is None else CacheOutcome.HIT
            )
            if row is not None:
                attrs_by_fips[fips] = json.loads(row["payload_json"])
                accessed.append(row["fetched_at"])
        missing = [f for f in wanted if f not in attrs_by_fips]
        if missing:
            fresh = await self._http.dedupe(
                "fema:" + ",".join(missing), lambda: self._fetch(missing, deadline)
            )
            attrs_by_fips.update(fresh)
            accessed.append(store.now_iso())
            complete = set(fresh) == set(missing) and all(a.get("NRI_VER") for a in fresh.values())
            if complete:
                for fips, attrs in fresh.items():
                    await self._http.cache_put(
                        key=self.cache_key(fips),
                        source=FEMA_CACHE_SOURCE,
                        request_json=json.dumps({"stcofips": fips, "fields": "selected"}),
                        payload_json=json.dumps(attrs),
                        dataset_version=str(attrs["NRI_VER"]),
                        fresh_until=None,  # release-based: refreshed only on an NRI version change
                    )
        records = {fips: normalise(a) for fips, a in attrs_by_fips.items()}
        versions = sorted({r.nri_version for r in records.values() if r.nri_version})
        source = SourceRef(
            name=FEMA_SOURCE_NAME,
            dataset_version=", ".join(versions) or None,
            url=FEMA_URL,
            accessed_at=datetime.fromisoformat(max(accessed)) if accessed else None,
            attribution_text=FEMA_ATTRIBUTION,
        )
        return records, source

    async def _fetch(self, fips_codes: list[str], deadline: Deadline | None) -> dict[str, dict[str, Any]]:
        where = "STCOFIPS IN (" + ",".join(f"'{f}'" for f in fips_codes) + ")"
        body = await self._http.post_json(
            FEMA_QUERY_URL,
            {"where": where, "outFields": FEMA_FIELDS, "returnGeometry": "false", "f": "json"},
            retry_on_body=_arcgis_retry_reason,
            deadline=deadline,
            source=FEMA_CACHE_SOURCE,
        )
        if "error" in body:
            error = body["error"] if isinstance(body["error"], dict) else {}
            raise SourceError(  # server-side (>= 500) errors were already retried by SourceHttp
                f"FEMA NRI ArcGIS error {error.get('code')}: {error.get('message')}",
                code=SourceErrorCode.REJECTED,
            )
        features = body.get("features")
        if not isinstance(features, list):
            raise SourceError("FEMA NRI response has no 'features' list")
        return {
            str(f["attributes"]["STCOFIPS"]): f["attributes"]
            for f in features
            if isinstance(f, dict)
            and isinstance(f.get("attributes"), dict)
            and f["attributes"].get("STCOFIPS")
        }
