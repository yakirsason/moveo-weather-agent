"""Hub Registry and hub management (D26): one shared, deterministic backend mechanism, no LLM.

- `HubRegistry`: the in-memory view the agent uses (`list_active` / `get` / `snapshot`). Backed by the
  SQLite `hubs` table and reloaded (one query) after every change, so active hubs reach the agent catalog
  without any agent change, and agent tool calls never touch the database for hub lookups.
- `HubResolver`: candidate search (places, street addresses, coordinates) and validation (country, Census
  county FIPS, region from the official state table, timezone, FEMA record, weather availability).
- `HubService`: create, rename, relocate, archive and restore. Every change is a new revision (restore too,
  D37/D44); archiving keeps the record. Evidence embeds hub snapshots (id, revision, name, coordinates,
  FIPS), so it never changes.

Design: docs/architecture.md §4.3. The LLM never supplies coordinates or FIPS: tools accept hub ids only.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Protocol

import anyio
from pydantic import TypeAdapter

from app import store
from app.config import Settings
from app.contracts import (
    CandidateKind,
    CreateHubRequest,
    Hub,
    HubCandidate,
    HubLocation,
    HubSnapshot,
    HubValidation,
    Region,
    ResolveHubResponse,
    SourceRef,
    UpdateHubRequest,
    ValidationCheck,
    ValidationCheckName,
    ValidationStatus,
    WeatherAvailability,
)
from app.sources.fema import FemaClient
from app.sources.geocoding import (
    CENSUS_SOURCE,
    GEOCODING_SOURCE,
    AddressMatch,
    CountyResult,
    GeocodingClient,
    PlaceResult,
)
from app.sources.http import SourceError
from app.sources.openmeteo import OPENMETEO_ATTRIBUTION, OPENMETEO_DOCS_URL, OpenMeteoClient

HUBS_FILE = Path(__file__).with_name("hubs.json")  # seed for the `hubs` table on first start


class UnknownHubError(KeyError):
    """Raised for a hub id that is not in the registry (or is archived, unless asked for)."""


# =========================================================================== registry (in memory)


class HubRegistry:
    """Hubs held in memory. `replace` swaps the whole set atomically after a stored change."""

    def __init__(self, hubs: Iterable[Hub]) -> None:
        self._hubs: dict[str, Hub] = self._index(hubs)

    @staticmethod
    def _index(hubs: Iterable[Hub]) -> dict[str, Hub]:
        hubs = list(hubs)
        ids = [h.hub_id for h in hubs]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate hub ids in registry")
        return {h.hub_id: h for h in hubs}

    def replace(self, hubs: Iterable[Hub]) -> None:
        self._hubs = self._index(hubs)

    def list_active(self, region: Region | None = None) -> list[Hub]:
        hubs = [h for h in self._hubs.values() if h.status == "active"]
        if region is not None:
            hubs = [h for h in hubs if h.census_region == region]
        return sorted(hubs, key=lambda h: h.hub_id)

    def list_all(self) -> list[Hub]:
        """Active and archived hubs (the Hubs view)."""
        return sorted(self._hubs.values(), key=lambda h: h.hub_id)

    def get(self, hub_id: str, *, include_archived: bool = False) -> Hub:
        hub = self._hubs.get(hub_id)
        if hub is None or (hub.status != "active" and not include_archived):
            raise UnknownHubError(hub_id)
        return hub

    def snapshot(self, hub_id: str) -> HubSnapshot:
        h = self.get(hub_id)
        return HubSnapshot(
            hub_id=h.hub_id,
            revision=h.revision,
            name=h.name,
            lat=h.lat,
            lon=h.lon,
            county_fips=h.county_fips,
            county_name=h.county_name,
            state=h.state,
            census_region=h.census_region,
        )


def load_registry(path: Path = HUBS_FILE) -> HubRegistry:
    """Registry straight from the seed file (tests and seeding; the app uses `HubService.open`)."""
    hubs = TypeAdapter(list[Hub]).validate_python(json.loads(path.read_text(encoding="utf-8")))
    return HubRegistry(hubs)


# =========================================================================== official state table

# US Census Bureau, "Census Regions and Divisions of the United States" (50 states + DC), keyed by the
# 2-digit state FIPS code. Territories (PR, GU, VI, AS, MP) belong to no Census region and are rejected.


@dataclass(frozen=True)
class StateInfo:
    fips: str
    usps: str
    name: str
    region: Region
    division: str


def _states() -> dict[str, StateInfo]:
    table: dict[tuple[Region, str], list[tuple[str, str, str]]] = {
        ("Northeast", "New England"): [
            ("09", "CT", "Connecticut"),
            ("23", "ME", "Maine"),
            ("25", "MA", "Massachusetts"),
            ("33", "NH", "New Hampshire"),
            ("44", "RI", "Rhode Island"),
            ("50", "VT", "Vermont"),
        ],
        ("Northeast", "Middle Atlantic"): [
            ("34", "NJ", "New Jersey"),
            ("36", "NY", "New York"),
            ("42", "PA", "Pennsylvania"),
        ],
        ("Midwest", "East North Central"): [
            ("17", "IL", "Illinois"),
            ("18", "IN", "Indiana"),
            ("26", "MI", "Michigan"),
            ("39", "OH", "Ohio"),
            ("55", "WI", "Wisconsin"),
        ],
        ("Midwest", "West North Central"): [
            ("19", "IA", "Iowa"),
            ("20", "KS", "Kansas"),
            ("27", "MN", "Minnesota"),
            ("29", "MO", "Missouri"),
            ("31", "NE", "Nebraska"),
            ("38", "ND", "North Dakota"),
            ("46", "SD", "South Dakota"),
        ],
        ("South", "South Atlantic"): [
            ("10", "DE", "Delaware"),
            ("11", "DC", "District of Columbia"),
            ("12", "FL", "Florida"),
            ("13", "GA", "Georgia"),
            ("24", "MD", "Maryland"),
            ("37", "NC", "North Carolina"),
            ("45", "SC", "South Carolina"),
            ("51", "VA", "Virginia"),
            ("54", "WV", "West Virginia"),
        ],
        ("South", "East South Central"): [
            ("01", "AL", "Alabama"),
            ("21", "KY", "Kentucky"),
            ("28", "MS", "Mississippi"),
            ("47", "TN", "Tennessee"),
        ],
        ("South", "West South Central"): [
            ("05", "AR", "Arkansas"),
            ("22", "LA", "Louisiana"),
            ("40", "OK", "Oklahoma"),
            ("48", "TX", "Texas"),
        ],
        ("West", "Mountain"): [
            ("04", "AZ", "Arizona"),
            ("08", "CO", "Colorado"),
            ("16", "ID", "Idaho"),
            ("30", "MT", "Montana"),
            ("32", "NV", "Nevada"),
            ("35", "NM", "New Mexico"),
            ("49", "UT", "Utah"),
            ("56", "WY", "Wyoming"),
        ],
        ("West", "Pacific"): [
            ("02", "AK", "Alaska"),
            ("06", "CA", "California"),
            ("15", "HI", "Hawaii"),
            ("41", "OR", "Oregon"),
            ("53", "WA", "Washington"),
        ],
    }
    return {
        fips: StateInfo(fips, usps, name, region, division)
        for (region, division), states in table.items()
        for fips, usps, name in states
    }


STATES: dict[str, StateInfo] = _states()
_USPS_BY_NAME = {s.name.lower(): s.usps for s in STATES.values()}


# =========================================================================== weather availability seam


class WeatherAvailabilityCheck(Protocol):
    """Open-Meteo availability probe for a location in a known timezone (M3's
    `OpenMeteoClient.check_availability`). Raises SourceError on outage or an invalid timezone."""

    async def __call__(self, lat: float, lon: float, timezone: str) -> WeatherAvailability: ...


def availability_probe(client: OpenMeteoClient, settings: Settings) -> WeatherAvailabilityCheck:
    """The production probe: one uncached ERA5 request for a settled 7-day window (M3)."""

    async def probe(lat: float, lon: float, timezone: str) -> WeatherAvailability:
        today = settings.today_override or date.today()
        return await client.check_availability(lat, lon, timezone, today=today)

    return probe


WEATHER_SOURCE = SourceRef(
    name="Open-Meteo Historical Weather API", url=OPENMETEO_DOCS_URL, attribution_text=OPENMETEO_ATTRIBUTION
)
TIMEZONE_PLACE_RADIUS_KM = 75.0  # a GeoNames place this close in the same state supplies the timezone
# [M12] Census names consolidated city-counties by their government ("Nashville-Davidson metropolitan
# government (balance)", "Louisville/Jefferson County metro government (balance)"), which GeoNames does not
# know. These descriptors are removed to find the place GeoNames knows ("Nashville", "Louisville").
_GOVERNMENT_SUFFIX = re.compile(
    r"\s+(?:metropolitan government|metro government|unified government|consolidated government|urban county"
    r"|city and borough|municipality|borough|city|town|village|township|CDP)$",
    re.IGNORECASE,
)


def place_hints(census_place: str) -> list[str]:
    """[M12] Names to look a Census place up by in GeoNames, in order: the name itself; without a trailing
    note such as "(balance)" and a government descriptor ("Nashville-Davidson"); then each part of a
    consolidated name ("Nashville", "Davidson"; "Louisville/Jefferson County" -> "Louisville", "Jefferson").
    The caller still requires a GeoNames place in the same state within TIMEZONE_PLACE_RADIUS_KM."""
    hints = [census_place.strip()]
    base = re.sub(r"\s*\([^)]*\)\s*$", "", census_place).strip()
    previous = None
    while previous != base:
        previous, base = base, _GOVERNMENT_SUFFIX.sub("", base).strip()
    hints.append(base)
    hints.extend(
        re.sub(r"\s+County$", "", part, flags=re.IGNORECASE).strip() for part in re.split(r"[-/]", base)
    )
    return [h for h in dict.fromkeys(hints) if len(h) >= 2]


def _distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


# =========================================================================== resolver

_COORDINATES = re.compile(r"^\s*([+-]?\d{1,2}(?:\.\d+)?)\s*[,;\s]\s*([+-]?\d{1,3}(?:\.\d+)?)\s*$")
_STREET_ADDRESS = re.compile(r"^\s*\d+[A-Za-z]?(?:-\d+)?\s+[A-Za-z0-9]")
_IANA_ZONE = re.compile(r"^[A-Za-z]+(?:/[A-Za-z0-9_+\-]+)+$")


class InvalidQueryError(ValueError):
    """The search text cannot be used (e.g. coordinates out of range)."""


def classify_query(query: str) -> CandidateKind:
    if _COORDINATES.match(query):
        return CandidateKind.COORDINATES
    if _STREET_ADDRESS.match(query):
        return CandidateKind.ADDRESS
    return CandidateKind.PLACE


def parse_coordinates(query: str) -> tuple[float, float]:
    m = _COORDINATES.match(query)
    if not m:
        raise InvalidQueryError("Coordinates must look like 'lat, lon', e.g. '35.1495, -90.0490'.")
    lat, lon = float(m.group(1)), float(m.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise InvalidQueryError("Latitude must be within ±90 and longitude within ±180.")
    return lat, lon


def _place_candidate(p: PlaceResult) -> HubCandidate:
    usps = _USPS_BY_NAME.get((p.admin1 or "").lower()) if p.country_code == "US" else None
    region_label = usps or p.admin1 or p.country_code or ""
    in_us = p.country_code == "US"
    where = ", ".join(x for x in (p.admin1, p.country or p.country_code) if x)
    # [M12] the state is explicit in the label: "Memphis, Tennessee (TN), United States"
    state = f"{p.admin1} ({usps})" if usps else p.admin1
    shown = ", ".join(x for x in (state, p.country or p.country_code) if x)
    return HubCandidate(
        kind=CandidateKind.PLACE,
        label=f"{p.name}, {shown}" if shown else p.name,
        name=f"{p.name}, {region_label}" if region_label else p.name,
        lat=p.lat,
        lon=p.lon,
        country_code=p.country_code,
        admin1=p.admin1,
        admin2=p.admin2,
        timezone=p.timezone,
        population=p.population,
        source=GEOCODING_SOURCE.name,
        source_id=p.geonames_id,
        eligible=in_us or p.country_code is None,
        ineligible_reason=None
        if in_us or p.country_code is None
        else f"Outside the United States ({where}): FEMA NRI covers US counties only.",
    )


def _address_candidate(m: AddressMatch) -> HubCandidate:
    name = f"{m.city.title()}, {m.state}" if m.city and m.state else m.matched_address
    return HubCandidate(
        kind=CandidateKind.ADDRESS,
        label=m.matched_address,
        name=name[:80],
        lat=m.lat,
        lon=m.lon,
        country_code="US",
        admin1=m.state,
        source=CENSUS_SOURCE.name,
    )


def _matches_qualifier(p: PlaceResult, qualifier: str) -> bool:
    """'TN', 'Tennessee', 'Tenn.' (a state-name prefix of 4+ letters), 'US' or 'United States'."""
    q = qualifier.strip().rstrip(".").lower()
    admin1 = (p.admin1 or "").lower()
    usps = _USPS_BY_NAME.get(admin1, "")
    exact = q in {admin1, usps.lower(), (p.country_code or "").lower(), (p.country or "").lower()}
    return exact or (len(q) >= 4 and bool(usps) and admin1.startswith(q))


def _state_suffix(query: str) -> tuple[str, str] | None:
    """[M12] 'Memphis TN' / 'Memphis Tennessee' (no comma) -> ('Memphis', 'TN'): a trailing US state name or
    USPS code after a place name. Used only when the whole text finds nothing, so a place whose name ends in a
    state name ('Fort Washington') is still searched as typed first."""
    words = query.split()
    for n in (2, 1):  # two-word state names first ("New York", "North Carolina")
        if len(words) > n:
            tail = " ".join(words[-n:]).rstrip(".").lower()
            if tail in _USPS_BY_NAME or tail.upper() in _USPS_BY_NAME.values():
                return " ".join(words[:-n]), " ".join(words[-n:])
    return None


# [M12e, D77] US-only place search: ask GeoNames for more places than the UI shows first (6), then rank them.
PLACE_SEARCH_COUNT = 20
NEAR_SPELLING_COUNT = 100  # a short prefix matches many places; GeoNames returns the largest first
NEAR_SPELLING_MIN_CHARS = 4


def normalize_place(text: str) -> str:
    """Comparable form of a place name: no accents, lower case, no '.' or apostrophes, hyphens as spaces,
    'Saint' as 'st' ('St. Louis' == 'saint louis' == 'st louis')."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    folded = re.sub(r"[.'’]", "", folded).replace("-", " ")
    folded = re.sub(r"\bsaint\b", "st", folded)
    return " ".join(folded.split())


def spelling_distance(a: str, b: str) -> int:
    """Optimal string alignment distance: insertions, deletions, substitutions and adjacent swaps."""
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        row = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            row[j] = min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                row[j] = min(row[j], prev2[j - 2] + 1)
        prev2, prev = prev, row
    return prev[-1]


def allowed_distance(query: str) -> int:
    """Spelling mistakes tolerated for a query of this length: 1 up to 5 letters, 2 up to 9, then 3."""
    return 1 if len(query) <= 5 else 2 if len(query) <= 9 else 3


def near_spelling_prefixes(name: str) -> list[str]:
    """[M12e] Shorter prefixes to search when the whole name finds no populated place starting with it.
    GeoNames search matches name prefixes, so a mistake late in the name ('Nashvile') is found through its
    first half ('Nash'), then through its first three letters. A mistake in the first three letters is not
    found."""
    text = name.strip()
    if len(normalize_place(text)) < NEAR_SPELLING_MIN_CHARS:
        return []
    half = max(3, math.ceil(len(text) / 2))
    return list(dict.fromkeys(p.strip() for p in (text[:half], text[:3]) if len(p.strip()) >= 3))


def _populated(feature: str | None) -> bool:
    """GeoNames populated places (PPL*) and admin areas; airports, parks, dams and peaks rank after them."""
    return feature is None or feature.startswith(("PPL", "ADM"))


def _starts_like(p: PlaceResult, typed: str) -> bool:
    """A populated place whose name starts with the typed text: the search found what was typed."""
    return _populated(p.feature_code) and normalize_place(p.name).startswith(normalize_place(typed))


def rank_places(
    candidates: list[tuple[HubCandidate, str | None]], query: str, *, near_spelling: bool = False
) -> list[HubCandidate]:
    """[M12 D73 H1, M12e D77] Order: eligible first; populated places before other features; names that
    start with the typed text before other matches; near spellings by spelling distance; then the largest
    population (unknown last). The source order is kept among equals. Nothing is selected: the user still
    chooses (`selection_required`)."""
    typed = normalize_place(query)

    def key(item: tuple[HubCandidate, str | None]) -> tuple[bool, bool, int, int, int]:
        c, feature = item
        place = normalize_place(c.name.split(",")[0])
        distance = spelling_distance(typed, place) if near_spelling else 0
        tier = 0 if place.startswith(typed) else 1
        return (not c.eligible, not _populated(feature), tier, distance, -(c.population or -1))

    return [c for c, _ in sorted(candidates, key=key)]


class HubResolver:
    """Candidate search and validation. Every outbound call goes through `app.sources`."""

    def __init__(
        self, geocoder: GeocodingClient, fema: FemaClient, weather_availability: WeatherAvailabilityCheck
    ) -> None:
        self._geocoder = geocoder
        self._fema = fema
        self._weather = weather_availability

    async def resolve_candidates(self, query: str) -> ResolveHubResponse:
        """Candidates for a place name ('Memphis', 'Columbus, OH'), a street address or 'lat, lon'.
        Raises InvalidQueryError for unusable input and SourceError when the search service fails."""
        query = query.strip()
        kind = classify_query(query)
        attribution: list[SourceRef] = []
        if kind == CandidateKind.COORDINATES:
            lat, lon = parse_coordinates(query)
            candidates = [
                HubCandidate(
                    kind=kind,
                    label=f"Coordinates {lat:.5f}, {lon:.5f}",
                    name=f"{lat:.4f}, {lon:.4f}",
                    lat=lat,
                    lon=lon,
                    source="Coordinates entered by the user",
                )
            ]
        elif kind == CandidateKind.ADDRESS:
            matches = await self._geocoder.census_address(query)
            candidates = [_address_candidate(m) for m in matches]
            attribution = [CENSUS_SOURCE]
        else:
            name, _, qualifier = query.partition(",")
            name = name.strip()
            places = await self._search_places(name)
            split = None if places or qualifier.strip() else _state_suffix(name)
            if split is not None:  # "Memphis TN": GeoNames has no place by that whole name
                name, qualifier = split
                places = await self._search_places(name)
            near_spelling = False
            if not any(_starts_like(p, name) for p in places):
                # [M12e] "Nashvile" (nothing), "dalas" (only "Dalasuga Island"): search a shorter prefix and
                # keep only near spellings (plus features that start with the text, e.g. an airport); if none
                # is found, the original results stay
                near = await self._near_spellings(name)
                if near:
                    typed = normalize_place(name)
                    kept = [p for p in places if normalize_place(p.name).startswith(typed)]
                    seen = {(p.geonames_id, p.lat, p.lon) for p in kept}
                    places = kept + [p for p in near if (p.geonames_id, p.lat, p.lon) not in seen]
                    near_spelling = True
            if qualifier.strip():
                narrowed = [p for p in places if _matches_qualifier(p, qualifier)]
                places = narrowed or places
            candidates = rank_places(
                [(_place_candidate(p), p.feature_code) for p in places], name, near_spelling=near_spelling
            )
            attribution = [GEOCODING_SOURCE]
        eligible = sum(1 for c in candidates if c.eligible)
        return ResolveHubResponse(
            query=query,
            kind=kind,
            candidates=candidates,
            selection_required=eligible > 1,
            attribution=attribution,
        )

    async def _search_places(self, name: str, count: int = PLACE_SEARCH_COUNT) -> list[PlaceResult]:
        """[M12e] US places only: FEMA NRI covers US counties, so foreign places are never offered."""
        return await self._geocoder.geocode_place(name, count=count, country_code="US")

    async def _near_spellings(self, name: str) -> list[PlaceResult]:
        """[M12e] Places whose name is within `allowed_distance` of the typed name, found through shorter
        prefixes (at most two extra requests, only when the whole name found no populated place starting
        with it)."""
        typed = normalize_place(name)
        for prefix in near_spelling_prefixes(name):
            places = await self._search_places(prefix, NEAR_SPELLING_COUNT)
            near = [
                p
                for p in places
                if spelling_distance(typed, normalize_place(p.name)) <= allowed_distance(typed)
            ]
            if near:
                return near
        return []

    async def validate(
        self,
        candidate: HubCandidate,
        *,
        active_hubs: list[Hub],
        exclude_hub_id: str | None = None,
    ) -> HubValidation:
        """Run every check in order; a failed prerequisite marks the dependent checks as skipped.
        The server derives county, state, region and timezone itself: it never trusts client values."""
        checks: list[ValidationCheck] = []

        def add(name: ValidationCheckName, status: ValidationStatus, detail: str) -> None:
            checks.append(ValidationCheck(check=name, status=status, detail=detail))

        def finish_skipped(reason: str) -> HubValidation:
            done = {c.check for c in checks}
            for name in ValidationCheckName:
                if name not in done:
                    add(name, ValidationStatus.SKIPPED, reason)
            return HubValidation(ok=False, checks=checks, attribution=[CENSUS_SOURCE])

        # 1. country (the source's country code, when it has one; Census confirms below)
        if candidate.country_code and candidate.country_code.upper() != "US":
            add(
                ValidationCheckName.COUNTRY,
                ValidationStatus.FAILED,
                f"Outside the United States ({candidate.label}). FEMA NRI covers US counties only.",
            )
            return finish_skipped("Not checked: the location is outside the United States.")
        add(
            ValidationCheckName.COUNTRY,
            ValidationStatus.PASSED,
            "United States" if candidate.country_code else "Confirmed by the Census county lookup below.",
        )

        # 2. county FIPS (Census Geocoder, coordinates -> county)
        try:
            county = await self._geocoder.census_county(candidate.lat, candidate.lon)
        except SourceError as exc:
            add(
                ValidationCheckName.COUNTY,
                ValidationStatus.FAILED,
                f"Census Geocoder unavailable ({exc}). Try again later.",
            )
            return finish_skipped("Not checked: the county could not be determined.")
        if county is None:
            checks[0] = ValidationCheck(
                check=ValidationCheckName.COUNTRY,
                status=ValidationStatus.FAILED,
                detail="No US county contains this point (outside the United States or offshore).",
            )
            add(ValidationCheckName.COUNTY, ValidationStatus.FAILED, "No US county at this location.")
            return finish_skipped("Not checked: no US county at this location.")
        state = STATES.get(county.state_fips)
        state_label = state.usps if state else (county.state_abbrev or county.state_fips)
        county_detail = f"{county.county_name}, {state_label} (FIPS {county.county_fips})"
        claimed = _USPS_BY_NAME.get((candidate.admin1 or "").lower()) or (
            (candidate.admin1 or "").upper()
            if (candidate.admin1 or "").upper() in _USPS_BY_NAME.values()
            else None
        )
        if claimed and state is not None and claimed != state.usps:
            # [M12] the search result says one state, the point lies in another: say so, never hide it
            add(
                ValidationCheckName.COUNTY,
                ValidationStatus.WARNING,
                f"{county_detail}: the location source places it in {candidate.admin1}, but the point lies "
                f"in {state.name}. Check that this is the location you mean.",
            )
        else:
            add(ValidationCheckName.COUNTY, ValidationStatus.PASSED, county_detail)

        # 3. region from the official state table
        if state is None:
            add(
                ValidationCheckName.REGION,
                ValidationStatus.FAILED,
                f"{county.state_name or county.state_fips} is not in the four US Census regions.",
            )
            return finish_skipped("Not checked: no Census region.")
        add(
            ValidationCheckName.REGION, ValidationStatus.PASSED, f"{state.region} ({state.division} division)"
        )

        # 4-6. timezone, then the weather probe in that timezone; the FEMA record check runs concurrently
        async def timezone_and_weather() -> tuple[str | None, str, tuple[ValidationStatus, str]]:
            tz, tz_detail = await self._timezone(candidate, county, state)
            if tz is None:
                return None, tz_detail, (ValidationStatus.SKIPPED, "Not checked: no timezone.")
            return tz, tz_detail, await self._weather_probe(candidate.lat, candidate.lon, tz)

        fema_result, (timezone, tz_detail, weather_result) = await asyncio.gather(
            self._fema_record(county.county_fips), timezone_and_weather()
        )
        add(
            ValidationCheckName.TIMEZONE,
            ValidationStatus.PASSED if timezone else ValidationStatus.FAILED,
            tz_detail,
        )
        add(ValidationCheckName.FEMA_RECORD, *fema_result)
        add(ValidationCheckName.WEATHER_AVAILABILITY, *weather_result)

        # 7. duplicate county (allowed: the hubs differ in weather, but FEMA values would be identical)
        same_county = [
            h for h in active_hubs if h.county_fips == county.county_fips and h.hub_id != exclude_hub_id
        ]
        if same_county:
            names = ", ".join(f"{h.name} ({h.hub_id})" for h in same_county)
            add(
                ValidationCheckName.DUPLICATE,
                ValidationStatus.WARNING,
                f"Same county as {names}: FEMA values will be identical.",
            )
        else:
            add(ValidationCheckName.DUPLICATE, ValidationStatus.PASSED, "No active hub in this county.")

        ok = all(c.status != ValidationStatus.FAILED for c in checks)
        # [M12] the state in the proposed name is the Census state of the point, never the client's text
        name = f"{candidate.name.split(',')[0].strip() or county.county_name}, {state.usps}"
        if candidate.kind == CandidateKind.COORDINATES:
            name = f"{county.county_name}, {state.usps}"
        proposed = (
            HubLocation(
                name=name,
                lat=candidate.lat,
                lon=candidate.lon,
                county_fips=county.county_fips,
                county_name=county.county_name,
                state=state.usps,
                census_region=state.region,
                census_division=state.division,
                timezone=timezone or "",
            )
            if ok
            else None
        )
        return HubValidation(
            ok=ok, checks=checks, proposed=proposed, attribution=[CENSUS_SOURCE, WEATHER_SOURCE]
        )

    async def revalidate(self, hub: Hub) -> HubValidation:
        """Re-check a stored location before an archived hub is restored (D44): its FEMA record and the
        weather availability in its stored timezone, concurrently. County, region and timezone were derived
        by the server when the location was validated and are not re-resolved."""
        fema_result, weather_result = await asyncio.gather(
            self._fema_record(hub.county_fips), self._weather_probe(hub.lat, hub.lon, hub.timezone)
        )
        checks = [
            ValidationCheck(
                check=ValidationCheckName.FEMA_RECORD, status=fema_result[0], detail=fema_result[1]
            ),
            ValidationCheck(
                check=ValidationCheckName.WEATHER_AVAILABILITY,
                status=weather_result[0],
                detail=weather_result[1],
            ),
        ]
        ok = all(c.status != ValidationStatus.FAILED for c in checks)
        return HubValidation(ok=ok, checks=checks, attribution=[WEATHER_SOURCE])

    async def _timezone(
        self, candidate: HubCandidate, county: CountyResult, state: StateInfo
    ) -> tuple[str | None, str]:
        """The candidate's own timezone (GeoNames, for place search) or, for addresses and coordinates, the
        timezone of the GeoNames place matching the Census place at the point (same state, nearest, within
        TIMEZONE_PLACE_RADIUS_KM). Never guessed from the state: several states span two timezones."""
        if candidate.timezone:
            if _IANA_ZONE.match(candidate.timezone):
                return candidate.timezone, f"{candidate.timezone} (location source)"
            return None, f"The location source returned an invalid timezone {candidate.timezone!r}."
        hints = place_hints(county.place_name) if county.place_name else []
        if candidate.kind == CandidateKind.ADDRESS:
            hints = list(dict.fromkeys([*hints, candidate.name.split(",")[0]]))
        if not hints:
            return None, (
                "The timezone could not be determined: no named place at this point. "
                "Search by place name instead."
            )
        for hint in hints:  # [M12] consolidated city-county names: "Nashville-Davidson ..." -> "Nashville"
            try:
                places = await self._geocoder.geocode_place(hint)
            except SourceError as exc:
                return None, f"Timezone lookup unavailable ({exc}). Try again later."
            nearby = sorted(
                (
                    (_distance_km(candidate.lat, candidate.lon, p.lat, p.lon), p.name, p.timezone)
                    for p in places
                    if p.country_code == "US"
                    and p.admin1 == state.name
                    and p.timezone
                    and _IANA_ZONE.match(p.timezone)
                ),
            )
            if nearby and nearby[0][0] <= TIMEZONE_PLACE_RADIUS_KM:
                km, name, tz = nearby[0]
                return tz, f"{tz} (GeoNames: {name}, {state.usps}, {km:.0f} km away)"
        return None, f"The timezone could not be determined near {hints[0]}, {state.usps}."

    async def _fema_record(self, fips: str) -> tuple[ValidationStatus, str]:
        try:
            records, source = await self._fema.counties([fips])
        except SourceError as exc:
            return ValidationStatus.FAILED, f"FEMA NRI unavailable ({exc}). Try again later."
        if fips not in records:
            return ValidationStatus.FAILED, f"FEMA NRI has no record for county {fips}: no FEMA data."
        record = records[fips]
        return ValidationStatus.PASSED, f"{record.county}, {record.state} (NRI {record.nri_version})"

    async def _weather_probe(self, lat: float, lon: float, timezone: str) -> tuple[ValidationStatus, str]:
        try:
            a = await self._weather(lat, lon, timezone)
        except Exception as exc:  # a probe failure is a failed check, never a crash
            return ValidationStatus.FAILED, f"Open-Meteo availability check failed ({exc})."
        window = f"{a.checked_start.isoformat()} to {a.checked_end.isoformat()}"
        counts = f"{a.valid_days}/{a.expected_days} days, {window}"
        if a.available:
            return ValidationStatus.PASSED, f"ERA5 daily data available ({counts})"
        return ValidationStatus.FAILED, f"ERA5 daily data incomplete ({counts})" + (
            f": {a.reason}" if a.reason else ""
        )


# =========================================================================== service (stored changes)


class HubRejectedError(ValueError):
    def __init__(self, validation: HubValidation) -> None:
        failed = [c.detail for c in validation.checks if c.status == ValidationStatus.FAILED]
        super().__init__("Location rejected: " + " ".join(failed))
        self.validation = validation


class InvalidHubNameError(ValueError):
    """The display name is empty, too long, or not a single line of printable text (422)."""


HUB_NAME_MAX_CHARS = 80


def check_hub_name(name: str) -> str:
    """[M9, D72] The display name of a created or renamed hub, stripped. Names reach the model instructions
    and CSV exports, so they must be one line of printable characters: no line breaks, tabs, control or
    invisible format characters (e.g. bidi overrides)."""
    cleaned = name.strip()
    if not cleaned:
        raise InvalidHubNameError("The hub name is empty.")
    if len(cleaned) > HUB_NAME_MAX_CHARS:
        raise InvalidHubNameError(f"The hub name is longer than {HUB_NAME_MAX_CHARS} characters.")
    if any(unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in ("Zl", "Zp") for ch in cleaned):
        raise InvalidHubNameError(
            "The hub name must be a single line of printable text (no line breaks, tabs or control "
            "characters)."
        )
    return cleaned


class HubStateError(RuntimeError):
    """The change is not allowed in the hub's current state (archived, last active hub, concurrent edit)."""


_SEED_RESOLUTION = json.dumps({"source": "seed", "verified": "Phase 1 (research/data-feasibility)"})


def _hub_from_row(r: store.HubRow) -> Hub:
    return Hub(
        hub_id=r.id,
        name=r.name,
        lat=r.lat,
        lon=r.lon,
        county_fips=r.county_fips,
        county_name=r.county_name,
        state=r.state,
        census_region=r.census_region,  # type: ignore[arg-type]  # validated by the Hub model
        census_division=r.census_division,
        timezone=r.timezone,
        status=r.status,  # type: ignore[arg-type]
        revision=r.revision,
    )


def _row(
    hub_id: str,
    revision: int,
    name: str,
    loc: HubLocation | Hub,
    *,
    status: str,
    resolution_json: str | None,
    created_at: str,
    updated_at: str,
) -> store.HubRow:
    return store.HubRow(
        id=hub_id,
        revision=revision,
        name=name,
        lat=loc.lat,
        lon=loc.lon,
        county_fips=loc.county_fips,
        county_name=loc.county_name,
        state=loc.state,
        census_region=loc.census_region,
        census_division=loc.census_division,
        timezone=loc.timezone,
        status=status,
        resolution_json=resolution_json,
        created_at=created_at,
        updated_at=updated_at,
    )


def slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.split(",")[0].lower()).strip("_")[:30].strip("_")
    return base or "hub"


