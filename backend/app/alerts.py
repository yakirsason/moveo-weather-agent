"""Deterministic alerts (D70, bonus A1): `POST /api/alerts/check` and `python -m app.cli check-alerts`.

A rule (`backend/alerts.json`) watches ONE metric over a set of hubs: the building-loss index, or one
weather metric over a rolling period. There is no merged score (D8): the rule model holds exactly one
`MetricRequest`, validated against the Metric Registry when the rules are loaded.

A check recomputes every rule through the shared loader (`app.loading`) and the engine (`build_ranking`), with
no LLM, and compares the result with the rule's last good snapshot:
- by **displayed value** (`presentation.display_text`, the rule the UI's shared formatter follows), so float
  noise below the display precision never alerts; and by rank among the rule's hubs, status (e.g. value ->
  insufficient data) and hub revision (rename, relocation, restore). Hubs joining or leaving the rule's hub
  set (added, archived, restored) are reported with the rank changes they cause; a rank alert whose own
  value did not change says why the rank moved (`rank_cause`: the hub set, other hubs, or both; D78) and
  names only the hubs that actually moved it (D82: a hub added or removed below it never does), so a
  network change never reads as a change in risk;
- **a failed source never alerts and never overwrites the last good snapshot**: the rule's check is marked
  incomplete, with the hubs and reasons, and nothing is compared (a partial set would shift ranks);
- **missing data keeps its status** (D10): insufficient data or unavailable values are statuses, never 0;
- **a weather value whose coverage changed** (observed days, or eligibility for ranking, D34) is reported
  as a coverage change, never as a change in risk;
- **the first check sets the baseline** without alerting (also after the rule's definition changes);
- **a unit change (D79)** never alerts by itself: a snapshot stored in an older unit (the building-loss index
  in %/yr) is converted to the current unit (x 10,000 to $ per $1M/yr, `metrics.UNIT_CONVERSIONS`) and
  displayed with the current rule before it is compared; a unit with no known conversion starts a new
  baseline.

Checks are single-flight per process (a check requested while one runs joins it and gets the same result),
and the comparison runs inside the store's write transaction, so two processes never alert twice.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, TypeVar

import anyio
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app import engine, loading, metrics, presentation, store
from app.config import Settings
from app.contracts import (
    AlertChange,
    AlertCheckResult,
    AlertCheckStatus,
    AlertCondition,
    AlertEvent,
    AlertHubState,
    AlertMetricView,
    AlertRankCause,
    AlertRule,
    AlertRuleStatus,
    AlertsView,
    Cell,
    CellStatus,
    Coverage,
    HubSnapshot,
    RankingContext,
    SourceErrorCode,
)
from app.hubs import HubRegistry, HubResolver, HubService, UnknownHubError, availability_probe
from app.sources import Deadline, SourceHttp, Transport
from app.sources.fema import FemaClient
from app.sources.geocoding import GeocodingClient
from app.sources.openmeteo import OpenMeteoClient

T = TypeVar("T")


class AlertRuleError(ValueError):
    """The rules file is invalid (unknown metric, wrong shape, duplicate ids). Raised at startup."""


class AlertsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str | None = None
    rules: list[AlertRule] = Field(default_factory=list)


# --------------------------------------------------------------------------- rules


def load_rules(path: Path) -> list[AlertRule]:
    """The rules of `path`, validated against the Metric Registry. A missing file means no rules."""
    if not path.is_file():
        return []
    try:
        parsed = AlertsFile.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise AlertRuleError(f"{path.name} is not a valid rules file: {exc}") from None
    seen: set[str] = set()
    rules: list[AlertRule] = []
    for rule in parsed.rules:
        if rule.id in seen:
            raise AlertRuleError(f"{path.name}: duplicate rule id {rule.id!r}")
        seen.add(rule.id)
        try:
            metrics.validate(rule.metric)
        except metrics.MetricValidationError as exc:
            raise AlertRuleError(f"{path.name}: rule {rule.id!r}: {exc}") from None
        rules.append(
            rule.model_copy(
                update={
                    "conditions": list(dict.fromkeys(rule.conditions)),
                    "hub_ids": list(dict.fromkeys(rule.hub_ids)) if rule.hub_ids is not None else None,
                }
            )
        )
    return rules


def fingerprint(rule: AlertRule) -> str:
    """What makes two snapshots comparable: the metric, the hub set and the order. A new fingerprint (the
    rule's definition changed) starts a new baseline; the label and conditions do not matter."""
    key = {
        "metric": rule.metric.model_dump(mode="json"),
        "hub_ids": sorted(rule.hub_ids) if rule.hub_ids is not None else None,
        "order": rule.order,
    }
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:16]


