"""Restore an archived hub (M7b, D44), offline: recorded geocoding/Census/FEMA responses, a scripted
FunctionModel and a temporary database.

Rules: restore reactivates the same id as revision n+1 (D37 rules) so evidence reuse never mixes the
archived and restored states; the stored location is re-validated first (FEMA record + weather
availability; 422 when it fails); another active hub in the same county refuses it (409); earlier
evidence and snapshots are unchanged."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.models.function import FunctionModel

from app import presentation, store
from app.config import Settings
from app.contracts import Matrix, ValidationCheckName, ValidationStatus, WeatherAvailability
from app.hubs import load_registry
from app.main import create_app
from tests import geocoding_fixture as fx
from tests.test_hub_api import add_memphis, analyst, ask, seen_instructions
from tests.test_hub_resolver import make_resolver

TODAY = date(2026, 12, 2)


class SwitchableProbe:
    """Weather availability double: available until `fail` is set (the archive no longer serves the point)."""

    def __init__(self) -> None:
        self.fail = False
        self.calls: list[tuple[float, float, str]] = []

    async def __call__(self, lat: float, lon: float, timezone: str) -> WeatherAvailability:
        self.calls.append((lat, lon, timezone))
        start, end = TODAY - timedelta(days=14), TODAY - timedelta(days=8)
        if self.fail:
            return WeatherAvailability(
                available=False,
                checked_start=start,
                checked_end=end,
                valid_days=0,
                expected_days=7,
                reason="no ERA5 values for this grid cell",
            )
        return WeatherAvailability(
            available=True, checked_start=start, checked_end=end, valid_days=7, expected_days=7
        )


@pytest.fixture
def env(tmp_path):
    """The real wiring: M3's Open-Meteo availability probe over the mock transport."""
    settings = Settings(db_path=tmp_path / "app.db", today_override=TODAY)
    app = create_app(settings, model=FunctionModel(analyst), transport=fx.transport())
    seen_instructions.clear()
    with TestClient(app) as client:
        yield client, settings


@pytest.fixture
def probe_env(tmp_path):
    probe = SwitchableProbe()
    settings = Settings(db_path=tmp_path / "app.db", today_override=TODAY)
    app = create_app(
        settings, model=FunctionModel(analyst), transport=fx.transport(), weather_availability=probe
    )
    with TestClient(app) as client:
        yield client, settings, probe


def restore(client: TestClient, hub_id: str):
    return client.post(f"/api/hubs/{hub_id}/restore")


# --------------------------------------------------------------------------- API


def test_restore_reactivates_the_same_id_as_a_new_revision(env):
    client, settings = env
    assert client.delete("/api/hubs/minneapolis").json()["status"] == "archived"
    r = restore(client, "minneapolis")
    assert r.status_code == 200, r.text
    hub = r.json()
    assert (hub["hub_id"], hub["status"], hub["revision"]) == ("minneapolis", "active", 2)
    assert "minneapolis" in {h["hub_id"] for h in client.get("/api/hubs").json()}
    revisions = store.list_hub_revisions(settings.db_path, "minneapolis")
    assert [r.revision for r in revisions] == [1, 2]
    assert (revisions[0].lat, revisions[0].county_fips) == (revisions[1].lat, revisions[1].county_fips)
    (row,) = [h for h in store.list_hubs(settings.db_path) if h.id == "minneapolis"]
    assert '"restored_from_revision": 1' in (row.resolution_json or "")


def test_restored_hub_returns_to_the_agent_catalog(env):
    client, _ = env
    add_memphis(client)
    client.delete("/api/hubs/memphis")
    assert restore(client, "memphis").status_code == 200
    cid = client.post("/api/conversations", json={}).json()["id"]
    run = ask(client, cid, "List the hubs")
    assert 'memphis: name="Memphis, TN"' in seen_instructions[-1]
    assert "memphis" in {r["hub_id"] for r in run["components"][0]["rows"]}


def test_restoring_an_active_hub_changes_nothing(env):
    client, settings = env
    r = restore(client, "dallas")
    assert r.status_code == 200 and r.json()["revision"] == 1
    assert [r.revision for r in store.list_hub_revisions(settings.db_path, "dallas")] == [1]


def test_unknown_hub_is_404(env):
    client, _ = env
    r = restore(client, "nope")
    assert r.status_code == 404 and r.json()["detail"] == "Hub not found"


