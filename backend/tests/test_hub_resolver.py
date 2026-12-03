"""Hub resolver (M7, D26) on recorded responses: candidate search, explicit selection and every validation
check. Acceptance: ambiguous Columbus; Memphis -> 47157; Toronto rejected; missing FEMA record rejected."""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from app import store
from app.config import Settings
from app.contracts import CandidateKind, HubCandidate, ValidationCheckName, ValidationStatus
from app.hubs import (
    HubResolver,
    InvalidQueryError,
    allowed_distance,
    availability_probe,
    classify_query,
    load_registry,
    near_spelling_prefixes,
    normalize_place,
    place_hints,
    spelling_distance,
)
from app.sources import SourceHttp
from app.sources.fema import FemaClient
from app.sources.geocoding import CountyResult, GeocodingClient, parse_county
from app.sources.openmeteo import OpenMeteoClient
from tests import geocoding_fixture as fx

pytestmark = pytest.mark.anyio
SEED = load_registry().list_active()


TODAY = date(2026, 12, 2)


def make_resolver(tmp_path, log=None, *, weather=None, **kw) -> HubResolver:
    """The real M3 availability probe over the mock transport, unless a `weather` double is given."""
    db = tmp_path / "app.db"
    store.init_db(db)

    async def no_sleep(_: float) -> None:
        return None

    http = SourceHttp(db, max_retries=1, transport=fx.transport(log, **kw), sleep=no_sleep)
    probe = weather or availability_probe(OpenMeteoClient(http), Settings(today_override=TODAY))
    return HubResolver(GeocodingClient(http), FemaClient(http), probe)


def status(validation, check: ValidationCheckName) -> ValidationStatus:
    return next(c.status for c in validation.checks if c.check == check)


async def first_us(resolver: HubResolver, query: str) -> HubCandidate:
    response = await resolver.resolve_candidates(query)
    return next(c for c in response.candidates if c.eligible)


# --------------------------------------------------------------------------- candidate search


@pytest.mark.parametrize(
    ("query", "kind"),
    [
        ("Memphis", CandidateKind.PLACE),
        ("Columbus, OH", CandidateKind.PLACE),
        ("125 N Main St, Memphis, TN 38103", CandidateKind.ADDRESS),
        ("35.1495, -90.0490", CandidateKind.COORDINATES),
        ("35.1495 -90.0490", CandidateKind.COORDINATES),
    ],
)
def test_query_classification(query, kind):
    assert classify_query(query) == kind


async def test_ambiguous_columbus_requires_explicit_selection(tmp_path):
    response = await make_resolver(tmp_path).resolve_candidates("Columbus")
    assert response.kind == CandidateKind.PLACE
    assert response.selection_required is True
    states = [c.admin1 for c in response.candidates]
    assert {"Ohio", "Georgia", "Indiana"} <= set(states)
    ohio = response.candidates[0]
    assert (ohio.name, ohio.timezone, ohio.population) == ("Columbus, OH", "America/New_York", 913175)
    assert response.attribution[0].name == "Open-Meteo Geocoding API"
    assert "GeoNames" in response.attribution[0].attribution_text


async def test_state_qualifier_narrows_the_candidates(tmp_path):
    response = await make_resolver(tmp_path).resolve_candidates("Columbus, GA")
    assert [c.name for c in response.candidates] == ["Columbus, GA"]
    assert response.selection_required is False  # one candidate; the user still confirms it


async def test_m12e_the_search_asks_for_us_places_only(tmp_path):
    """Live QA: "AS" listed Malaysia, Czechia, Norway... each marked ineligible. The search now asks GeoNames
    for US places only (`countryCode=US`), so "Toronto" offers the US Torontos and never Ontario."""
    log: list[httpx.Request] = []
    response = await make_resolver(tmp_path, log).resolve_candidates("Toronto")
    assert [r.url.params["countryCode"] for r in log] == ["US"]
    assert response.candidates and all(c.country_code == "US" and c.eligible for c in response.candidates)
    assert response.candidates[0].name == "Toronto, OH"  # the largest US Toronto
    assert response.selection_required  # Toronto OH, KS, SD, IA