# --------------------------------------------------------------------------- observing one rule


@dataclass(frozen=True)
class Observation:
    """One rule recomputed now: the column, each active hub's state, and the hubs whose source failed."""

    metric: AlertMetricView
    states: dict[str, AlertHubState]
    failed: dict[str, dict[str, SourceErrorCode]]  # column source -> hub_id -> code
    hubs: list[HubSnapshot]


def rule_hubs(rule: AlertRule, registry: HubRegistry) -> list[HubSnapshot]:
    """The rule's hub set now: every active hub, or the listed hubs that are active (an archived or unknown
    listed hub is not in the set, so it is reported as having left)."""
    if rule.hub_ids is None:
        return [registry.snapshot(h.hub_id) for h in registry.list_active()]
    hubs: list[HubSnapshot] = []
    for hub_id in rule.hub_ids:
        try:
            hubs.append(registry.snapshot(hub_id))
        except UnknownHubError:
            continue
    return hubs


async def observe(rule: AlertRule, clients: loading.SourceClients, settings: Settings) -> Observation:
    """Recompute one rule: shared loader -> engine ranking -> source failures marked. No LLM.
    Raises `loading.SelectionError` / `metrics.MetricValidationError` for a rule that cannot be evaluated."""
    hubs = rule_hubs(rule, clients.registry)
    if len(hubs) > settings.max_matrix_hubs:
        raise loading.SelectionError(
            f"Too many hubs ({len(hubs)}); the maximum per result is {settings.max_matrix_hubs}."
        )
    periods = loading.resolve_weather_periods(
        [rule.metric], clients.today, max_years=settings.max_weather_years
    )
    checked = loading.Checked(hubs, periods)
    loaded = await loading.load_source_data(
        clients, hubs, [rule.metric], checked, Deadline.after(settings.run_deadline_s)
    )
    matrix = engine.build_ranking(
        metric=rule.metric,
        hubs=hubs,
        data=loaded.data,
        order=rule.order,
        limit=None,
        generated_at=datetime.now(UTC),
        sources=loaded.sources,
    )
    matrix = engine.apply_source_failures(matrix, loaded.failed)
    column = matrix.columns[0]
    rule_display = metrics.DISPLAY_RULES.get(column.unit)
    view = AlertMetricView(
        metric_id=column.metric_id,
        label=column.label,
        unit=column.unit,
        dimension=column.dimension,
        decimals=column.decimals,
        significant_digits=rule_display.significant_digits if rule_display else None,
        min_decimals=rule_display.min_decimals if rule_display else None,
        display_floor=rule_display.floor if rule_display else None,
        period=column.period,
        dataset_version=column.dataset_version,
    )
    cells: dict[str, Cell] = {e.hub_id: e.cells[column.key] for e in matrix.excluded if column.key in e.cells}
    cells.update({r.hub_id: r.cells[column.key] for r in matrix.rows})
    ranks = {r.hub_id: r.rank for r in matrix.rows}
    context = matrix.context
    ranked_of = (
        context.ranked_count
        if isinstance(context, RankingContext) and context.ranked_count is not None
        else len(ranks)
    )
    set_aside = engine.comparability(rule.metric, cells)  # D34: valued but not eligible for ranking
    states: dict[str, AlertHubState] = {}
    for hub in hubs:
        cell = cells.get(hub.hub_id) or Cell(status=CellStatus.UNAVAILABLE)
        states[hub.hub_id] = AlertHubState(
            hub_id=hub.hub_id,
            hub_name=hub.name,
            revision=hub.revision,
            cell=cell,
            display=presentation.display_text(cell.value, cell.status, column.unit, column.decimals),
            rank=ranks.get(hub.hub_id),
            ranked_of=ranked_of,
            comparable=hub.hub_id not in set_aside,
            period=column.period,
        )
    hub_ids = {h.hub_id for h in hubs}
    failed = {
        source: {h: code for h, code in by_hub.items() if h in hub_ids}
        for source, by_hub in loaded.failed.items()
        if any(h in hub_ids for h in by_hub)
    }
    return Observation(metric=view, states=states, failed=failed, hubs=hubs)


