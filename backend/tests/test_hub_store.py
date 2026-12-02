"""Hubs persistence (M7): migration, first-start seeding, revisions, archive, fixed statement counts."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import replace

import pytest

from app import store
from app.hubs import HUBS_FILE, STATES, load_registry


def _row(hub_id: str = "memphis", revision: int = 1, **kw) -> store.HubRow:
    base = store.HubRow(
        id=hub_id,
        revision=revision,
        name="Memphis, TN",
        lat=35.14953,
        lon=-90.04898,
        county_fips="47157",
        county_name="Shelby County",
        state="TN",
        census_region="South",
        census_division="East South Central",
        timezone="America/Chicago",
        status="active",
        resolution_json=None,
        created_at="2026-12-02T00:00:00.000+00:00",
        updated_at="2026-12-02T00:00:00.000+00:00",
    )
    return replace(base, **kw)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "app.db"
    store.init_db(path)
    return path


def test_migration_creates_hub_tables_and_is_idempotent(db):
    version = store.init_db(db)
    assert version == len(store.MIGRATIONS)
    with store.connect(db) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"hubs", "hub_revisions"} <= tables


def test_seed_only_when_empty(db):
    rows = [_row("a"), _row("b", county_fips="47001")]
    assert store.seed_hubs(db, rows) == 2
    assert store.seed_hubs(db, [_row("c")]) == 0  # second start: never re-seeds or overwrites
    assert [r.id for r in store.list_hubs(db)] == ["a", "b"]
    assert [r.revision for r in store.list_hub_revisions(db, "a")] == [1]


def test_fips_stays_a_five_character_string(db):
    store.insert_hub(db, _row("denver", county_fips="08031"))
    (row,) = store.list_hubs(db)
    assert row.county_fips == "08031" and isinstance(row.county_fips, str)


def test_update_appends_a_revision_and_checks_the_expected_revision(db):
    store.insert_hub(db, _row())
    store.update_hub(db, _row(revision=2, name="Memphis DC"), expected_revision=1)
    with pytest.raises(store.HubConflictError):
        store.update_hub(db, _row(revision=2, name="stale"), expected_revision=1)
    (current,) = store.list_hubs(db)
    assert (current.revision, current.name) == (2, "Memphis DC")
    assert [(r.revision, r.name) for r in store.list_hub_revisions(db, "memphis")] == [
        (1, "Memphis, TN"),
        (2, "Memphis DC"),
    ]


def test_archive_keeps_the_record_and_blocks_edits(db):
    store.insert_hub(db, _row())
    assert store.archive_hub(db, "memphis") is True
    assert store.archive_hub(db, "memphis") is False  # already archived
    (row,) = store.list_hubs(db)
    assert row.status == "archived"
    with pytest.raises(store.HubConflictError):
        store.update_hub(db, _row(revision=2), expected_revision=1)


def test_restore_appends_a_revision_and_checks_the_archived_state(db):
    """D44: restore reactivates the same id as revision n+1 (D37 rules); the earlier revision is kept."""
    store.insert_hub(db, _row())
    restored = _row(revision=2, resolution_json='{"restored_from_revision": 1}')
    with pytest.raises(store.HubConflictError):
        store.restore_hub(db, restored, expected_revision=1)  # still active: nothing to restore
    store.archive_hub(db, "memphis")
    with pytest.raises(store.HubConflictError):
        store.restore_hub(db, _row(revision=3), expected_revision=2)  # stale revision
    store.restore_hub(db, restored, expected_revision=1)
    (current,) = store.list_hubs(db)
    assert (current.id, current.status, current.revision) == ("memphis", "active", 2)
    assert current.resolution_json == '{"restored_from_revision": 1}'
    assert [(r.revision, r.name, r.county_fips) for r in store.list_hub_revisions(db, "memphis")] == [
        (1, "Memphis, TN", "47157"),
        (2, "Memphis, TN", "47157"),
    ]
    with pytest.raises(store.HubConflictError):
        store.restore_hub(db, _row(revision=3), expected_revision=2)  # active again


def test_status_is_constrained(db):
    with pytest.raises(sqlite3.IntegrityError):
        store.insert_hub(db, _row(status="deleted"))


def test_fixed_statement_counts(db, monkeypatch):
    """docs/dev-workflow.md §6: each action is a fixed number of statements, independent of hub count."""
    statements: list[str] = []
    real_connect = store.connect

    @contextmanager
    def traced(path):
        with real_connect(path) as conn:
            conn.set_trace_callback(statements.append)
            yield conn

    monkeypatch.setattr(store, "connect", traced)
    many = [_row(f"hub_{i}") for i in range(30)]
    store.seed_hubs(db, many)
    seed_statements = [s for s in statements if not s.startswith(("BEGIN", "COMMIT"))]
    # 1 count + 2 batched inserts (executemany is traced once per row, so check the distinct statements)
    assert len({s.split("(")[0] for s in seed_statements}) == 3
    statements.clear()
    store.list_hubs(db)
    assert len(statements) == 1
    store.archive_hub(db, "hub_3")
    statements.clear()
    store.restore_hub(db, _row("hub_3", revision=2), expected_revision=1)
    # restore: 1 update + 1 revision insert in one transaction, whatever the number of hubs
    assert [s.split()[0] for s in statements] == ["BEGIN", "UPDATE", "INSERT", "COMMIT"]


def test_seed_file_matches_the_official_state_table():
    """The 8 Phase-1-verified hubs agree with the Census state -> region/division table."""
    for hub in load_registry(HUBS_FILE).list_all():
        state = STATES[hub.county_fips[:2]]
        assert (state.usps, state.region, state.division) == (
            hub.state,
            hub.census_region,
            hub.census_division,
        )
    assert len(STATES) == 51  # 50 states + DC