async def test_m12e_two_letters_with_no_us_place_is_an_empty_list(tmp_path):
    response = await make_resolver(tmp_path).resolve_candidates("AS")
    assert response.candidates == [] and response.selection_required is False


async def test_address_search_uses_the_census_geocoder(tmp_path):
    response = await make_resolver(tmp_path).resolve_candidates("125 N Main St, Memphis, TN 38103")
    (c,) = response.candidates
    assert c.kind == CandidateKind.ADDRESS and c.name == "Memphis, TN"
    assert (c.lat, c.lon) == fx.MEMPHIS_CITY_HALL
    assert c.timezone is None  # comes from the Open-Meteo probe during validation
    assert response.attribution[0].name == "US Census Bureau Geocoder"


async def test_coordinates_make_one_candidate_without_any_request(tmp_path):
    log: list[httpx.Request] = []
    response = await make_resolver(tmp_path, log).resolve_candidates("35.14953, -90.04898")
    assert [(c.lat, c.lon) for c in response.candidates] == [fx.MEMPHIS]
    assert log == []


async def test_out_of_range_coordinates_are_invalid(tmp_path):
    with pytest.raises(InvalidQueryError):
        await make_resolver(tmp_path).resolve_candidates("95.0, 10.0")


async def test_no_matches_gives_an_empty_list(tmp_path):
    response = await make_resolver(tmp_path).resolve_candidates("Nowhereville")
    assert response.candidates == [] and response.selection_required is False


# --------------------------------------------------------------------------- validation


async def test_memphis_validates_to_shelby_county_47157(tmp_path):
    resolver = make_resolver(tmp_path)
    memphis = await first_us(resolver, "Memphis")
    validation = await resolver.validate(memphis, active_hubs=SEED)
    assert validation.ok, validation.checks
    assert all(c.status == ValidationStatus.PASSED for c in validation.checks)
    loc = validation.proposed
    assert loc is not None
    assert (loc.county_fips, loc.county_name, loc.state) == ("47157", "Shelby County", "TN")
    assert (loc.census_region, loc.census_division) == ("South", "East South Central")
    assert loc.timezone == "America/Chicago" and loc.name == "Memphis, TN"
    assert "NRI December 2025" in next(c.detail for c in validation.checks if c.check == "fema_record")


async def test_toronto_is_rejected_as_non_us_without_any_request(tmp_path):
    log: list[httpx.Request] = []
    resolver = make_resolver(tmp_path, log)
    toronto = HubCandidate.model_validate(fx.toronto_canada())  # posted by a client: not offered by search
    validation = await resolver.validate(toronto, active_hubs=SEED)
    assert not validation.ok and validation.proposed is None
    assert status(validation, ValidationCheckName.COUNTRY) == ValidationStatus.FAILED
    assert status(validation, ValidationCheckName.FEMA_RECORD) == ValidationStatus.SKIPPED
    assert log == []


async def test_toronto_coordinates_are_rejected_by_the_census_county_lookup(tmp_path):
    resolver = make_resolver(tmp_path)
    (candidate,) = (await resolver.resolve_candidates("43.70011, -79.4163")).candidates
    validation = await resolver.validate(candidate, active_hubs=SEED)
    assert not validation.ok
    assert status(validation, ValidationCheckName.COUNTRY) == ValidationStatus.FAILED
    assert status(validation, ValidationCheckName.COUNTY) == ValidationStatus.FAILED


async def test_missing_fema_record_is_rejected(tmp_path):
    resolver = make_resolver(tmp_path, fema_drop={"47157"})
    validation = await resolver.validate(await first_us(resolver, "Memphis"), active_hubs=SEED)
    assert not validation.ok
    detail = next(c.detail for c in validation.checks if c.check == ValidationCheckName.FEMA_RECORD)
    assert "no record for county 47157" in detail


async def test_fema_outage_fails_the_check(tmp_path):
    resolver = make_resolver(tmp_path, fail_hosts={"services.arcgis.com"})
    validation = await resolver.validate(await first_us(resolver, "Memphis"), active_hubs=SEED)
    assert not validation.ok
    assert status(validation, ValidationCheckName.FEMA_RECORD) == ValidationStatus.FAILED