# --------------------------------------------------------------------------- comparison (pure)


def in_unit(
    previous: dict[str, AlertHubState], stored: AlertMetricView | None, metric: AlertMetricView
) -> dict[str, AlertHubState] | None:
    """[D79] The last good snapshot in the current check's unit: unchanged when the units agree; converted
    (value x factor, displayed with the current rule) for a known unit change such as %/yr -> $ per $1M/yr;
    None (start a new baseline) for a unit change with no known conversion."""
    if stored is None or stored.unit == metric.unit:
        return previous
    factor = metrics.UNIT_CONVERSIONS.get((stored.unit, metric.unit))
    if factor is None:
        return None
    converted: dict[str, AlertHubState] = {}
    for hub_id, state in previous.items():
        value = state.cell.value * factor if state.cell.value is not None else None
        cell = state.cell.model_copy(update={"value": value})
        display = presentation.display_text(value, cell.status, metric.unit, metric.decimals)
        converted[hub_id] = state.model_copy(update={"cell": cell, "display": display})
    return converted


def _coverage(state: AlertHubState) -> tuple[int, int] | None:
    cov: Coverage | None = state.cell.coverage
    return (cov.valid_days, cov.expected_days) if cov is not None else None


def changes_between(
    previous: AlertHubState | None,
    current: AlertHubState | None,
    conditions: Iterable[AlertCondition],
    *,
    weather: bool,
    eligibility_changed: bool = False,
) -> list[AlertChange]:
    """What changed for one hub between the last good snapshot and now, limited to the rule's conditions.

    - value: the displayed text changed while the status stayed the same (float noise never alerts);
    - status: e.g. value -> insufficient_data (missing data is a status, never 0);
    - rank: the rank among the rule's hubs changed; with it, hubs joining or leaving the set;
    - weather: when the hub's coverage (observed days) or ranking eligibility changed, a value or rank change
      is reported as `coverage`, not as a change in risk (D34). `eligibility_changed` (another hub became
      comparable or not) does the same for a rank that moved only because of it."""
    wanted = set(conditions)
    if previous is None or current is None:
        if AlertCondition.RANK not in wanted:
            return []
        return [AlertChange.JOINED] if previous is None else [AlertChange.LEFT]
    found: list[AlertChange] = []
    if AlertCondition.REVISION in wanted and previous.revision != current.revision:
        found.append(AlertChange.REVISION)
    same_status = previous.cell.status == current.cell.status
    if AlertCondition.STATUS in wanted and not same_status:
        found.append(AlertChange.STATUS)
    value_changed = same_status and previous.display != current.display
    rank_changed = previous.rank != current.rank
    coverage_changed = weather and (
        _coverage(previous) != _coverage(current) or previous.comparable != current.comparable
    )
    if coverage_changed:
        if (AlertCondition.VALUE in wanted and value_changed) or (
            AlertCondition.RANK in wanted and rank_changed
        ):
            found.append(AlertChange.COVERAGE)
        return found
    if AlertCondition.VALUE in wanted and value_changed:
        found.append(AlertChange.VALUE)
    if AlertCondition.RANK in wanted and rank_changed:
        found.append(AlertChange.COVERAGE if eligibility_changed else AlertChange.RANK)
    return found


def _shown(state: AlertHubState, metric: AlertMetricView) -> str:
    numeric = state.cell.status in (CellStatus.VALUE, CellStatus.ZERO)
    if numeric and metric.unit == metrics.LOSS_PER_MILLION_UNIT:  # [D79] "$1,895 per $1M/yr", "<$0.01 ..."
        return (
            f"{state.display.replace('<', '<$') if '<' in state.display else '$' + state.display} per $1M/yr"
        )
    return f"{state.display} {metric.unit}" if numeric else state.display


def _rank_text(state: AlertHubState) -> str:
    return f"#{state.rank} of {state.ranked_of}" if state.rank is not None else "not ranked"


