"""Alerts (D70, bonus A1): deterministic rules recomputed through the shared loader and the engine, compared
with the last good snapshot by displayed value and rank. Offline: fake source clients (exact control of the
values, failures and timing) for the rule logic, and the recorded MockTransport for the API and the CLI."""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import alerts, cli, store
from app.config import Settings
from app.contracts import (
    AlertChange,
    AlertCheckStatus,
    AlertHubState,
    AlertMetricView,
    AlertRankCause,
    AlertRule,
    Cell,
    CellStatus,
    DailyWeather,
    SourceErrorCode,
    SourceRef,
    WeatherVariable,
)
from app.hubs import HubRegistry, load_registry
from app.main import create_app
from app.sources import SourceError
from app.sources.fema import normalise
from tests import fema_fixture
from tests import geocoding_fixture as fx

TODAY = date(2026, 12, 2)
GOLDEN = ["houston", "miami", "st_louis", "denver", "dallas", "chicago", "minneapolis", "detroit"]
INDEX_RULE = AlertRule(
    id="index", label="Building-loss index", metric={"metric_id": "aggregate_building_loss_rate"}
)
FREEZE_RULE = AlertRule(
    id="freeze",
    label="Freezing days, last 90 days",
    metric={"metric_id": "freezing_days", "period": {"relative": "last_n_days", "n": 90}},
)


# --------------------------------------------------------------------------- fakes


class FakeFema:
    """`FemaClient.counties` over the recorded attributes, editable per test; can fail or block."""

    def __init__(self) -> None:
        self.attrs = fema_fixture.attributes_by_fips()
        self.fail: SourceErrorCode | None = None
        self.calls = 0
        self.gate: asyncio.Event | None = None

    async def counties(self, fips_codes, *, deadline=None):
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.fail is not None:
            raise SourceError("FEMA is down", code=self.fail)
        wanted = set(fips_codes)
        records = {f: normalise(copy.deepcopy(a)) for f, a in self.attrs.items() if f in wanted}
        ref = SourceRef(name="FEMA NRI", dataset_version="1.20", url="https://example", attribution_text="t")
        return records, ref


class FakeWeather:
    """`OpenMeteoClient.daily`: Tmin -1 C every `step[hub]`-th day (a different count per hub), else 5 C;
    days on or after `null_from[hub]` are null (ERA5 delay); hubs in `fail` raise a source error."""

    def __init__(self, registry: HubRegistry) -> None:
        self.by_location = {(h.lat, h.lon): h.hub_id for h in registry.list_all()}
        self.step = {h: i + 2 for i, h in enumerate(GOLDEN)}
        self.null_from: dict[str, date] = {}
        self.fail: set[str] = set()

    async def daily(self, lat, lon, timezone, start, end, *, today, deadline=None):
        hub_id = self.by_location[(lat, lon)]
        if hub_id in self.fail:
            raise SourceError("Open-Meteo timed out", code=SourceErrorCode.TIMEOUT)
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        cutoff = self.null_from.get(hub_id)

        def tmin(d: date) -> float | None:
            if cutoff is not None and d >= cutoff:
                return None
            return -1.0 if d.toordinal() % self.step[hub_id] == 0 else 5.0

        values = {v: [0.0 if not cutoff or d < cutoff else None for d in days] for v in WeatherVariable}
        values[WeatherVariable.TEMPERATURE_2M_MIN] = [tmin(d) for d in days]
        series = DailyWeather(grid_lat=lat, grid_lon=lon, timezone=timezone, dates=days, values=values)
        return series, SourceRef(name="Open-Meteo", url="https://example", attribution_text="t")


@pytest.fixture
def registry() -> HubRegistry:
    return HubRegistry(load_registry().list_all())


@pytest.fixture
def settings(tmp_path) -> Settings:
    s = Settings(db_path=tmp_path / "app.db", today_override=TODAY, alerts_file=tmp_path / "alerts.json")
    store.init_db(s.db_path)
    return s


@pytest.fixture
def fema() -> FakeFema:
    return FakeFema()


@pytest.fixture
def weather(registry) -> FakeWeather:
    return FakeWeather(registry)


def checker(settings, registry, fema, weather, *rules: AlertRule) -> alerts.AlertChecker:
    return alerts.AlertChecker(settings, list(rules), fema=fema, weather=weather, registry=registry)


def check(c: alerts.AlertChecker):
    return asyncio.run(c.check())


def set_status(registry: HubRegistry, hub_id: str, **changes) -> None:
    """Archive / restore / rename a hub in the in-memory registry (the Hubs API does the same via the DB)."""
    hubs = [h.model_copy(update=changes) if h.hub_id == hub_id else h for h in registry.list_all()]
    registry.replace(hubs)


def fips(registry: HubRegistry, hub_id: str) -> str:
    return registry.get(hub_id, include_archived=True).county_fips