async def test_census_outage_fails_the_county_check(tmp_path):
    resolver = make_resolver(tmp_path, fail_hosts={"geocoding.geo.census.gov"})
    validation = await resolver.validate(await first_us(resolver, "Memphis"), active_hubs=SEED)
    assert status(validation, ValidationCheckName.COUNTY) == ValidationStatus.FAILED
    assert status(validation, ValidationCheckName.FEMA_RECORD) == ValidationStatus.SKIPPED


async def test_weather_probe_uses_the_hub_timezone_and_a_settled_window(tmp_path):
    log: list[httpx.Request] = []
    resolver = make_resolver(tmp_path, log)
    validation = await resolver.validate(await first_us(resolver, "Memphis"), active_hubs=SEED)
    (probe,) = [r for r in log if r.url.host == "archive-api.open-meteo.com"]
    params = probe.url.params
    assert (params["timezone"], params["models"]) == ("America/Chicago", "era5")
    assert (params["start_date"], params["end_date"]) == ("2026-11-18", "2026-11-24")
    detail = next(c.detail for c in validation.checks if c.check == "weather_availability")
    assert detail == "ERA5 daily data available (7/7 days, 2026-11-18 to 2026-11-24)"
    assert {s.name for s in validation.attribution} >= {"Open-Meteo Historical Weather API"}


async def test_weather_unavailable_or_failing_rejects(tmp_path):
    async def broken(lat, lon, timezone):
        raise RuntimeError("boom")

    for resolver in (
        make_resolver(tmp_path, weather_nulls=True),
        make_resolver(tmp_path, fail_hosts={"archive-api.open-meteo.com"}),
        make_resolver(tmp_path, weather=broken),
    ):
        validation = await resolver.validate(await first_us(resolver, "Memphis"), active_hubs=SEED)
        assert not validation.ok
        assert status(validation, ValidationCheckName.WEATHER_AVAILABILITY) == ValidationStatus.FAILED


async def test_address_timezone_comes_from_the_census_place_in_geonames(tmp_path):
    resolver = make_resolver(tmp_path)
    (candidate,) = (await resolver.resolve_candidates("125 N Main St, Memphis, TN 38103")).candidates
    validation = await resolver.validate(candidate, active_hubs=SEED)
    assert validation.ok and validation.proposed is not None
    assert validation.proposed.timezone == "America/Chicago"
    assert validation.proposed.county_fips == "47157"
    detail = next(c.detail for c in validation.checks if c.check == "timezone")
    assert detail == "America/Chicago (GeoNames: Memphis, TN, 0 km away)"


async def test_no_named_place_means_no_timezone_and_no_probe(tmp_path):
    class Rural(GeocodingClient):
        async def census_county(self, lat, lon):
            return CountyResult("47157", "Shelby County", "47", "TN", "Tennessee", place_name=None)

    log: list[httpx.Request] = []
    resolver = make_resolver(tmp_path, log)
    resolver._geocoder = Rural(None)  # type: ignore[arg-type]
    (candidate,) = (await resolver.resolve_candidates("35.3, -89.9")).candidates
    validation = await resolver.validate(candidate, active_hubs=SEED)
    assert status(validation, ValidationCheckName.TIMEZONE) == ValidationStatus.FAILED
    assert status(validation, ValidationCheckName.WEATHER_AVAILABILITY) == ValidationStatus.SKIPPED
    assert not any(r.url.host == "archive-api.open-meteo.com" for r in log)


async def test_timezone_place_must_be_in_the_same_state_and_nearby(tmp_path):
    class InTexasNoMatch(GeocodingClient):
        async def census_county(self, lat, lon):  # "Memphis" places exist, but none in Texas near here
            return CountyResult("48113", "Dallas County", "48", "TX", "Texas", place_name="Memphis")

    resolver = make_resolver(tmp_path)
    resolver._geocoder = InTexasNoMatch(resolver._geocoder._http)  # type: ignore[attr-defined]
    (candidate,) = (await resolver.resolve_candidates("32.7767, -96.797")).candidates
    validation = await resolver.validate(candidate, active_hubs=SEED)
    # Memphis, TX (Hall County) is ~ 400 km away: too far to supply the timezone
    assert status(validation, ValidationCheckName.TIMEZONE) == ValidationStatus.FAILED