def _cov_text(state: AlertHubState) -> str:
    cov = _coverage(state)
    if cov is None:
        return "no coverage"
    base = f"{cov[0]}/{cov[1]} days"
    return base if state.comparable else f"{base}, not comparable"


def describe(
    hub_name: str,
    changes: list[AlertChange],
    previous: AlertHubState | None,
    current: AlertHubState | None,
    metric: AlertMetricView,
) -> str:
    """Deterministic alert text (ASCII, so it prints anywhere: Task Scheduler logs, cron mail). Values are
    the displayed texts; nothing is computed here."""
    if current is not None and previous is None:
        return f"{hub_name} joined the rule's hubs: {_shown(current, metric)}, {_rank_text(current)}."
    if previous is not None and current is None:
        return (
            f"{hub_name} left the rule's hubs (archived or no longer listed); last snapshot "
            f"{_shown(previous, metric)}, {_rank_text(previous)}."
        )
    assert previous is not None and current is not None
    parts: list[str] = []
    for change in changes:
        if change == AlertChange.RANK:
            parts.append(f"rank {_rank_text(previous)} -> {_rank_text(current)}")
        elif change == AlertChange.VALUE:
            parts.append(f"{metric.label} {_shown(previous, metric)} -> {_shown(current, metric)}")
        elif change == AlertChange.STATUS:
            parts.append(f"{metric.label} {_shown(previous, metric)} -> {_shown(current, metric)}")
        elif change == AlertChange.REVISION:
            parts.append(f"hub revision {previous.revision} -> {current.revision}")
        elif change == AlertChange.COVERAGE:
            own = _cov_text(previous) != _cov_text(current)
            cause = (
                f"coverage {_cov_text(previous)} -> {_cov_text(current)}"
                if own
                else "another hub's coverage changed which hubs can be ranked"
            )
            parts.append(
                f"{cause} ({metric.label} {_shown(previous, metric)} -> {_shown(current, metric)}, rank "
                f"{_rank_text(previous)} -> {_rank_text(current)}): a change in data coverage, not in risk"
            )
    return f"{hub_name}: " + "; ".join(parts) + "."


def _strictly_above(hub_id: str, states: dict[str, AlertHubState]) -> set[str]:
    """The hubs ranked strictly above the hub in one snapshot. With competition ranks (ties share a rank, the
    next rank is skipped) the hub's rank is 1 + their number, so a hub level with it never counts."""
    own = states[hub_id].rank
    assert own is not None
    return {h for h, s in states.items() if h != hub_id and s.rank is not None and s.rank < own}


@dataclass(frozen=True)
class RankAttribution:
    """[M12j, D82] Why a hub's rank moved while its own value and status did not: the hubs that moved it, in
    the direction it moved (hub ids, ordered by rank in the snapshot that shows them above it)."""

    cause: AlertRankCause
    joined: list[str]  # a drop: hubs that joined and rank above it now
    left: list[str]  # a rise: hubs that left and ranked above it before
    crossed: list[str]  # hubs in both snapshots now above it (a drop) or no longer above it (a rise)


def rank_attribution(
    hub_id: str,
    changes: list[AlertChange],
    previous: dict[str, AlertHubState],
    current: dict[str, AlertHubState],
) -> RankAttribution | None:
    """[M12f, D78; M12j, D82] Explains a `rank` alert whose own value and status did not change; it never
    decides whether an alert is raised.

    The rank is 1 + the hubs strictly above it, so a move is exactly: joined hubs now above it (each pushes it
    down one place), left hubs that were above it (each lifts it one place), and hubs in both snapshots that
    crossed it (moved above it, or are no longer above it: a value or status change, a tie counting as not
    above). Only the causes in the direction of the move are named: a drop by joined hubs above it and hubs
    that overtook it; a rise by left hubs that were above it and hubs it is no longer below. A hub added or
    removed below it, or level with it, never explains its move. `hub_set` when only joined/left hubs explain
    it, `other_hubs` when only crossing hubs do, `mixed` when both."""
    if AlertChange.RANK not in changes or AlertChange.VALUE in changes or AlertChange.STATUS in changes:
        return None
    before, now = previous.get(hub_id), current.get(hub_id)
    if before is None or now is None or before.rank is None or now.rank is None or before.rank == now.rank:
        return None
    above_before, above_now = _strictly_above(hub_id, previous), _strictly_above(hub_id, current)
    if now.rank > before.rank:  # moved down
        network = above_now - previous.keys()
        crossed = (above_now & previous.keys()) - above_before
        by_rank = current
    else:  # moved up
        network = above_before - current.keys()
        crossed = (above_before & current.keys()) - above_now
        by_rank = previous

    def ordered(ids: set[str]) -> list[str]:
        return sorted(ids, key=lambda h: (by_rank[h].rank or 10**6, by_rank[h].hub_name))

    if network and crossed:
        cause = AlertRankCause.MIXED
    elif network:
        cause = AlertRankCause.HUB_SET
    elif crossed:
        cause = AlertRankCause.OTHER_HUBS
    else:  # cannot happen with competition ranks; never state a cause that is not supported
        return None
    drop = now.rank > before.rank
    return RankAttribution(
        cause=cause,
        joined=ordered(network) if drop else [],
        left=[] if drop else ordered(network),
        crossed=ordered(crossed),
    )


