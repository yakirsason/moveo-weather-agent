"""Hub management through the HTTP API (M7, D26), offline: recorded geocoding/Census/FEMA responses, a
scripted FunctionModel and a temporary database.

J7: add "Memphis" -> candidates -> select -> validation (FIPS 47157, FEMA, weather) -> "How does Memphis
compare with Dallas?" analysed through the same tools, with the new hub in the agent catalog automatically.
Also: archiving or editing a hub leaves earlier evidence unchanged."""

from __future__ import annotations

from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app import presentation, store
from app.config import Settings
from app.contracts import Matrix
from app.main import create_app
from tests import geocoding_fixture as fx
from tests.test_api import call, final

RANK = {"metric": {"metric_id": "aggregate_building_loss_rate"}}
seen_instructions: list[str] = []


def _current_turn(messages: list) -> tuple[str, list[dict]]:
    idx = max(
        i
        for i, m in enumerate(messages)
        if isinstance(m, ModelRequest) and any(isinstance(p, UserPromptPart) for p in m.parts)
    )
    prompt = next(p.content for p in messages[idx].parts if isinstance(p, UserPromptPart))
    returns = [
        p.content
        for m in messages[idx:]
        if isinstance(m, ModelRequest)
        for p in m.parts
        if isinstance(p, ToolReturnPart) and isinstance(p.content, dict) and p.content.get("evidence_id")
    ]
    return prompt, returns


def analyst(messages: list, info: AgentInfo) -> ModelResponse:
    seen_instructions.append(info.instructions or "")
    prompt, returns = _current_turn(messages)
    if returns:
        eid = returns[-1]["evidence_id"]
        return final(info, "See the table.", [eid], [{"type": "table", "evidence_id": eid}])
    if "Memphis" in prompt:
        return call("rank_hubs", {**RANK, "hubs": {"hub_ids": ["memphis", "dallas"]}})
    if "hubs" in prompt:
        return call("get_hubs", {})
    raise AssertionError(prompt)


@pytest.fixture
def env(tmp_path):
    log: list[httpx.Request] = []
    # the real wiring: M3's Open-Meteo availability probe over the mock transport (synthetic ERA5 body)
    settings = Settings(db_path=tmp_path / "app.db", today_override=date(2026, 12, 2))
    app = create_app(settings, model=FunctionModel(analyst), transport=fx.transport(log))
    seen_instructions.clear()
    with TestClient(app) as client:
        yield client, settings, log


def ask(client: TestClient, conversation_id: str, text: str) -> dict:
    r = client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def add_memphis(client: TestClient) -> dict:
    resolved = client.post("/api/hubs/resolve", json={"query": "Memphis"}).json()
    candidate = next(c for c in resolved["candidates"] if c["admin1"] == "Tennessee")
    r = client.post("/api/hubs", json={"candidate": candidate})
    assert r.status_code == 201, r.text
    return r.json()


def test_seeded_hubs_are_served_from_the_database(env):
    client, settings, _ = env
    hubs = client.get("/api/hubs").json()
    assert len(hubs) == 8 and {h["hub_id"] for h in hubs} >= {"dallas", "houston"}
    assert len(store.list_hubs(settings.db_path)) == 8


def test_j7_add_memphis_then_compare_with_dallas(env):
    client, settings, log = env
    # search -> several candidates, never auto-selected
    resolved = client.post("/api/hubs/resolve", json={"query": "Memphis"})
    assert resolved.status_code == 200
    body = resolved.json()
    assert body["selection_required"] is True and len(body["candidates"]) > 1
    candidate = next(c for c in body["candidates"] if c["admin1"] == "Tennessee")
    # select -> validation results
    validation = client.post("/api/hubs/validate", json={"candidate": candidate}).json()
    assert validation["ok"] is True
    assert validation["proposed"]["county_fips"] == "47157"
    assert {c["check"]: c["status"] for c in validation["checks"]} == {
        "country": "passed",
        "county": "passed",
        "region": "passed",
        "timezone": "passed",
        "fema_record": "passed",
        "weather_availability": "passed",
        "duplicate": "passed",
    }
    # activate (the server re-validates; the client's coordinates are only the selected candidate's)
    created = client.post("/api/hubs", json={"candidate": candidate})
    assert created.status_code == 201, created.text
    hub = created.json()
    assert (hub["hub_id"], hub["county_fips"], hub["census_region"], hub["revision"]) == (
        "memphis",
        "47157",
        "South",
        1,
    )
    assert "memphis" in {h["hub_id"] for h in client.get("/api/hubs").json()}
    # the agent sees the new hub in its catalog and analyses it through the same tools
    cid = client.post("/api/conversations", json={}).json()["id"]
    run = ask(client, cid, "How does Memphis compare with Dallas?")
    assert run["status"] == "complete", run
    assert 'memphis: name="Memphis, TN" (Shelby County, TN; South)' in seen_instructions[0]
    (table,) = run["components"]
    assert {r["hub_id"] for r in table["rows"]} == {"memphis", "dallas"}
    memphis_row = next(r for r in table["rows"] if r["hub_id"] == "memphis")
    (cell,) = memphis_row["cells"].values()
    assert cell["status"] == "value" and cell["value"] > 0
    stored = Matrix.model_validate_json(store.get_evidence(settings.db_path, cid, ["E1"])["E1"])
    assert {(s.hub_id, s.revision, s.county_fips) for s in stored.hub_snapshots} >= {("memphis", 1, "47157")}
    hosts = [r.url.host for r in log]
    assert {"geocoding-api.open-meteo.com", "geocoding.geo.census.gov", "archive-api.open-meteo.com"} <= set(
        hosts
    )