class HubService:
    def __init__(self, db_path: Path, resolver: HubResolver) -> None:
        self.db_path = db_path
        self.resolver = resolver
        self.registry = HubRegistry([])
        self._meta: dict[str, store.HubRow] = {}
        self._lock = asyncio.Lock()

    @classmethod
    def open(cls, db_path: Path, resolver: HubResolver, seed_path: Path = HUBS_FILE) -> HubService:
        """Seed the `hubs` table on first start (no-op afterwards) and load the registry. Synchronous:
        call it through a worker thread from async code."""
        service = cls(db_path, resolver)
        ts = store.now_iso()
        seed = [
            _row(
                h.hub_id,
                h.revision,
                h.name,
                h,
                status=h.status,
                resolution_json=_SEED_RESOLUTION,
                created_at=ts,
                updated_at=ts,
            )
            for h in load_registry(seed_path).list_all()
        ]
        store.seed_hubs(db_path, seed)
        service._reload()
        return service

    def _reload(self) -> None:
        rows = store.list_hubs(self.db_path)
        self._meta = {r.id: r for r in rows}
        self.registry.replace(_hub_from_row(r) for r in rows)

    async def _write(self, fn: Callable[..., object], *args: Any, **kwargs: Any) -> None:
        await anyio.to_thread.run_sync(lambda: fn(*args, **kwargs))
        await anyio.to_thread.run_sync(self._reload)

    def _new_id(self, name: str) -> str:
        base = slugify(name)
        taken = set(self._meta)
        if base not in taken:
            return base
        n = 2
        while f"{base}_{n}" in taken:
            n += 1
        return f"{base}_{n}"

    def _existing(self, hub_id: str) -> Hub:
        return self.registry.get(hub_id, include_archived=True)  # UnknownHubError -> 404

    async def validate(self, candidate: HubCandidate, hub_id: str | None = None) -> HubValidation:
        if hub_id is not None:
            self._existing(hub_id)
        return await self.resolver.validate(
            candidate, active_hubs=self.registry.list_active(), exclude_hub_id=hub_id
        )

    @staticmethod
    def _resolution(candidate: HubCandidate, validation: HubValidation) -> str:
        return json.dumps(
            {
                "candidate": candidate.model_dump(mode="json"),
                "checks": [c.model_dump(mode="json") for c in validation.checks],
                "validated_at": store.now_iso(),
            }
        )

    async def create(self, request: CreateHubRequest) -> Hub:
        if request.name is not None:
            check_hub_name(request.name)  # before any source call
        async with self._lock:
            validation = await self.validate(request.candidate)
            if not validation.ok or validation.proposed is None:
                raise HubRejectedError(validation)
            loc = validation.proposed
            name = check_hub_name(request.name or loc.name)
            hub_id = self._new_id(name)
            ts = store.now_iso()
            row = _row(
                hub_id,
                1,
                name,
                loc,
                status="active",
                resolution_json=self._resolution(request.candidate, validation),
                created_at=ts,
                updated_at=ts,
            )
            _hub_from_row(row)  # validates every field against the Hub contract before writing
            await self._write(store.insert_hub, self.db_path, row)
            return self.registry.get(hub_id)

    async def update(self, hub_id: str, request: UpdateHubRequest) -> Hub:
        """Rename and/or relocate. Each effective change stores revision n+1 (evidence keeps revision n)."""
        new_name = check_hub_name(request.name) if request.name is not None else None
        async with self._lock:
            current = self._existing(hub_id)
            if current.status != "active":
                raise HubStateError(f"Hub {hub_id!r} is archived and cannot be edited.")
            meta = self._meta[hub_id]
            loc: HubLocation | Hub = current
            resolution = meta.resolution_json
            if request.candidate is not None:
                validation = await self.validate(request.candidate, hub_id)
                if not validation.ok or validation.proposed is None:
                    raise HubRejectedError(validation)
                loc = validation.proposed
                resolution = self._resolution(request.candidate, validation)
            name = new_name or current.name
            moved = request.candidate is not None and (
                (loc.lat, loc.lon, loc.county_fips, loc.timezone)
                != (current.lat, current.lon, current.county_fips, current.timezone)
            )
            if name == current.name and not moved:
                return current  # nothing changed: no new revision
            row = _row(
                hub_id,
                current.revision + 1,
                name,
                loc,
                status="active",
                resolution_json=resolution,
                created_at=meta.created_at,
                updated_at=store.now_iso(),
            )
            _hub_from_row(row)
            try:
                await self._write(store.update_hub, self.db_path, row, expected_revision=current.revision)
            except store.HubConflictError as exc:
                await anyio.to_thread.run_sync(self._reload)
                raise HubStateError(str(exc)) from None
            return self.registry.get(hub_id)

    async def archive(self, hub_id: str) -> Hub:
        """Archive (never delete): history, revisions and evidence stay intact. Idempotent."""
        async with self._lock:
            current = self._existing(hub_id)
            if current.status == "archived":
                return current
            if len(self.registry.list_active()) <= 1:
                raise HubStateError("The last active hub cannot be archived.")
            await self._write(store.archive_hub, self.db_path, hub_id)
            return self.registry.get(hub_id, include_archived=True)

    async def restore(self, hub_id: str) -> Hub:
        """Reactivate an archived hub under the same id as revision n+1 (D44, D37 rules), so evidence reuse
        never mixes the archived and restored states. Idempotent for an active hub. Refused (HubStateError,
        409) while another active hub occupies the same county, and (HubRejectedError, 422) when the stored
        location no longer passes the FEMA record or weather availability check. Earlier evidence and
        revisions are unchanged."""
        async with self._lock:
            current = self._existing(hub_id)
            if current.status == "active":
                return current
            same_county = [h for h in self.registry.list_active() if h.county_fips == current.county_fips]
            if same_county:
                names = ", ".join(f"{h.name} ({h.hub_id})" for h in same_county)
                raise HubStateError(
                    f"{names} is active in the same county ({current.county_name}, {current.state}, "
                    f"FIPS {current.county_fips}). Archive or relocate that hub first."
                )
            validation = await self.resolver.revalidate(current)
            if not validation.ok:
                raise HubRejectedError(validation)
            meta = self._meta[hub_id]
            resolution = json.dumps(
                {
                    "restored_from_revision": current.revision,
                    "checks": [c.model_dump(mode="json") for c in validation.checks],
                    "validated_at": store.now_iso(),
                }
            )
            row = _row(
                hub_id,
                current.revision + 1,
                current.name,
                current,
                status="active",
                resolution_json=resolution,
                created_at=meta.created_at,
                updated_at=store.now_iso(),
            )
            try:
                await self._write(store.restore_hub, self.db_path, row, expected_revision=current.revision)
            except store.HubConflictError as exc:
                await anyio.to_thread.run_sync(self._reload)
                raise HubStateError(str(exc)) from None
            return self.registry.get(hub_id)