def compare_snapshots(
    rule: AlertRule,
    metric: AlertMetricView,
    previous: dict[str, AlertHubState],
    current: dict[str, AlertHubState],
    checked_at: datetime,
) -> list[AlertEvent]:
    """Alert events for every hub that changed (current rank order, then hubs that left)."""
    weather = metrics.is_weather(rule.metric.metric_id)
    # D34: a hub that became eligible for ranking, or stopped being eligible, moves the others' ranks too
    eligibility_changed = weather and any(
        previous[h].comparable != current[h].comparable for h in previous.keys() & current.keys()
    )

    def order(hub_id: str) -> tuple[int, int, str]:
        state = current.get(hub_id) or previous[hub_id]
        return (hub_id not in current, state.rank or 10**6, state.hub_name)

    def name(hub_id: str) -> str:
        return (current.get(hub_id) or previous[hub_id]).hub_name

    events: list[AlertEvent] = []
    for hub_id in sorted(previous.keys() | current.keys(), key=order):
        before, now = previous.get(hub_id), current.get(hub_id)
        changes = changes_between(
            before, now, rule.conditions, weather=weather, eligibility_changed=eligibility_changed
        )
        if not changes:
            continue
        hub_name = name(hub_id)
        why = rank_attribution(hub_id, changes, previous, current)
        events.append(
            AlertEvent(
                id=uuid.uuid4().hex,
                rule_id=rule.id,
                rule_label=rule.label,
                checked_at=checked_at,
                hub_id=hub_id,
                hub_name=hub_name,
                changes=changes,
                previous=before,
                current=now,
                metric=metric,
                message=describe(hub_name, changes, before, now, metric),
                rank_cause=why.cause if why else None,
                hubs_joined=[name(h) for h in why.joined] if why else [],
                hubs_left=[name(h) for h in why.left] if why else [],
                hubs_crossed=[name(h) for h in why.crossed] if why else None,
            )
        )
    return events


def failure_detail(observation: Observation) -> str:
    names = {h.hub_id: h.name for h in observation.hubs}
    texts: list[str] = []
    for source, by_hub in observation.failed.items():
        by_code: dict[SourceErrorCode, list[str]] = {}
        for hub_id, code in by_hub.items():
            by_code.setdefault(code, []).append(names.get(hub_id, hub_id))
        texts.extend(metrics.source_failure_message(source, code, hubs) for code, hubs in by_code.items())
    return " ".join(texts) + " Not compared; the last good snapshot is kept and no alert was raised."


# --------------------------------------------------------------------------- the checker


