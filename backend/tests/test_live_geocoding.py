"""Live hub-onboarding check (real Open-Meteo Geocoding, Census Geocoder and FEMA NRI). Run explicitly:
`pytest -m live tests/test_live_geocoding.py` (about 5 requests, no API key, no cost)."""

from __future__ import annotations

import pytest

from app import store
from app.config import Settings
from app.hubs import HubResolver, availability_probe, load_registry
from app.sources import SourceHttp
from app.sources.fema import FemaClient
from app.sources.geocoding import GeocodingClient
from app.sources.openmeteo import OpenMeteoClient

pytestmark = [pytest.mark.live, pytest.mark.anyio]


async def test_live_memphis_resolves_to_shelby_county(tmp_path):
    db = tmp_path / "app.db"
    store.init_db(db)
    http = SourceHttp(db)
    probe = availability_probe(OpenMeteoClient(http), Settings())
    resolver = HubResolver(GeocodingClient(http), FemaClient(http), probe)
    response = await resolver.resolve_candidates("Memphis")
    assert response.selection_required
    memphis = next(c for c in response.candidates if c.admin1 == "Tennessee")
    validation = await resolver.validate(memphis, active_hubs=load_registry().list_active())
    assert validation.ok and validation.proposed is not None
    assert validation.proposed.county_fips == "47157"