def by_hub(events) -> dict:
    return {e.hub_id: e for e in events}


# --------------------------------------------------------------------------- baseline and changes


def test_first_check_sets_the_baseline_without_alerting(settings, registry, fema, weather):
    result = check(checker(settings, registry, fema, weather, INDEX_RULE))
    assert result.events == []
    (status,) = result.rules
    assert status.last_status == AlertCheckStatus.BASELINE
    assert status.last_good_at is not None and status.metric is not None
    assert status.metric.label == "Building-loss index" and status.metric.significant_digits == 3
    assert [h.hub_id for h in status.hubs] == GOLDEN  # the engine's ranking, highest first
    assert [h.rank for h in status.hubs] == list(range(1, 9))
    assert store.list_alert_events(settings.db_path) == []


def test_unchanged_values_do_not_alert(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE, FREEZE_RULE)
    check(c)
    result = check(c)
    assert result.events == []
    assert {r.last_status for r in result.rules} == {AlertCheckStatus.OK}


def test_archiving_a_hub_shifts_ranks_and_alerts(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    set_status(registry, "minneapolis", status="archived")  # #7 of 8
    result = check(c)
    events = by_hub(result.events)
    assert set(events) == {"minneapolis", "detroit"}  # hubs above #7 keep their rank: no alert
    assert events["minneapolis"].changes == [AlertChange.LEFT] and events["minneapolis"].current is None
    detroit = events["detroit"]
    assert detroit.changes == [AlertChange.RANK]
    assert (detroit.previous.rank, detroit.current.rank) == (8, 7)
    assert detroit.previous.display == detroit.current.display  # same value, new rank
    assert "rank #8 of 8 -> #7 of 7" in detroit.message
    assert result.rules[0].hubs[-1].hub_id == "detroit"  # the new snapshot replaced the old one
    stored = store.list_alert_events(settings.db_path)
    assert {e.hub_id for e in stored} == {"minneapolis", "detroit"}


def test_adding_or_restoring_a_hub_joins_and_shifts_the_ranks_below_it(settings, registry, fema, weather):
    set_status(registry, "houston", status="archived")
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)  # baseline without Houston: Miami is #1
    set_status(registry, "houston", status="active", revision=2)  # restored as revision 2 (D44)
    events = by_hub(check(c).events)
    assert events["houston"].changes == [AlertChange.JOINED]
    assert events["houston"].previous is None and events["houston"].current.rank == 1
    assert "joined" in events["houston"].message
    for i, hub_id in enumerate(GOLDEN[1:], start=1):  # every other hub moved down one place
        assert events[hub_id].changes == [AlertChange.RANK]
        assert (events[hub_id].previous.rank, events[hub_id].current.rank) == (i, i + 1)


def test_listed_alerts_keep_the_check_order_and_the_whole_latest_check(settings, registry, fema, weather):
    """QA: the list must show every alert of the latest check, in the checker's order (new rank, then hubs
    that left), even when the latest check has more alerts than the requested limit."""
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    set_status(registry, "minneapolis", status="archived")
    first = check(c).events  # Detroit (rank), Minneapolis (left)
    assert [e.hub_id for e in first] == ["detroit", "minneapolis"]
    set_status(registry, "houston", status="archived")
    set_status(registry, "minneapolis", status="active", revision=2)
    latest = check(c).events  # 5 hubs move up, Minneapolis joins (#6), Houston leaves; Detroit stays #7
    assert len(latest) == 7
    assert [e.hub_id for e in latest][-1] == "houston"  # hubs that left come after the ranked ones
    ranks = [e.current.rank for e in latest if e.current is not None]
    assert ranks == sorted(ranks)
    listed = c.view(limit=3).events
    assert [e.id for e in listed[: len(latest)]] == [e.id for e in latest]  # all 7 despite limit=3
    assert len(listed) == len(latest)  # the limit is filled by the latest check already
    older = c.view(limit=50).events
    assert [e.id for e in older] == [e.id for e in latest] + [e.id for e in first]