async def test_coordinates_candidate_is_named_after_its_county(tmp_path):
    resolver = make_resolver(tmp_path)
    (candidate,) = (await resolver.resolve_candidates("35.14953, -90.04898")).candidates
    validation = await resolver.validate(candidate, active_hubs=SEED)
    assert validation.ok
    assert validation.proposed is not None and validation.proposed.name == "Shelby County, TN"


async def test_same_county_as_an_active_hub_is_a_warning(tmp_path):
    resolver = make_resolver(tmp_path)
    memphis = await first_us(resolver, "Memphis")
    first = (await resolver.validate(memphis, active_hubs=SEED)).proposed
    existing = SEED[0].model_copy(update={"hub_id": "memphis", "county_fips": first.county_fips})
    validation = await resolver.validate(memphis, active_hubs=[*SEED, existing])
    assert validation.ok
    assert status(validation, ValidationCheckName.DUPLICATE) == ValidationStatus.WARNING
    relocating = await resolver.validate(memphis, active_hubs=[*SEED, existing], exclude_hub_id="memphis")
    assert status(relocating, ValidationCheckName.DUPLICATE) == ValidationStatus.PASSED


async def test_territory_outside_census_regions_is_rejected(tmp_path):
    class PuertoRico(GeocodingClient):
        async def census_county(self, lat, lon):
            return CountyResult("72127", "San Juan Municipio", "72", "PR", "Puerto Rico")

    resolver = make_resolver(tmp_path)
    resolver._geocoder = PuertoRico(None)  # type: ignore[arg-type]
    candidate = HubCandidate(
        kind="coordinates", label="San Juan", name="San Juan", lat=18.4, lon=-66.1, source="t"
    )
    validation = await resolver.validate(candidate, active_hubs=SEED)
    assert status(validation, ValidationCheckName.REGION) == ValidationStatus.FAILED


def test_census_county_parsing_keeps_fips_as_strings():
    county = parse_county(fx.load("census_coordinates_memphis"))
    assert county == CountyResult("47157", "Shelby County", "47", "TN", "Tennessee", place_name="Memphis")
    assert parse_county(fx.load("census_coordinates_toronto")) is None


# --------------------------------------------------------------------------- M12 (D73): Memphis, Nashville


async def test_m12_memphis_candidates_name_the_state_and_are_ordered_by_population(tmp_path):
    """Recorded "Memphis" search (10 US places): Memphis, Tennessee (633,104) comes first, the others follow
    by population (unknown last), every label names its state, and nothing is selected automatically."""
    response = await make_resolver(tmp_path).resolve_candidates("Memphis")
    labels = [c.label for c in response.candidates]
    assert labels[0] == "Memphis, Tennessee (TN), United States"
    assert response.candidates[0].population == 633104 and response.candidates[0].name == "Memphis, TN"
    known = [c.population for c in response.candidates if c.population is not None]
    assert known == sorted(known, reverse=True)
    assert response.candidates[-1].population is None  # Memphis, New York: no population in GeoNames
    assert all(f"({c.name.split(', ')[1]})" in c.label for c in response.candidates)  # "(TX)", "(MO)", ...
    assert response.selection_required is True  # ten matches: the user must choose


@pytest.mark.parametrize("query", ["Memphis TN", "Memphis Tennessee", "Memphis, Tenn.", "Memphis, TN"])
async def test_m12_a_state_after_the_place_narrows_to_memphis_tennessee(tmp_path, query):
    response = await make_resolver(tmp_path).resolve_candidates(query)
    assert [c.label for c in response.candidates] == ["Memphis, Tennessee (TN), United States"]
    assert response.selection_required is False  # one candidate; the user still confirms it


async def test_m12_the_place_text_is_searched_as_typed_first(tmp_path):
    log: list[httpx.Request] = []
    resolver = make_resolver(tmp_path, log)
    await resolver.resolve_candidates("Memphis")
    await resolver.resolve_candidates("Memphis TN")  # nothing by the whole text: retried as Memphis + TN
    assert [r.url.params["name"] for r in log] == ["Memphis", "Memphis TN", "Memphis"]