def test_editing_or_archiving_a_hub_leaves_earlier_evidence_unchanged(env):
    client, settings, _ = env
    add_memphis(client)
    cid = client.post("/api/conversations", json={}).json()["id"]
    first = ask(client, cid, "How does Memphis compare with Dallas?")
    db = settings.db_path
    evidence_before = store.get_evidence(db, cid, ["E1"])
    view_before = presentation.build_run_view(db, first["run_id"]).model_dump()

    renamed = client.patch("/api/hubs/memphis", json={"name": "Memphis DC"}).json()
    assert (renamed["name"], renamed["revision"]) == ("Memphis DC", 2)
    address = client.post("/api/hubs/resolve", json={"query": "125 N Main St, Memphis, TN 38103"}).json()
    moved = client.patch("/api/hubs/memphis", json={"candidate": address["candidates"][0]})
    assert moved.status_code == 200, moved.text
    assert (moved.json()["lat"], moved.json()["revision"], moved.json()["name"]) == (
        fx.MEMPHIS_CITY_HALL[0],
        3,
        "Memphis DC",
    )
    # a new question after an edit computes new evidence (the request key carries the revision)
    second = ask(client, cid, "How does Memphis compare with Dallas now?")
    assert second["components"][0]["evidence_id"] == "E2"
    assert "Memphis DC" in {r["hub_name"] for r in second["components"][0]["rows"]}

    assert client.delete("/api/hubs/memphis").json()["status"] == "archived"
    assert store.get_evidence(db, cid, ["E1"]) == evidence_before
    assert presentation.build_run_view(db, first["run_id"]).model_dump() == view_before
    snapshot = next(
        s for s in Matrix.model_validate_json(evidence_before["E1"]).hub_snapshots if s.hub_id == "memphis"
    )
    assert (snapshot.revision, snapshot.name, snapshot.lat) == (1, "Memphis, TN", fx.MEMPHIS[0])
    revisions = store.list_hub_revisions(db, "memphis")
    assert [(r.revision, r.name) for r in revisions] == [
        (1, "Memphis, TN"),
        (2, "Memphis DC"),
        (3, "Memphis DC"),
    ]


def test_archived_hubs_leave_the_agent_catalog(env):
    client, _, _ = env
    add_memphis(client)
    assert client.delete("/api/hubs/memphis").status_code == 200
    assert "memphis" not in {h["hub_id"] for h in client.get("/api/hubs").json()}
    archived = client.get("/api/hubs", params={"include_archived": True}).json()
    assert next(h for h in archived if h["hub_id"] == "memphis")["status"] == "archived"
    cid = client.post("/api/conversations", json={}).json()["id"]
    run = ask(client, cid, "List the hubs")
    assert "memphis" not in seen_instructions[-1]
    assert "memphis" not in {r["hub_id"] for r in run["components"][0]["rows"]}
    assert client.patch("/api/hubs/memphis", json={"name": "x"}).status_code == 409
    assert client.delete("/api/hubs/memphis").status_code == 200  # idempotent


def test_rejections_and_errors(env):
    client, _, _ = env
    toronto = fx.toronto_canada()  # [M12e] the US-only search never offers it; a client may still post it
    r = client.post("/api/hubs", json={"candidate": toronto})
    assert r.status_code == 422 and "Outside the United States" in r.json()["detail"]
    assert client.post("/api/hubs/resolve", json={"query": "95, 10"}).status_code == 422
    assert client.patch("/api/hubs/nope", json={"name": "x"}).status_code == 404
    assert client.delete("/api/hubs/nope").status_code == 404
    assert client.patch("/api/hubs/dallas", json={}).status_code == 422  # nothing to change
    unchanged = client.patch("/api/hubs/dallas", json={"name": "Dallas, TX"}).json()
    assert unchanged["revision"] == 1  # same name: no new revision