async def _db(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    return await anyio.to_thread.run_sync(lambda: fn(*args, **kwargs))


def _snapshot_row(rule_id: str, state: AlertHubState, checked_at: str) -> store.AlertSnapshotRow:
    return store.AlertSnapshotRow(
        rule_id=rule_id,
        hub_id=state.hub_id,
        hub_name=state.hub_name,
        revision=state.revision,
        status=state.cell.status.value,
        value=state.cell.value,
        display=state.display,
        rank=state.rank,
        ranked_of=state.ranked_of,
        comparable=state.comparable,
        state_json=state.model_dump_json(),
        checked_at=checked_at,
    )


def _event_row(event: AlertEvent) -> store.AlertEventRow:
    return store.AlertEventRow(
        id=event.id,
        rule_id=event.rule_id,
        checked_at=event.checked_at.isoformat(timespec="milliseconds"),
        hub_id=event.hub_id,
        changes=",".join(c.value for c in event.changes),
        event_json=event.model_dump_json(),
    )


def _rank_order(state: AlertHubState) -> tuple[bool, int, str]:
    return (state.rank is None, state.rank or 0, state.hub_name)


class AlertChecker:
    """Runs the rules against the sources the app already holds (same clients, cache and hub registry)."""

    def __init__(
        self,
        settings: Settings,
        rules: list[AlertRule],
        *,
        fema: FemaClient,
        weather: OpenMeteoClient | None,
        registry: HubRegistry,
    ) -> None:
        self.settings = settings
        self.rules = rules
        self._fema = fema
        self._weather = weather
        self._registry = registry
        self._inflight: asyncio.Future[AlertCheckResult] | None = None

    def _clients(self) -> loading.SourceClients:
        today = self.settings.today_override or date.today()
        return loading.SourceClients(
            fema=self._fema, weather=self._weather, registry=self._registry, today=today
        )

    async def check(self) -> AlertCheckResult:
        """Check every rule. Single-flight: a check requested while one is running joins it and receives
        the same result, so concurrent triggers never run (or alert) twice."""
        if self._inflight is None or self._inflight.done():
            self._inflight = asyncio.ensure_future(self._check_all())
        return await asyncio.shield(self._inflight)

    async def _check_all(self) -> AlertCheckResult:
        checked_at = datetime.now(UTC)
        clients = self._clients()
        events: list[AlertEvent] = []
        for rule in self.rules:  # one at a time: the rules share the source clients and their cache
            events.extend(await self._check_rule(rule, clients, checked_at))
        view = await _db(self.view, 0)
        return AlertCheckResult(checked_at=checked_at, rules=view.rules, events=events)

    async def _check_rule(
        self, rule: AlertRule, clients: loading.SourceClients, checked_at: datetime
    ) -> list[AlertEvent]:
        stamp = checked_at.isoformat(timespec="milliseconds")
        key = fingerprint(rule)
        try:
            observation = await observe(rule, clients, self.settings)
        except (loading.SelectionError, metrics.MetricValidationError) as exc:
            await _db(
                store.record_alert_failure,
                self.settings.db_path,
                rule_id=rule.id,
                fingerprint=key,
                checked_at=stamp,
                status=AlertCheckStatus.ERROR.value,
                detail=str(exc),
            )
            return []
        if observation.failed:  # a failed source never alerts and never overwrites the last good snapshot
            await _db(
                store.record_alert_failure,
                self.settings.db_path,
                rule_id=rule.id,
                fingerprint=key,
                checked_at=stamp,
                status=AlertCheckStatus.INCOMPLETE.value,
                detail=failure_detail(observation),
            )
            return []
        produced: list[AlertEvent] = []

        def compare(
            state: store.AlertRuleStateRow | None, rows: list[store.AlertSnapshotRow]
        ) -> store.AlertCheckWrite:
            produced.clear()  # what this transaction stores is exactly what the check returns
            baseline = state is None or state.last_good_at is None
            previous: dict[str, AlertHubState] | None = None
            unit_note: str | None = None
            if not baseline and state is not None:
                stored = AlertMetricView.model_validate_json(state.metric_json) if state.metric_json else None
                raw = {r.hub_id: AlertHubState.model_validate_json(r.state_json) for r in rows}
                previous = in_unit(raw, stored, observation.metric)  # [D79] unit changes never alert
                if stored is not None and stored.unit != observation.metric.unit:
                    unit_note = (
                        f"The metric's unit changed from {stored.unit} to {observation.metric.unit} "
                        "(D79): the "
                        + (
                            "last snapshot was converted before comparing."
                            if previous is not None
                            else "values are not comparable, so a new baseline was stored."
                        )
                    )
            if baseline or previous is None:
                status, detail = (
                    AlertCheckStatus.BASELINE,
                    unit_note
                    or f"Baseline stored for {len(observation.states)} hubs; later checks report changes.",
                )
            else:
                produced.extend(
                    compare_snapshots(rule, observation.metric, previous, observation.states, checked_at)
                )
                status, detail = AlertCheckStatus.OK, unit_note
            return store.AlertCheckWrite(
                status=status.value,
                detail=detail,
                metric_json=observation.metric.model_dump_json(),
                snapshots=[_snapshot_row(rule.id, s, stamp) for s in observation.states.values()],
                events=[_event_row(e) for e in produced],
            )

        await _db(
            store.record_alert_check,
            self.settings.db_path,
            rule_id=rule.id,
            fingerprint=key,
            checked_at=stamp,
            compare=compare,
        )
        return list(produced)

    def view(self, limit: int = 50) -> AlertsView:
        """Every configured rule with its last check and last good snapshot, plus the most recent alerts
        (3 statements). Synchronous: call it through a worker thread from async code."""
        states, snapshots = store.load_alert_state(self.settings.db_path)
        by_rule = {s.rule_id: s for s in states}
        hubs_by_rule: dict[str, list[AlertHubState]] = {}
        for row in snapshots:
            hubs_by_rule.setdefault(row.rule_id, []).append(AlertHubState.model_validate_json(row.state_json))
        statuses: list[AlertRuleStatus] = []
        for rule in self.rules:
            state = by_rule.get(rule.id)
            if state is None:
                statuses.append(AlertRuleStatus(rule=rule))
                continue
            current = state.fingerprint == fingerprint(rule)  # an older definition's snapshot is not shown
            statuses.append(
                AlertRuleStatus(
                    rule=rule,
                    last_checked_at=state.last_checked_at,
                    last_status=state.last_status,
                    last_detail=state.last_detail,
                    last_good_at=state.last_good_at if current else None,
                    metric=AlertMetricView.model_validate_json(state.metric_json)
                    if current and state.metric_json
                    else None,
                    hubs=sorted(hubs_by_rule.get(rule.id, []), key=_rank_order) if current else [],
                )
            )
        events = store.list_alert_events(self.settings.db_path, limit) if limit else []
        return AlertsView(
            rules=statuses, events=[AlertEvent.model_validate_json(e.event_json) for e in events]
        )


# --------------------------------------------------------------------------- CLI (Task Scheduler / cron)


def open_checker(settings: Settings, *, transport: Transport | None = None) -> AlertChecker:
    """A checker over the app's database and the same source clients the server uses (for the CLI)."""
    store.init_db(settings.db_path)
    http = SourceHttp(
        settings.db_path,
        timeout_s=settings.source_timeout_s,
        max_retries=settings.source_max_retries,
        concurrency=settings.source_concurrency,
        max_retry_wait_s=settings.source_max_retry_wait_s,
        transport=transport,
    )
    fema, weather = FemaClient(http), OpenMeteoClient(http)
    resolver = HubResolver(GeocodingClient(http), fema, availability_probe(weather, settings))
    service = HubService.open(settings.db_path, resolver)
    return AlertChecker(
        settings, load_rules(settings.alerts_file), fema=fema, weather=weather, registry=service.registry
    )


async def check_once(settings: Settings, *, transport: Transport | None = None) -> AlertCheckResult:
    return await open_checker(settings, transport=transport).check()


STATUS_WORDS = {
    AlertCheckStatus.BASELINE: "baseline set",
    AlertCheckStatus.OK: "checked",
    AlertCheckStatus.INCOMPLETE: "INCOMPLETE",
    AlertCheckStatus.ERROR: "ERROR",
}


def format_result(result: AlertCheckResult) -> list[str]:
    lines: list[str] = []
    for status in result.rules:
        word = STATUS_WORDS.get(status.last_status, "not checked") if status.last_status else "not checked"
        count = sum(1 for e in result.events if e.rule_id == status.rule.id)
        line = f"{word:<13} {status.rule.label} ({count} alert{'s' if count != 1 else ''})"
        lines.append(line)
        if status.last_status in (AlertCheckStatus.INCOMPLETE, AlertCheckStatus.ERROR) and status.last_detail:
            lines.append(f"              {status.last_detail}")
    for event in result.events:
        lines.append(f"ALERT  [{event.rule_label}] {event.message}")
    if not result.events:
        lines.append("No new alerts.")
    return lines