async def test_m12_the_proposed_name_carries_the_census_state_of_the_point(tmp_path):
    """A candidate whose text names another state than the point (a mislabelled or edited candidate) is named
    for the Census state and flagged, never silently stored as 'Memphis, TX' in Shelby County, TN."""
    resolver = make_resolver(tmp_path)
    memphis = await first_us(resolver, "Memphis")
    mislabelled = memphis.model_copy(update={"name": "Memphis, TX", "admin1": "Texas"})
    validation = await resolver.validate(mislabelled, active_hubs=SEED)
    assert validation.ok and validation.proposed is not None
    assert (validation.proposed.name, validation.proposed.county_fips) == ("Memphis, TN", "47157")
    county = next(c for c in validation.checks if c.check == ValidationCheckName.COUNTY)
    assert county.status == ValidationStatus.WARNING
    assert "Texas" in county.detail and "Tennessee" in county.detail and "47157" in county.detail
    # the real candidate passes every check
    assert all(
        c.status == ValidationStatus.PASSED
        for c in (await resolver.validate(memphis, active_hubs=SEED)).checks
    )


def test_m12_census_place_hints_for_consolidated_city_counties():
    assert place_hints("Nashville-Davidson metropolitan government (balance)") == [
        "Nashville-Davidson metropolitan government (balance)",
        "Nashville-Davidson",
        "Nashville",
        "Davidson",
    ]
    assert place_hints("Louisville/Jefferson County metro government (balance)")[2] == "Louisville"
    assert place_hints("Indianapolis city (balance)") == ["Indianapolis city (balance)", "Indianapolis"]
    assert place_hints("Memphis") == ["Memphis"]  # an ordinary place: one lookup, as before


async def test_m12_nashville_by_coordinates_validates_to_davidson_county(tmp_path):
    """Live QA: relocating (or adding) a hub at "36.1627, -86.7816" failed the timezone check. The Census
    place at the point is "Nashville-Davidson metropolitan government (balance)" (recorded), which GeoNames
    does not know; the resolver now also looks up "Nashville-Davidson" and "Nashville" (same state, within
    75 km)."""
    log: list[httpx.Request] = []
    resolver = make_resolver(tmp_path, log)
    (candidate,) = (await resolver.resolve_candidates("36.1627, -86.7816")).candidates
    validation = await resolver.validate(candidate, active_hubs=SEED)
    assert validation.ok, validation.checks
    assert all(c.status == ValidationStatus.PASSED for c in validation.checks)
    loc = validation.proposed
    assert loc is not None
    assert (loc.county_fips, loc.state, loc.timezone, loc.name) == (
        "47037",
        "TN",
        "America/Chicago",
        "Davidson County, TN",
    )
    detail = next(c.detail for c in validation.checks if c.check == ValidationCheckName.TIMEZONE)
    assert detail == "America/Chicago (GeoNames: Nashville, TN, 0 km away)"
    searched = [r.url.params["name"] for r in log if r.url.host == "geocoding-api.open-meteo.com"]
    assert searched == [
        "Nashville-Davidson metropolitan government (balance)",
        "Nashville-Davidson",
        "Nashville",
    ]


# --------------------------------------------------------------------------- M12e (D77): US-only autocomplete


def searched(log: list[httpx.Request]) -> list[tuple[str, str, str | None]]:
    return [
        (r.url.params["name"], r.url.params["count"], r.url.params.get("countryCode"))
        for r in log
        if r.url.host == "geocoding-api.open-meteo.com"
    ]


async def test_m12e_a_partial_name_lists_us_places_eligible_populated_and_largest_first(tmp_path):
    """Recorded US-only "mem" (20 results, among them an airport, a dam, a park and alternate-name matches
    such as "Garland, KS"): every place whose name starts with the text comes first, largest first; other
    features and other names follow."""
    log: list[httpx.Request] = []
    response = await make_resolver(tmp_path, log).resolve_candidates("mem")
    assert searched(log) == [("mem", "20", "US")]
    names = [c.name for c in response.candidates]
    assert names[:4] == ["Memphis, TN", "Memphis, FL", "Memphis, TX", "Memphis, MO"]
    assert names.index("Memphis International Airport, TN") > names.index("Memphis, NY")
    assert all(c.eligible for c in response.candidates) and response.selection_required
    assert all(normalize_place(c.name).startswith("memphis") for c in response.candidates[:10])
    assert "Garland, KS" in names[10:]  # GeoNames matched an alternate name: after the Memphis places