def test_float_noise_below_display_precision_does_not_alert(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    first = check(c)
    houston = fema.attrs[fips(registry, "houston")]
    houston["HRCN_ALRB"] *= 1 + 1e-9  # changes the stored float, not the displayed value
    result = check(c)
    assert result.events == []
    assert result.rules[0].hubs[0].cell.value != first.rules[0].hubs[0].cell.value
    assert result.rules[0].hubs[0].display == first.rules[0].hubs[0].display
    houston["HRCN_ALRB"] *= 1.5  # a change the user can see
    (event,) = check(c).events
    assert event.hub_id == "houston" and event.changes == [AlertChange.VALUE]
    assert event.previous.display != event.current.display
    assert f"${event.previous.display} per $1M/yr -> ${event.current.display} per $1M/yr" in event.message


def _store_as_old_unit(settings, unit: str, divisor: float) -> None:
    """Rewrite the stored snapshot of INDEX_RULE as a check before D79 would have stored it (%/yr)."""
    import sqlite3

    from app import presentation
    from app.contracts import AlertHubState, AlertMetricView

    with sqlite3.connect(settings.db_path) as db:
        (metric_json,) = db.execute(
            "SELECT metric_json FROM alert_rule_state WHERE rule_id = 'index'"
        ).fetchone()
        metric = AlertMetricView.model_validate_json(metric_json).model_copy(
            update={"unit": unit, "decimals": 4, "min_decimals": None, "display_floor": None}
        )
        db.execute(
            "UPDATE alert_rule_state SET metric_json = ? WHERE rule_id = 'index'", (metric.model_dump_json(),)
        )
        for hub_id, state_json in db.execute("SELECT hub_id, state_json FROM alert_snapshots").fetchall():
            state = AlertHubState.model_validate_json(state_json)
            value = state.cell.value / divisor if state.cell.value is not None else None
            display = presentation.display_text(value, state.cell.status, unit, 4)
            old = state.model_copy(
                update={"cell": state.cell.model_copy(update={"value": value}), "display": display}
            )
            db.execute(
                "UPDATE alert_snapshots SET value = ?, display = ?, state_json = ? WHERE hub_id = ?",
                (value, display, old.model_dump_json(), hub_id),
            )


def test_d79_unit_change_converts_the_old_snapshot_and_never_alerts(settings, registry, fema, weather):
    """D79: the index moved from %/yr to $ per $1M/yr (x 10,000). A snapshot stored in %/yr is converted
    before comparing, so the unit change alone raises no value alert; a real change still alerts."""
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    _store_as_old_unit(settings, "%/yr", 10_000)
    result = check(c)
    assert result.events == []
    (status,) = result.rules
    assert status.last_status == AlertCheckStatus.OK and "converted before comparing" in (
        status.last_detail or ""
    )
    assert status.metric.unit == "$ per $1M/yr"
    _store_as_old_unit(settings, "%/yr", 10_000)
    fema.attrs[fips(registry, "houston")]["HRCN_ALRB"] *= 1.5
    (event,) = check(c).events  # a change the user can see still alerts across the unit change
    assert event.hub_id == "houston" and event.changes == [AlertChange.VALUE]
    assert event.message.count("per $1M/yr") == 2 and "%/yr" not in event.message


def test_d79_unknown_unit_change_starts_a_new_baseline(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    _store_as_old_unit(settings, "furlongs/yr", 3.0)
    result = check(c)
    assert result.events == []
    assert result.rules[0].last_status == AlertCheckStatus.BASELINE
    assert "new baseline" in (result.rules[0].last_detail or "")


def test_revision_change_alerts(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    set_status(registry, "dallas", name="Dallas-Fort Worth, TX", revision=2)  # a rename is a revision (D37)
    (event,) = check(c).events
    assert event.hub_id == "dallas" and event.changes == [AlertChange.REVISION]
    assert event.hub_name == "Dallas-Fort Worth, TX" and "revision 1 -> 2" in event.message


def test_conditions_limit_what_alerts(settings, registry, fema, weather):
    rule = INDEX_RULE.model_copy(update={"conditions": ["value"]})
    c = checker(settings, registry, fema, weather, rule)
    check(c)
    set_status(registry, "minneapolis", status="archived")
    assert check(c).events == []  # rank and membership changes are not watched by this rule


# --------------------------------------------------------------------------- why a rank moved (M12f, D78)


def test_d78_rank_moved_by_a_hub_leaving_is_a_network_change(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    set_status(registry, "minneapolis", status="archived")
    events = by_hub(check(c).events)
    detroit = events["detroit"]
    assert detroit.changes == [AlertChange.RANK]  # detection unchanged
    assert detroit.rank_cause == AlertRankCause.HUB_SET
    assert (detroit.hubs_joined, detroit.hubs_left) == ([], ["Minneapolis, MN"])
    left = events["minneapolis"]  # the hub that left carries no cause: it is the network change itself
    assert left.rank_cause is None and left.hubs_left == []


def test_d78_rank_moved_by_a_hub_joining_is_a_network_change(settings, registry, fema, weather):
    set_status(registry, "houston", status="archived")
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    set_status(registry, "houston", status="active", revision=2)
    events = by_hub(check(c).events)
    for hub_id in GOLDEN[1:]:
        assert events[hub_id].rank_cause == AlertRankCause.HUB_SET
        assert (events[hub_id].hubs_joined, events[hub_id].hubs_left) == (["Houston, TX"], [])
    assert events["houston"].rank_cause is None


def test_d78_rank_moved_by_another_hubs_value_is_not_a_network_change(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    detroit = fema.attrs[fips(registry, "detroit")]
    for key in [k for k in detroit if k.endswith("_ALRB") and isinstance(detroit[k], float)]:
        detroit[key] *= 1000  # Detroit (#8) becomes #1: every other hub moves down one place
    events = by_hub(check(c).events)
    assert AlertChange.VALUE in events["detroit"].changes
    assert events["detroit"].rank_cause is None  # its own value changed: a risk change
    houston = events["houston"]
    assert houston.changes == [AlertChange.RANK] and houston.rank_cause == AlertRankCause.OTHER_HUBS
    assert (houston.hubs_joined, houston.hubs_left) == ([], [])


def test_d78_a_hub_leaving_below_is_not_a_cause_of_the_moves_above_it(settings, registry, fema, weather):
    # [D82] was "mixed" naming Minneapolis: a hub that leaves below a hub cannot move it (D5)
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    set_status(registry, "minneapolis", status="archived")  # #7 leaves
    detroit = fema.attrs[fips(registry, "detroit")]
    for key in [k for k in detroit if k.endswith("_ALRB") and isinstance(detroit[k], float)]:
        detroit[key] *= 1000  # and Detroit (#8) jumps to #1 in the same check
    events = by_hub(check(c).events)
    moved = {h: e for h, e in events.items() if e.changes == [AlertChange.RANK]}
    assert set(moved) == set(GOLDEN[:6])  # Houston ... Chicago each move down one place
    assert all(e.rank_cause == AlertRankCause.OTHER_HUBS for e in moved.values())
    assert all((e.hubs_joined, e.hubs_left) == ([], []) for e in moved.values())
    assert all(e.hubs_crossed == ["Detroit, MI"] for e in moved.values())  # the hub that overtook them


def test_d78_a_hub_above_losing_its_rank_is_not_a_pure_network_change(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    set_status(registry, "houston", status="archived")  # #1 leaves
    dallas = fema.attrs[fips(registry, "dallas")]  # #5 becomes insufficient data (no rank) in the same check
    dallas["TRND_EALR"], dallas["TRND_ALRB"] = "Insufficient Data", None
    events = by_hub(check(c).events)
    assert events["dallas"].rank_cause is None  # its own status changed
    chicago = events["chicago"]  # #6 -> #4: moved by Houston leaving AND by Dallas losing its rank
    assert chicago.changes == [AlertChange.RANK] and chicago.rank_cause == AlertRankCause.MIXED
    assert (chicago.hubs_left, chicago.hubs_crossed) == (["Houston, TX"], ["Dallas, TX"])
    miami = events["miami"]  # #2 -> #1: only Houston leaving moved it
    assert (miami.rank_cause, miami.hubs_left, miami.hubs_crossed) == (
        AlertRankCause.HUB_SET,
        ["Houston, TX"],
        [],
    )


def test_d78_old_stored_events_without_a_cause_still_load(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    set_status(registry, "minneapolis", status="archived")
    (stored, *_) = check(c).events
    legacy = json.loads(stored.model_dump_json())
    for key in ("rank_cause", "hubs_joined", "hubs_left", "hubs_crossed"):
        legacy.pop(key)
    event = type(stored).model_validate(legacy)  # events stored before D78
    assert (event.rank_cause, event.hubs_joined, event.hubs_left) == (None, [], [])
    assert event.hubs_crossed is None  # not derived (before D82): the UI makes no claim it cannot verify


# --------------------------------------------------------------------------- which hubs moved it (M12j, D82)
#
# Pure: `compare_snapshots` over hand-built snapshots with competition ranks (ties share a rank, the next
# rank is skipped), so every attribution case is exact. A hub's rank is 1 + the hubs strictly above it.


def snap(of: int | None = None, **hubs: tuple[float, int | None]) -> dict[str, AlertHubState]:
    """{hub_id: (value, rank)} -> states; `of` defaults to the number of ranked hubs."""
    ranked = of if of is not None else sum(1 for _, r in hubs.values() if r is not None)
    return {
        h: AlertHubState(
            hub_id=h,
            hub_name=h.replace("_", " ").title(),
            revision=1,
            cell=Cell(status=CellStatus.VALUE, value=v),
            display=str(v),
            rank=r,
            ranked_of=ranked,
        )
        for h, (v, r) in hubs.items()
    }


def compare(previous, current) -> dict:
    return by_hub(
        alerts.compare_snapshots(
            INDEX_RULE, METRIC_VIEW, previous, current, datetime(2026, 12, 3, tzinfo=UTC)
        )
    )


METRIC_VIEW = AlertMetricView(
    metric_id="freezing_days", label="Freezing days", unit="days", dimension="disruption_exposure", decimals=0
)


def why(event) -> tuple:
    return (event.rank_cause, event.hubs_joined, event.hubs_left, event.hubs_crossed)


def test_d82_owner_example_a_hub_added_below_never_explains_a_drop():
    """The hosted check: Chico, CA joined 8th of 10; St. Louis moved 4th -> 5th because Denver (tied with it
    before) now ranks above it. Chico is below St. Louis, so it is not a cause."""
    before = snap(
        minneapolis=(14, 1),
        detroit=(11, 2),
        chicago=(9, 3),
        denver=(5, 4),
        st_louis=(5, 4),
        memphis=(4, 6),
        dallas=(2, 7),
        houston=(0, 8),
        miami=(0, 8),
    )
    after = snap(
        minneapolis=(14, 1),
        detroit=(11, 2),
        chicago=(9, 3),
        denver=(7, 4),
        st_louis=(5, 5),
        memphis=(4, 6),
        dallas=(2, 7),
        chico=(1, 8),
        houston=(0, 9),
        miami=(0, 9),
    )
    events = compare(before, after)
    assert set(events) == {"denver", "st_louis", "chico", "houston", "miami"}  # detection unchanged
    assert events["denver"].changes == [AlertChange.VALUE] and events["denver"].rank_cause is None
    st_louis = events["st_louis"]
    assert st_louis.changes == [AlertChange.RANK]
    assert why(st_louis) == (AlertRankCause.OTHER_HUBS, [], [], ["Denver"])  # never "Chico was added"
    for below in ("houston", "miami"):  # 8th -> 9th: Chico (8th) now ranks above them
        assert why(events[below]) == (AlertRankCause.HUB_SET, ["Chico"], [], [])


def test_d82_only_joined_hubs_above_are_named():
    before = snap(a=(9, 1), b=(7, 2), c=(5, 3))
    after = snap(x=(8, 2), a=(9, 1), b=(7, 3), y=(6, 4), c=(5, 5))  # X joins above B, Y between B and C
    events = compare(before, after)
    assert why(events["b"]) == (AlertRankCause.HUB_SET, ["X"], [], [])  # Y is below B
    assert why(events["c"]) == (AlertRankCause.HUB_SET, ["X", "Y"], [], [])  # both above C, rank order
    assert "a" not in events


def test_d82_only_left_hubs_above_are_named_for_a_rise():
    before = snap(a=(9, 1), b=(7, 2), c=(5, 3), d=(3, 4), e=(1, 5))
    after = snap(a=(9, 1), c=(5, 2), e=(1, 3))  # B (above C) and D (below C, above E) leave
    events = compare(before, after)
    assert why(events["c"]) == (AlertRankCause.HUB_SET, [], ["B"], [])  # D was below C: not a cause
    assert why(events["e"]) == (AlertRankCause.HUB_SET, [], ["B", "D"], [])


def test_d82_a_hub_leaving_below_never_explains_a_rise():
    before = snap(a=(9, 1), b=(7, 2), c=(5, 3), d=(3, 4))
    after = snap(b=(7, 1), a=(5, 2), c=(5, 2))  # D (below) leaves; A falls level with C
    events = compare(before, after)
    assert AlertChange.VALUE in events["a"].changes
    assert why(events["b"]) == (AlertRankCause.OTHER_HUBS, [], [], ["A"])  # A no longer above B
    assert why(events["c"]) == (AlertRankCause.OTHER_HUBS, [], [], ["A"])  # tied now: not above C


def test_d82_ties_follow_competition_ranks():
    before = snap(a=(9, 1), b=(7, 2), c=(5, 3))
    # X joins level with B (shares 2nd): B keeps its rank number, so no alert; C moves 3rd -> 4th, X is
    # strictly above C, so X is its cause
    after = snap(a=(9, 1), b=(7, 2), x=(7, 2), c=(5, 4))
    events = compare(before, after)
    assert "b" not in events
    assert why(events["c"]) == (AlertRankCause.HUB_SET, ["X"], [], [])
    # a hub that was level with C and moves above it pushes C's rank number down: a cause (other hubs)
    before = snap(a=(9, 1), b=(5, 2), c=(5, 2))
    after = snap(a=(9, 1), b=(6, 2), c=(5, 3))
    assert why(compare(before, after)["c"]) == (AlertRankCause.OTHER_HUBS, [], [], ["B"])


def test_d82_mixed_names_the_joined_hub_and_the_hubs_that_overtook_it():
    before = snap(a=(9, 1), b=(7, 2), c=(5, 3), d=(3, 4))
    after = snap(a=(9, 1), x=(8, 2), b=(7, 3), d=(6, 4), c=(5, 5))  # X joins above C, D overtakes C
    events = compare(before, after)
    assert why(events["c"]) == (AlertRankCause.MIXED, ["X"], [], ["D"])
    assert why(events["b"]) == (AlertRankCause.HUB_SET, ["X"], [], [])


def test_d82_a_cause_against_the_move_is_not_named():
    # C rises 3rd -> 2nd: X joined above it (pushing it down one place) but A and B fell below it (up two)
    before = snap(a=(9, 1), b=(7, 2), c=(5, 3))
    after = snap(x=(8, 1), c=(5, 2), a=(4, 3), b=(3, 4))
    c = compare(before, after)["c"]
    assert why(c) == (AlertRankCause.OTHER_HUBS, [], [], ["A", "B"])  # X never "explains" a rise


def test_d82_unchanged_hub_set_names_the_hubs_that_overtook_or_were_overtaken():
    before = snap(a=(9, 1), b=(7, 2), c=(5, 3))
    after = snap(c=(10, 1), a=(9, 2), b=(7, 3))
    events = compare(before, after)
    assert why(events["a"]) == (AlertRankCause.OTHER_HUBS, [], [], ["C"])
    assert why(events["b"]) == (AlertRankCause.OTHER_HUBS, [], [], ["C"])
    assert events["c"].rank_cause is None and events["c"].hubs_crossed is None  # its own value changed


def test_d82_a_hub_gaining_or_losing_its_rank_is_named_as_another_hub():
    before = snap(a=(9, 1), b=(7, 2), c=(5, 3))
    after = snap(a=(9, None), b=(7, 1), c=(5, 2))  # A becomes not ranked (status change)
    after["a"] = after["a"].model_copy(
        update={"cell": Cell(status=CellStatus.INSUFFICIENT_DATA), "display": "Insufficient data"}
    )
    events = compare(before, after)
    assert events["a"].changes == [AlertChange.STATUS, AlertChange.RANK]
    assert why(events["b"]) == (AlertRankCause.OTHER_HUBS, [], [], ["A"])


# --------------------------------------------------------------------------- missing data and failures


def test_insufficient_data_is_a_status_never_zero(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    dallas = fema.attrs[fips(registry, "dallas")]  # #5
    dallas["TRND_EALR"], dallas["TRND_ALRB"] = "Insufficient Data", None
    result = check(c)
    events = by_hub(result.events)
    event = events["dallas"]
    assert event.changes == [AlertChange.STATUS, AlertChange.RANK]
    now = event.current
    assert now.cell.status == CellStatus.INSUFFICIENT_DATA and now.cell.value is None
    assert now.display == "Insufficient data" and now.rank is None
    assert "-> Insufficient data" in event.message and "-> 0 " not in event.message
    # the hubs below Dallas move up; the stored snapshot keeps no number for Dallas
    assert [events[h].current.rank for h in ("chicago", "minneapolis", "detroit")] == [5, 6, 7]
    _, rows = store.load_alert_state(settings.db_path)
    row = next(r for r in rows if r.hub_id == "dallas")
    assert row.value is None and row.status == "insufficient_data" and row.display == "Insufficient data"


def test_failed_source_never_alerts_and_keeps_the_last_good_snapshot(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    baseline = check(c).rules[0]
    set_status(registry, "minneapolis", status="archived")  # would alert if compared
    fema.fail = SourceErrorCode.UNAVAILABLE
    failed = check(c)
    assert failed.events == []
    status = failed.rules[0]
    assert status.last_status == AlertCheckStatus.INCOMPLETE
    assert (
        "FEMA National Risk Index" in status.last_detail
        and "last good snapshot is kept" in status.last_detail
    )
    assert status.last_good_at == baseline.last_good_at
    assert status.hubs == baseline.hubs  # nothing overwritten, nothing set to unavailable
    assert store.list_alert_events(settings.db_path) == []
    fema.fail = None  # the source is back: compared with the last GOOD snapshot
    events = by_hub(check(c).events)
    assert set(events) == {"minneapolis", "detroit"}


def test_a_hub_whose_weather_failed_makes_the_rule_incomplete(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, FREEZE_RULE)
    baseline = check(c).rules[0]
    weather.fail = {"denver"}
    status = check(c).rules[0]
    assert status.last_status == AlertCheckStatus.INCOMPLETE
    assert "Open-Meteo" in status.last_detail and "Denver, CO" in status.last_detail
    assert status.hubs == baseline.hubs
    assert store.list_alert_events(settings.db_path) == []


def test_weather_coverage_change_is_reported_as_coverage_not_risk(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, FREEZE_RULE)
    baseline = check(c).rules[0]
    assert {h.cell.coverage.valid_days for h in baseline.hubs} == {90}
    weather.null_from["houston"] = TODAY - timedelta(days=20)  # Houston now has fewer observed days
    result = check(c)
    events = by_hub(result.events)
    houston = events["houston"]
    assert houston.changes == [AlertChange.COVERAGE]  # not "value" or "rank"
    assert houston.current.comparable is False and houston.current.rank is None
    assert houston.current.cell.coverage.valid_days < 90
    assert "not in risk" in houston.message
    # the other hubs' ranks moved only because Houston left the ranking: also coverage, never risk
    others = [e for h, e in events.items() if h != "houston"]
    assert others and all(e.changes == [AlertChange.COVERAGE] for e in others)
    assert all(
        AlertChange.RANK not in e.changes and AlertChange.VALUE not in e.changes for e in events.values()
    )


def test_unsupported_period_is_an_error_status(settings, registry, fema, weather):
    rule = AlertRule(
        id="too_long",
        label="A 99-year window",
        metric={"metric_id": "freezing_days", "period": {"relative": "last_n_years", "n": 99}},
    )
    status = check(checker(settings, registry, fema, weather, rule)).rules[0]
    assert status.last_status == AlertCheckStatus.ERROR and status.last_detail
    assert status.hubs == []


def test_a_changed_rule_definition_starts_a_new_baseline(settings, registry, fema, weather):
    check(checker(settings, registry, fema, weather, INDEX_RULE))
    narrowed = INDEX_RULE.model_copy(update={"hub_ids": ["houston", "miami", "detroit"]})
    result = check(checker(settings, registry, fema, weather, narrowed))
    assert result.events == [] and result.rules[0].last_status == AlertCheckStatus.BASELINE
    assert [h.hub_id for h in result.rules[0].hubs] == ["houston", "miami", "detroit"]


# --------------------------------------------------------------------------- single flight and store


def test_concurrent_checks_are_single_flight(settings, registry, fema, weather):
    c = checker(settings, registry, fema, weather, INDEX_RULE)
    check(c)
    set_status(registry, "minneapolis", status="archived")

    async def two_at_once():
        fema.gate = asyncio.Event()
        first = asyncio.ensure_future(c.check())
        second = asyncio.ensure_future(c.check())
        await asyncio.sleep(0.05)
        fema.gate.set()
        return await asyncio.gather(first, second)

    calls_before = fema.calls
    first, second = asyncio.run(two_at_once())
    assert fema.calls - calls_before == 1  # the second request joined the running check
    assert first == second and len(first.events) == 2
    assert len(store.list_alert_events(settings.db_path)) == 2  # stored once


class _CountingConnection:
    def __init__(self, conn, seen: list[str]) -> None:
        self._conn, self._seen = conn, seen

    def execute(self, sql: str, *args):
        self._seen.append(sql)
        return self._conn.execute(sql, *args)

    def executemany(self, sql: str, *args):
        self._seen.append(sql)
        return self._conn.executemany(sql, *args)

    def __getattr__(self, name: str):
        return getattr(self._conn, name)


@pytest.fixture
def statements(monkeypatch) -> list[str]:
    seen: list[str] = []
    real_connect = store.connect

    @contextmanager
    def counting(db_path) -> Iterator:
        with real_connect(db_path) as conn:
            yield _CountingConnection(conn, seen)

    monkeypatch.setattr(store, "connect", counting)
    return seen


@pytest.mark.parametrize("hubs", [3, 8])
def test_store_statement_counts_are_fixed(settings, statements, hubs):
    def write(state, rows):
        snap = [
            store.AlertSnapshotRow("r", f"h{i}", f"H{i}", 1, "value", 1.0, "1", i + 1, hubs, True, "{}", "t")
            for i in range(hubs)
        ]
        events = [
            store.AlertEventRow(f"e{i}{len(rows)}", "r", "t", f"h{i}", "rank", "{}") for i in range(hubs)
        ]
        return store.AlertCheckWrite("ok", None, "{}", snap, events)

    def count(action) -> int:
        statements.clear()
        action()
        return len([s for s in statements if s not in ("BEGIN IMMEDIATE", "COMMIT")])

    db = settings.db_path
    assert (
        count(
            lambda: store.record_alert_check(db, rule_id="r", fingerprint="f", checked_at="t", compare=write)
        )
        == 6
    )
    assert (
        count(
            lambda: store.record_alert_check(db, rule_id="r", fingerprint="f", checked_at="u", compare=write)
        )
        == 6
    )
    assert (
        count(
            lambda: store.record_alert_failure(
                db, rule_id="r", fingerprint="f", checked_at="v", status="incomplete", detail="x"
            )
        )
        == 1
    )
    assert count(lambda: store.load_alert_state(db)) == 2
    assert count(lambda: store.list_alert_events(db)) == 1


def test_alert_tables_are_independent_of_conversations(settings, registry, fema, weather):
    conversation = store.create_conversation(settings.db_path, "c")
    check(checker(settings, registry, fema, weather, INDEX_RULE))
    assert store.delete_conversation(settings.db_path, conversation.id)
    states, rows = store.load_alert_state(settings.db_path)
    assert len(states) == 1 and len(rows) == 8


# --------------------------------------------------------------------------- rules file


def write_rules(path: Path, rules: list[dict]) -> Path:
    path.write_text(json.dumps({"rules": rules}), encoding="utf-8")
    return path


def test_rules_file_is_validated_against_the_metric_registry(tmp_path):
    good = {"id": "a", "label": "A", "metric": {"metric_id": "aggregate_building_loss_rate"}}
    assert [r.id for r in alerts.load_rules(write_rules(tmp_path / "ok.json", [good]))] == ["a"]
    assert alerts.load_rules(tmp_path / "missing.json") == []
    bad = [
        {**good, "metric": {"metric_id": "risk_score"}},  # unknown metric
        {**good, "metric": {"metric_id": "freezing_days"}},  # a weather metric without a period
        {**good, "metrics": [{"metric_id": "building_loss_rate"}]},  # no merged / multi-metric rules (D8)
        {**good, "conditions": ["vibes"]},
    ]
    for i, rule in enumerate(bad):
        with pytest.raises(alerts.AlertRuleError):
            alerts.load_rules(write_rules(tmp_path / f"bad{i}.json", [rule]))
    with pytest.raises(alerts.AlertRuleError, match="duplicate"):
        alerts.load_rules(write_rules(tmp_path / "dup.json", [good, good]))


def test_committed_rules_file_is_valid():
    rules = alerts.load_rules(Settings().alerts_file)
    assert {r.metric.metric_id for r in rules} == {"aggregate_building_loss_rate", "freezing_days"}


# --------------------------------------------------------------------------- API and CLI (recorded sources)


@pytest.fixture
def api(tmp_path):
    settings = Settings(db_path=tmp_path / "app.db", today_override=TODAY)  # the committed alerts.json
    with TestClient(create_app(settings, transport=fx.transport())) as client:
        yield client


def test_api_check_and_list(api):
    empty = api.get("/api/alerts").json()
    assert [r["rule"]["id"] for r in empty["rules"]] == ["building_loss_index", "freezing_days_90d"]
    assert all(r["last_status"] is None for r in empty["rules"]) and empty["events"] == []

    baseline = api.post("/api/alerts/check")
    assert baseline.status_code == 200
    assert baseline.json()["events"] == []
    assert {r["last_status"] for r in baseline.json()["rules"]} == {"baseline"}

    archived = api.delete("/api/hubs/minneapolis")
    assert archived.status_code == 200
    result = api.post("/api/alerts/check").json()
    index_events = {e["hub_id"]: e for e in result["events"] if e["rule_id"] == "building_loss_index"}
    assert set(index_events) == {"minneapolis", "detroit"}
    assert index_events["detroit"]["changes"] == ["rank"]
    assert index_events["detroit"]["metric"]["unit"] == "$ per $1M/yr"

    listed = api.get("/api/alerts", params={"limit": 10}).json()
    assert {e["id"] for e in result["events"]} <= {e["id"] for e in listed["events"]}
    index = next(r for r in listed["rules"] if r["rule"]["id"] == "building_loss_index")
    assert index["last_status"] == "ok" and len(index["hubs"]) == 7
    assert api.get("/api/alerts", params={"limit": 0}).status_code == 422


def test_api_check_after_adding_a_hub(api):
    api.post("/api/alerts/check")
    resolved = api.post("/api/hubs/resolve", json={"query": "Memphis"}).json()
    candidate = next(c for c in resolved["candidates"] if c["admin1"] == "Tennessee")
    assert api.post("/api/hubs", json={"candidate": candidate}).status_code == 201
    events = [
        e for e in api.post("/api/alerts/check").json()["events"] if e["rule_id"] == "building_loss_index"
    ]
    joined = next(e for e in events if e["hub_id"] == "memphis")
    assert joined["changes"] == ["joined"] and joined["current"]["rank"] is not None
    below = [e for e in events if e["hub_id"] != "memphis"]
    assert below and all(e["changes"] == ["rank"] for e in below)
    assert all(e["current"]["rank"] == e["previous"]["rank"] + 1 for e in below)


def test_cli_check_alerts(tmp_path, monkeypatch, capsys):
    settings = Settings(db_path=tmp_path / "app.db", today_override=TODAY)
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    real = alerts.check_once
    monkeypatch.setattr(alerts, "check_once", lambda s: real(s, transport=fx.transport()))

    assert cli.main(["check-alerts"]) == 0
    out = capsys.readouterr().out
    assert "baseline set" in out and "No new alerts." in out

    assert store.archive_hub(settings.db_path, "minneapolis")
    assert cli.main(["check-alerts"]) == 0
    out = capsys.readouterr().out
    assert "ALERT  [Building-loss index, all active hubs] Detroit, MI: rank #8 of 8 -> #7 of 7." in out

    assert cli.main(["check-alerts", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["events"] == []  # nothing changed since

    broken = write_rules(
        tmp_path / "rules.json",
        [
            {
                "id": "too_long",
                "label": "A 99-year window",
                "metric": {"metric_id": "freezing_days", "period": {"relative": "last_n_years", "n": 99}},
            }
        ],
    )
    monkeypatch.setattr(cli, "load_settings", lambda: settings.model_copy(update={"alerts_file": broken}))
    assert cli.main(["check-alerts"]) == 1  # a rule that cannot be evaluated: non-zero exit for schedulers
    assert "ERROR" in capsys.readouterr().out
