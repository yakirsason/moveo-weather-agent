"""Hub location resolution sources (M7, D26): Open-Meteo Geocoding (places, GeoNames data) and the US
Census Geocoder (street addresses -> coordinates; coordinates -> county FIPS and state).

Onboarding only, interactive and rare: responses are not cached (docs/architecture.md §7). All calls go
through the shared `SourceHttp` (timeout, bounded retries, concurrency limit).

Terms (verified 2026-12-02, recorded in docs/progress-log.md):
- Open-Meteo: API data under CC BY 4.0; the free API is non-commercial only (<10,000 calls/day, 600/min).
  Its location database is GeoNames (CC BY 4.0); the geocoding docs credit "Location data based on GeoNames".
- US Census Geocoder: no attribution or rate-limit statement on the service page; the Census API terms ask
  services to display a non-endorsement notice, which the UI shows (CENSUS_ATTRIBUTION).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.contracts import SourceRef
from app.sources.http import SourceError, SourceHttp

OPEN_METEO_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
CENSUS_COORDINATES_URL = "https://geocoding.geo.census.gov/geocoder/geographies/coordinates"
CENSUS_ADDRESS_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
CENSUS_BENCHMARK = "Public_AR_Current"
CENSUS_VINTAGE = "Current_Current"

GEOCODING_SOURCE = SourceRef(
    name="Open-Meteo Geocoding API",
    url="https://open-meteo.com/en/docs/geocoding-api",
    attribution_text=(
        "Location search by Open-Meteo.com (CC BY 4.0); location data based on GeoNames "
        "(geonames.org, CC BY 4.0)."
    ),
)
CENSUS_ATTRIBUTION = (
    "County, state and address matching by the US Census Bureau Geocoder. This product uses the Census "
    "Bureau's geocoding services but is not endorsed or certified by the Census Bureau."
)
CENSUS_SOURCE = SourceRef(
    name="US Census Bureau Geocoder",
    url="https://geocoding.geo.census.gov/geocoder/",
    attribution_text=CENSUS_ATTRIBUTION,
)


@dataclass(frozen=True)
class PlaceResult:
    """One Open-Meteo Geocoding result (GeoNames)."""

    geonames_id: str | None
    name: str
    lat: float
    lon: float
    country_code: str | None
    country: str | None
    admin1: str | None
    admin2: str | None
    timezone: str | None
    population: int | None
    feature_code: str | None


@dataclass(frozen=True)
class AddressMatch:
    """One Census onelineaddress match."""

    matched_address: str
    lat: float
    lon: float
    city: str | None
    state: str | None
    zip: str | None


@dataclass(frozen=True)
class CountyResult:
    """The county containing a point, from Census geographies/coordinates."""

    county_fips: str  # 5-character string (D10)
    county_name: str
    state_fips: str  # 2-character string
    state_abbrev: str | None
    state_name: str | None
    place_name: str | None = None  # Census incorporated place or CDP at the point (timezone lookup hint)


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def parse_places(body: dict[str, Any]) -> list[PlaceResult]:
    results = body.get("results") or []
    if not isinstance(results, list):
        raise SourceError("Open-Meteo Geocoding response has no 'results' list")
    places: list[PlaceResult] = []
    for r in results:
        if not isinstance(r, dict):
            continue
        lat, lon, name = _num(r.get("latitude")), _num(r.get("longitude")), _str(r.get("name"))
        if lat is None or lon is None or name is None:
            continue  # unusable record: never guess coordinates
        population = r.get("population")
        places.append(
            PlaceResult(
                geonames_id=str(r["id"]) if isinstance(r.get("id"), int) else None,
                name=name,
                lat=lat,
                lon=lon,
                country_code=_str(r.get("country_code")),
                country=_str(r.get("country")),
                admin1=_str(r.get("admin1")),
                admin2=_str(r.get("admin2")),
                timezone=_str(r.get("timezone")),
                population=population if isinstance(population, int) and population >= 0 else None,
                feature_code=_str(r.get("feature_code")),
            )
        )
    return places


def parse_address_matches(body: dict[str, Any]) -> list[AddressMatch]:
    result = body.get("result")
    if not isinstance(result, dict):
        raise SourceError("Census Geocoder response has no 'result'")
    matches: list[AddressMatch] = []
    for m in result.get("addressMatches") or []:
        if not isinstance(m, dict) or not isinstance(m.get("coordinates"), dict):
            continue
        lon, lat = _num(m["coordinates"].get("x")), _num(m["coordinates"].get("y"))
        address = _str(m.get("matchedAddress"))
        if lat is None or lon is None or address is None:
            continue
        parts = m.get("addressComponents") if isinstance(m.get("addressComponents"), dict) else {}
        matches.append(
            AddressMatch(
                matched_address=address,
                lat=lat,
                lon=lon,
                city=_str(parts.get("city")),
                state=_str(parts.get("state")),
                zip=_str(parts.get("zip")),
            )
        )
    return matches


def parse_county(body: dict[str, Any]) -> CountyResult | None:
    """None when the point lies in no US county (outside the US, offshore). An empty `geographies` object
    or an empty `Counties` list both mean "no county" (Phase 1: an ocean point returns `Counties: []`)."""
    result = body.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("geographies"), dict):
        raise SourceError("Census Geocoder response has no 'result.geographies'")
    geographies = result["geographies"]
    counties = geographies.get("Counties") or []
    if not counties or not isinstance(counties[0], dict):
        return None
    county = counties[0]
    geoid = county.get("GEOID")
    if not isinstance(geoid, str) or len(geoid) != 5 or not geoid.isdigit():
        raise SourceError(f"Census Geocoder returned an invalid county GEOID {geoid!r}")
    states = geographies.get("States") or []
    state = states[0] if states and isinstance(states[0], dict) else {}
    places = (geographies.get("Incorporated Places") or []) + (
        geographies.get("Census Designated Places") or []
    )
    place = places[0] if places and isinstance(places[0], dict) else {}
    return CountyResult(
        county_fips=geoid,
        county_name=_str(county.get("NAME")) or geoid,
        state_fips=geoid[:2],
        state_abbrev=_str(state.get("STUSAB")),
        state_name=_str(state.get("NAME")),
        place_name=_str(place.get("BASENAME")),
    )


class GeocodingClient:
    def __init__(self, http: SourceHttp) -> None:
        self._http = http

    async def geocode_place(
        self, name: str, *, count: int = 10, country_code: str | None = None
    ) -> list[PlaceResult]:
        """Places matching `name` (GeoNames; prefix matching from 3 characters), worldwide or, with
        `country_code` ("US"), in that country only (Open-Meteo's `countryCode` filter). The caller still
        marks any non-US result ineligible."""
        params = {"name": name, "count": str(count), "language": "en", "format": "json"}
        if country_code:
            params["countryCode"] = country_code  # [M12e] the hub search asks for US places only
        body = await self._http.get_json(OPEN_METEO_GEOCODING_URL, params)
        if body.get("error"):
            raise SourceError(f"Open-Meteo Geocoding error: {body.get('reason')}")
        return parse_places(body)

    async def census_address(self, address: str) -> list[AddressMatch]:
        body = await self._http.get_json(
            CENSUS_ADDRESS_URL,
            {"address": address, "benchmark": CENSUS_BENCHMARK, "format": "json"},
        )
        return parse_address_matches(body)

    async def census_county(self, lat: float, lon: float) -> CountyResult | None:
        body = await self._http.get_json(
            CENSUS_COORDINATES_URL,
            {
                "x": f"{lon:.6f}",
                "y": f"{lat:.6f}",
                "benchmark": CENSUS_BENCHMARK,
                "vintage": CENSUS_VINTAGE,
                "layers": "Counties,States,Incorporated Places,Census Designated Places",
                "format": "json",
            },
        )
        return parse_county(body)