def test_duplicate_names_get_unique_ids(env):
    client, _, _ = env
    assert add_memphis(client)["hub_id"] == "memphis"
    client.delete("/api/hubs/memphis")
    assert add_memphis(client)["hub_id"] == "memphis_2"  # archived ids are never reused


def test_the_last_active_hub_cannot_be_archived(env):
    client, _, _ = env
    for hub in client.get("/api/hubs").json()[:-1]:
        assert client.delete(f"/api/hubs/{hub['hub_id']}").status_code == 200
    last = client.get("/api/hubs").json()[0]["hub_id"]
    assert client.delete(f"/api/hubs/{last}").status_code == 409


def test_search_outage_is_reported(tmp_path):
    settings = Settings(db_path=tmp_path / "app.db")
    app = create_app(settings, transport=fx.transport(fail_hosts={"geocoding-api.open-meteo.com"}))
    with TestClient(app) as client:
        r = client.post("/api/hubs/resolve", json={"query": "Memphis"})
    assert r.status_code == 503 and "unavailable" in r.json()["detail"]


def test_m12_relocate_and_add_a_hub_by_nashville_coordinates(env):
    """Live QA: relocating a hub to "36.1627, -86.7816" (Nashville, TN) was refused (no timezone: the Census
    place is "Nashville-Davidson metropolitan government (balance)"). Relocation and creation now pass."""
    client, _, _ = env
    add_memphis(client)
    (candidate,) = client.post("/api/hubs/resolve", json={"query": "36.1627, -86.7816"}).json()["candidates"]
    moved = client.patch("/api/hubs/memphis", json={"candidate": candidate})
    assert moved.status_code == 200, moved.text
    hub = moved.json()
    assert (hub["county_fips"], hub["state"], hub["timezone"], hub["revision"]) == (
        "47037",
        "TN",
        "America/Chicago",
        2,
    )
    assert hub["name"] == "Memphis, TN"  # relocation keeps the name; the user renames it
    client.patch(
        "/api/hubs/memphis",
        json={
            "candidate": next(
                c
                for c in client.post("/api/hubs/resolve", json={"query": "Memphis"}).json()["candidates"]
                if c["admin1"] == "Tennessee"
            )
        },
    )
    created = client.post("/api/hubs", json={"candidate": candidate, "name": "Nashville, TN"})
    assert created.status_code == 201, created.text
    assert (created.json()["hub_id"], created.json()["county_fips"]) == ("nashville", "47037")


def test_m12_memphis_search_lists_tennessee_first_with_explicit_states(env):
    client, _, _ = env
    body = client.post("/api/hubs/resolve", json={"query": "Memphis"}).json()
    first = body["candidates"][0]
    assert (first["label"], first["name"], first["admin2"]) == (
        "Memphis, Tennessee (TN), United States",
        "Memphis, TN",
        "Shelby",
    )
    assert body["selection_required"] is True
    validation = client.post("/api/hubs/validate", json={"candidate": first}).json()
    assert (validation["proposed"]["county_fips"], validation["proposed"]["county_name"]) == (
        "47157",
        "Shelby County",
    )


def test_d81_whitespace_only_names_are_refused_and_relocate_can_rename(env):
    """D81 U1: a whitespace-only name is refused on create and rename (422), nothing changes. U6: one PATCH
    with a candidate and a name relocates and renames in one revision (the Relocate confirmation uses it)."""
    client, _, _ = env
    resolved = client.post("/api/hubs/resolve", json={"query": "Memphis"}).json()
    memphis = next(c for c in resolved["candidates"] if c["admin1"] == "Tennessee")
    assert client.post("/api/hubs", json={"candidate": memphis, "name": "   "}).status_code == 422
    assert "memphis" not in {h["hub_id"] for h in client.get("/api/hubs").json()}

    client.post("/api/hubs", json={"candidate": memphis, "name": "Memphis, MI"})  # the owner's hosted case
    blank = client.patch("/api/hubs/memphis", json={"name": " \t "})
    assert blank.status_code == 422 and "empty" in blank.json()["detail"]
    (nashville,) = client.post("/api/hubs/resolve", json={"query": "36.1627, -86.7816"}).json()["candidates"]
    assert client.patch("/api/hubs/memphis", json={"candidate": nashville, "name": "  "}).status_code == 422
    moved = client.patch("/api/hubs/memphis", json={"candidate": nashville, "name": "Davidson County, TN"})
    assert moved.status_code == 200, moved.text
    hub = moved.json()
    assert (hub["name"], hub["county_fips"], hub["revision"]) == ("Davidson County, TN", "47037", 2)