async def test_m12e_memphis_and_nashville_stay_first_with_the_us_only_search(tmp_path):
    resolver = make_resolver(tmp_path)
    for query, first in [
        ("Memphis", "Memphis, TN"),
        ("Nashville", "Nashville, TN"),
        ("Columbus", "Columbus, OH"),
    ]:
        assert (await resolver.resolve_candidates(query)).candidates[0].name == first


@pytest.mark.parametrize(
    ("query", "prefixes", "first"),
    [
        ("nashvile", ["nash"], "Nashville, TN"),
        ("chicgo", ["chi"], "Chicago, IL"),
        ("cincinatti", ["cinci"], "Cincinnati, OH"),
        ("dalas", ["dal"], "Dallas, TX"),  # the whole text found only "Dalasuga Island" (not a town)
    ],
)
async def test_m12e_common_misspellings_find_the_city_through_a_shorter_prefix(
    tmp_path, query, prefixes, first
):
    """Open-Meteo matches name prefixes only, so "nashvile" finds nothing and "dalas" finds only an island
    (recorded). One retry with the first half of the text (or the first three letters) keeps the places within
    the allowed spelling distance."""
    log: list[httpx.Request] = []
    response = await make_resolver(tmp_path, log).resolve_candidates(query)
    assert searched(log) == [(query, "20", "US")] + [(p, "100", "US") for p in prefixes]
    assert response.candidates[0].name == first
    typed = normalize_place(query)
    for c in response.candidates:  # a near spelling, or a feature that starts with the text (the island)
        place = normalize_place(c.name.split(",")[0])
        assert spelling_distance(typed, place) <= allowed_distance(typed) or place.startswith(typed)


async def test_m12e_a_misspelling_and_a_state_combine(tmp_path):
    log: list[httpx.Request] = []
    response = await make_resolver(tmp_path, log).resolve_candidates("nashvile tn")
    assert [n for n, _, _ in searched(log)] == ["nashvile tn", "nashvile", "nash"]
    assert [c.label for c in response.candidates] == ["Nashville, Tennessee (TN), United States"]


async def test_m12e_a_mistake_in_the_first_letters_is_not_corrected(tmp_path):
    """Honest limit: "pheonix" shares only "ph" with Phoenix, so the prefix retries never reach it; the near
    spellings found are the real places named Phenix (one letter away)."""
    log: list[httpx.Request] = []
    response = await make_resolver(tmp_path, log).resolve_candidates("pheonix")
    assert [n for n, _, _ in searched(log)] == ["pheonix", "pheo", "phe"]
    names = {c.name.split(",")[0] for c in response.candidates}
    assert names == {"Phenix"}


async def test_m12e_no_near_spelling_gives_an_empty_list_after_two_retries_at_most(tmp_path):
    log: list[httpx.Request] = []
    response = await make_resolver(tmp_path, log).resolve_candidates("Nowhereville")
    assert response.candidates == []
    assert [n for n, _, _ in searched(log)] == ["Nowhereville", "Nowher", "Now"]


def test_m12e_spelling_helpers():
    assert normalize_place("St. Louis") == normalize_place("saint louis") == "st louis"
    assert normalize_place("Coeur d'Alêne") == "coeur dalene"
    assert spelling_distance("new yrok", "new york") == 1  # adjacent swap
    assert spelling_distance("cincinatti", "cincinnati") == 2
    assert spelling_distance("memphis", "memphis") == 0
    assert near_spelling_prefixes("nashvile") == ["nash", "nas"]  # the second only when the first finds none
    assert near_spelling_prefixes("Albuquerqe") == ["Albuq", "Alb"]
    assert near_spelling_prefixes("mem") == []  # too short to guess a spelling
    assert [allowed_distance(q) for q in ("dalas", "nashvile", "cincinatti")] == [1, 2, 3]