def test_another_active_hub_in_the_same_county_refuses_the_restore(env):
    client, settings = env
    add_memphis(client)
    client.delete("/api/hubs/memphis")
    assert add_memphis(client)["hub_id"] == "memphis_2"  # Shelby County is occupied again
    r = restore(client, "memphis")
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert "memphis_2" in detail and "47157" in detail and "Archive or relocate" in detail
    (row,) = [h for h in store.list_hubs(settings.db_path) if h.id == "memphis"]
    assert (row.status, row.revision) == ("archived", 1)  # nothing stored
    # once the other hub is archived, the original hub can come back under its own id
    client.delete("/api/hubs/memphis_2")
    assert restore(client, "memphis").json()["revision"] == 2


def test_failed_revalidation_refuses_with_a_clear_reason(probe_env):
    client, settings, probe = probe_env
    client.delete("/api/hubs/denver")
    probe.fail = True
    r = restore(client, "denver")
    assert r.status_code == 422
    assert r.json()["detail"].startswith("Location rejected: ERA5 daily data incomplete")
    assert "no ERA5 values for this grid cell" in r.json()["detail"]
    (row,) = [h for h in store.list_hubs(settings.db_path) if h.id == "denver"]
    assert (row.status, row.revision) == ("archived", 1)
    assert [r.revision for r in store.list_hub_revisions(settings.db_path, "denver")] == [1]
    # the probe used the stored location and timezone (no re-resolution)
    assert probe.calls[-1] == (row.lat, row.lon, row.timezone)
    probe.fail = False
    assert restore(client, "denver").json()["revision"] == 2


def test_restore_after_a_rename_continues_the_revision_sequence(env):
    client, settings = env
    client.patch("/api/hubs/miami", json={"name": "Miami DC"})
    client.delete("/api/hubs/miami")
    hub = restore(client, "miami").json()
    assert (hub["name"], hub["revision"]) == ("Miami DC", 3)
    assert [(r.revision, r.name) for r in store.list_hub_revisions(settings.db_path, "miami")] == [
        (1, "Miami, FL"),
        (2, "Miami DC"),
        (3, "Miami DC"),
    ]


def test_archive_then_restore_leaves_earlier_evidence_unchanged(env):
    client, settings = env
    db = settings.db_path
    add_memphis(client)
    cid = client.post("/api/conversations", json={}).json()["id"]
    first = ask(client, cid, "How does Memphis compare with Dallas?")
    evidence_before = store.get_evidence(db, cid, ["E1"])
    view_before = presentation.build_run_view(db, first["run_id"]).model_dump()

    client.delete("/api/hubs/memphis")
    assert restore(client, "memphis").json()["revision"] == 2
    assert store.get_evidence(db, cid, ["E1"]) == evidence_before
    assert presentation.build_run_view(db, first["run_id"]).model_dump() == view_before

    # the same question after the restore computes new evidence: the reuse key carries the revision, so
    # evidence from before the archive is never presented as the restored hub's
    second = ask(client, cid, "How does Memphis compare with Dallas?")
    assert second["components"][0]["evidence_id"] == "E2"
    snapshots = {
        eid: next(s for s in Matrix.model_validate_json(raw).hub_snapshots if s.hub_id == "memphis")
        for eid, raw in store.get_evidence(db, cid, ["E1", "E2"]).items()
    }
    assert (snapshots["E1"].revision, snapshots["E2"].revision) == (1, 2)
    assert snapshots["E1"].county_fips == snapshots["E2"].county_fips == "47157"


# --------------------------------------------------------------------------- resolver re-validation


@pytest.mark.anyio
async def test_revalidate_checks_fema_and_weather_for_the_stored_location(tmp_path):
    denver = load_registry().get("denver")
    validation = await make_resolver(tmp_path).revalidate(denver)
    assert validation.ok
    assert [(c.check, c.status) for c in validation.checks] == [
        (ValidationCheckName.FEMA_RECORD, ValidationStatus.PASSED),
        (ValidationCheckName.WEATHER_AVAILABILITY, ValidationStatus.PASSED),
    ]


@pytest.mark.anyio
async def test_revalidate_fails_without_a_fema_record(tmp_path):
    denver = load_registry().get("denver")
    validation = await make_resolver(tmp_path, fema_drop={denver.county_fips}).revalidate(denver)
    assert not validation.ok
    detail = next(c.detail for c in validation.checks if c.check == ValidationCheckName.FEMA_RECORD)
    assert f"no record for county {denver.county_fips}" in detail


@pytest.mark.anyio
async def test_revalidate_fails_when_weather_data_is_unavailable(tmp_path):
    denver = load_registry().get("denver")
    validation = await make_resolver(tmp_path, weather_nulls=True).revalidate(denver)
    assert not validation.ok
    weather = next(c for c in validation.checks if c.check == ValidationCheckName.WEATHER_AVAILABILITY)
    assert weather.status == ValidationStatus.FAILED
