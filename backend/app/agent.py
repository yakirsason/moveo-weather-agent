"""Pydantic AI integration. This is the ONLY module that imports `pydantic_ai` (A1 boundary).

- Production analyst agent (M1): tools `get_hubs`, `rank_hubs`; dynamic instructions with an evidence index;
  output validator (conversation-scoped evidence); `Hooks` capability writing run_events (C3); limits (A6).
- Gemini model construction (D22) and the M0 compatibility check (fixture tools).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar

import anyio
import pydantic_ai
from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry, RunContext, UsageLimits, capture_run_messages
from pydantic_ai.capabilities import Hooks
from pydantic_ai.exceptions import (
    ModelAPIError,
    RunTimedOut,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.models.google import GoogleModel, GoogleModelSettings
from pydantic_ai.providers.google import GoogleProvider

from app import engine, metrics, store
from app.config import Settings
from app.contracts import (
    AgentAnswer,
    ErrorCode,
    EventKind,
    EventStatus,
    GroupBy,
    HubId,
    HubSelector,
    HubSnapshot,
    Matrix,
    MetricInfo,
    MetricRequest,
    Region,
    RunError,
    RunStatus,
    SourceRef,
)
from app.hubs import HubRegistry, UnknownHubError
from app.sources import SourceError
from app.sources.fema import FEMA_EXPECTED_VERSION, FemaClient

T = TypeVar("T")


class MissingApiKeyError(RuntimeError):
    """Raised when a live Gemini model is requested without GOOGLE_API_KEY."""


def build_model(settings: Settings) -> Model:
    """Build the single configured provider model. Only `google:` model ids are supported (D22)."""
    if not settings.model_id.startswith("google:"):
        raise ValueError(
            f"Unsupported MODEL_ID {settings.model_id!r}: Gemini ('google:...') is the only provider"
        )
    if not settings.api_key_configured:
        raise MissingApiKeyError("GOOGLE_API_KEY is not set (copy backend/.env.example to backend/.env)")
    provider = GoogleProvider(api_key=settings.google_api_key.get_secret_value())  # type: ignore[union-attr]
    return GoogleModel(settings.model_id.removeprefix("google:"), provider=provider)


def build_model_settings(settings: Settings) -> GoogleModelSettings:
    """Explicit SDK retries (the Google SDK default is 0) and optional thinking level."""
    model_settings = GoogleModelSettings(max_retries=settings.model_max_retries)
    if settings.thinking_level:
        model_settings["google_thinking_config"] = {"thinking_level": settings.thinking_level}
    return model_settings


# =========================================================================== production analyst agent


@dataclass
class Deps:
    settings: Settings
    db_path: Path
    registry: HubRegistry
    fema: FemaClient
    conversation_id: str
    run_id: str
    today: date
    request_started: tuple[str, float] | None = None  # set by the before_model_request hook


async def _db(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    return await anyio.to_thread.run_sync(lambda: fn(*args, **kwargs))


def _now() -> tuple[str, float]:
    return store.now_iso(), time.perf_counter()


def _elapsed_ms(t0: float) -> int:
    return round((time.perf_counter() - t0) * 1000)


def _request_key(tool: str, payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps({"tool": tool, **payload}, sort_keys=True, default=str).encode()
    ).hexdigest()


def _for_model(matrix: Matrix, cap: int, warnings: list[str] | None = None) -> dict[str, Any]:
    """Compact form sent to the model: no snapshots or source metadata; rows capped.
    The full matrix is stored as evidence."""
    data = matrix.model_dump(mode="json", exclude={"hub_snapshots", "sources", "generated_at"})
    if len(data["rows"]) > cap:
        data["rows_truncated"] = len(data["rows"]) - cap
        data["rows"] = data["rows"][:cap]
    if warnings:
        data["warnings"] = warnings
    return data


SYSTEM_RULES = """\
You are the AI Weather Risk Analyst for a US logistics company's distribution network.
Numbers and evidence:
- Get every number from the tools. Never invent, estimate or recalculate numbers (no sums, ratios or shares
  of your own); numbers in your text must come from tool results you cite in evidence_ids.
- State a rank or position ("3rd of 8", "highest") only when a tool reported it: rank_hubs ranks,
  analyze_hub index_rank / hazard_ranks, compare_hubs context.highest. Otherwise call rank_hubs first.
- Show results with components that reference evidence ids (e.g. a table of E1).
  Do not repeat full tables in text.
- To change only how earlier results are shown, reference the existing evidence id
  instead of calling tools again.
- Use only hub ids from the hub list. If the user names a hub that is not registered, say so (it can be added
  through hub management); never substitute another hub and give no numbers for it.
Two dimensions, never merged into one score:
- Physical Asset Risk: FEMA building loss rates and the building-loss index (% of county building value per
  year); expected annual loss and exposure in USD scale with county size.
- Disruption Exposure: FEMA hazard_frequency per hazard (each in its own unit and record period) and, where
  available, historical weather metrics.
- Choose the metric that fits the question (damage, loss, investment -> building loss; disruption, how often
  -> frequency or weather), name the metric and dimension you used, and say so when the dimensions disagree.
- Never sum or average frequencies across hazards; compare a frequency only within one hazard.
Interpreting FEMA values (keep these four things apart):
- Loss rates and the index (%/yr) are normalised: damage relative to each county's own building value. They
  compare how hard a hazard hits each county; they do not say how much loss or exposure a hub holds.
- Expected annual loss (USD/yr) and exposure (USD) are county-wide building amounts that grow with county
  size; they are not the company's assets.
- The company's own operational or financial exposure (facilities, inventory, revenue, criticality) is not in
  the data. Never infer network-wide or company exposure, concentration or shares of loss from rates
  (e.g. not "these two hubs hold virtually all of the network's hurricane exposure").
- FEMA NRI values are release-based long-term estimates (v1.20): never present them as statistics for a
  particular year, and never pass a period or group_by for them.
- Do not use or cite FEMA composite risk scores, risk ratings or national percentiles; they are not part of
  this product.
Premise checks:
- When a question assumes something (e.g. that a hub's risk is high, or that one hub is worse than another),
  check it with evidence first (analyze_hub gives ranks among all active hubs). If the evidence does not
  support it, say so plainly in premise_check, then explain what the data does show (e.g. the hazards where
  the hub does rank high). Describe very close values as near-ties.
Recommendations (where to invest, what to prioritise, what to do):
- Name the hubs that deserve a resilience assessment first and why: index rank, dominant hazard and its
  share, and disruption indicators where available.
- Name the hazard drivers and give general mitigation and preparedness considerations per driver, labelled as
  general guidance, not site-specific engineering advice.
- List the facility-specific information needed before investing: site elevation and floodplain position,
  construction and roof type, backup power, drainage, past incidents, operational criticality.
- Never give costs, budgets or budget splits, returns or ROI, shutdown or disruption probabilities, or delay
  estimates. The building-loss index is not a probability of disruption or shutdown and not the company's
  financial loss.
- At most one extra relevant check beyond what was asked (proactive insight).
Answer length adapts to the question: a few sentences for a simple lookup; structured analysis (drivers,
comparison, caveats, next steps) for complex or multi-step investigations. Mention only the limitations that
apply to the evidence used, and keep FEMA 'Not Applicable' (hazard not modelled; 0 only inside aggregates)
distinct from missing data (unavailable or 'Insufficient Data', never 0)."""


def _selected_hubs(deps: Deps, selector: HubSelector | None) -> list[HubSnapshot]:
    try:
        if selector and selector.hub_ids:
            hubs = [deps.registry.get(h) for h in dict.fromkeys(selector.hub_ids)]
            if selector.region:
                hubs = [h for h in hubs if h.census_region == selector.region]
        else:
            hubs = deps.registry.list_active(selector.region if selector else None)
    except UnknownHubError as exc:
        known = ", ".join(h.hub_id for h in deps.registry.list_active())
        raise ModelRetry(f"Unknown hub id {exc.args[0]!r}. Registered hubs: {known}.") from None
    if not hubs:
        raise ModelRetry("The hub selection is empty; choose hub_ids or a region that has hubs.")
    if len(hubs) > deps.settings.max_matrix_hubs:
        raise ModelRetry(
            f"Too many hubs ({len(hubs)}); the maximum per result is {deps.settings.max_matrix_hubs}."
        )
    return [deps.registry.snapshot(h.hub_id) for h in hubs]


def _check_selection(
    deps: Deps, selector: HubSelector | None, requests: list[MetricRequest]
) -> list[HubSnapshot]:
    """Validate metric requests and filter metrics against the registry, then resolve the hubs. Raises
    `MetricValidationError` / `ModelRetry` with a corrective message."""
    filters = (selector.filters if selector else None) or []
    for request in [*requests, *(f.metric for f in filters)]:
        metrics.validate(request)
    keys = {metrics.column_key(r) for r in [*requests, *(f.metric for f in filters)]}
    if len(keys) > deps.settings.max_metric_columns:
        raise ModelRetry(
            f"Too many metric columns ({len(keys)}, including filters); the maximum per result is "
            f"{deps.settings.max_metric_columns}. Split the request."
        )
    return _selected_hubs(deps, selector)


def _check_group_by(requests: list[MetricRequest], group_by: GroupBy | None) -> None:
    if group_by is None:
        return
    release_based = sorted({r.metric_id for r in requests if metrics.REGISTRY[r.metric_id].release_based})
    if release_based:
        raise ModelRetry(
            f"group_by is not available for {', '.join(release_based)}: FEMA NRI metrics are release-based "
            "long-term estimates without a time dimension. Remove group_by (compare FEMA metrics without it)."
        )
    raise ModelRetry("group_by is not available for these metrics.")  # M3: grouping of weather metrics


async def _guarded(deps: Deps, name: str, args: dict[str, Any], check: Callable[[], T]) -> T:
    """Run argument validation; a rejection is recorded as a tool_call event and returned to the model as a
    corrective ModelRetry (one retry per tool, A6)."""
    try:
        return check()
    except (metrics.MetricValidationError, ModelRetry) as exc:
        await _record(
            deps,
            EventKind.TOOL_CALL,
            EventStatus.REJECTED,
            name=name,
            payload_json=json.dumps(args, default=str),
            error=str(exc),
        )
        raise ModelRetry(str(exc)) from None


async def _load_source_data(
    deps: Deps, hubs: list[HubSnapshot], requests: list[MetricRequest]
) -> tuple[engine.SourceData, list[SourceRef], list[str]]:
    """Fetch what the requested metrics need, per source, in one consolidated request each. A source outage
    becomes `unavailable` cells plus a warning, never invented values. M3 adds the weather branch."""
    needed = {metrics.REGISTRY[r.metric_id].source for r in requests}
    sources: list[SourceRef] = []
    warnings: list[str] = []
    fema: dict = {}
    if metrics.FEMA_SOURCE in needed:
        try:
            fema, source = await deps.fema.counties(h.county_fips for h in hubs)
            sources.append(source)
            missing = [h.hub_id for h in hubs if h.county_fips not in fema]
            if missing:
                warnings.append(f"FEMA NRI returned no record for: {', '.join(missing)}")
        except SourceError as exc:  # whole-source outage: every FEMA cell becomes unavailable
            warnings.append(f"FEMA NRI is unavailable: {exc}")
    return engine.SourceData(fema=fema), sources, warnings


def _hub_keys(hubs: list[HubSnapshot]) -> list[tuple[str, int]]:
    return [(h.hub_id, h.revision) for h in hubs]


async def _run_tool(
    deps: Deps,
    name: str,
    args: dict[str, Any],
    request_payload: dict[str, Any],
    compute: Callable[[], Any],
) -> dict[str, Any]:
    """Shared wrapper: reuse identical evidence, otherwise compute, store immutable evidence and record the
    tool_call event. Rejections and errors are recorded and re-raised."""
    started, t0 = _now()
    args_json = json.dumps(args, default=str)
    key = _request_key(name, request_payload)
    try:
        reused = await _db(store.find_reusable, deps.db_path, deps.conversation_id, key)
        if reused is not None:
            evidence_id, result_json = reused
            await _db(
                store.add_event,
                deps.db_path,
                run_id=deps.run_id,
                conversation_id=deps.conversation_id,
                kind=EventKind.TOOL_CALL.value,
                status=EventStatus.REUSED.value,
                name=name,
                started_at=started,
                duration_ms=_elapsed_ms(t0),
                payload_json=json.dumps({"args": args, "evidence_id": evidence_id}),
            )
            return _for_model(Matrix.model_validate_json(result_json), deps.settings.model_rows_cap)
        matrix, warnings = await compute()
        if len(matrix.columns) > deps.settings.max_metric_columns:
            raise ModelRetry(
                f"Too many metric columns ({len(matrix.columns)}); the maximum per result is "
                f"{deps.settings.max_metric_columns}."
            )
        evidence_id = await _db(
            store.add_evidence,
            deps.db_path,
            run_id=deps.run_id,
            conversation_id=deps.conversation_id,
            name=name,
            started_at=started,
            duration_ms=_elapsed_ms(t0),
            payload_json=json.dumps({"args": args, "warnings": warnings}),
            request_key=key,
            summary=engine.summarize(matrix),
            result_json_for=lambda eid: matrix.model_copy(update={"evidence_id": eid}).model_dump_json(),
        )
        stored = matrix.model_copy(update={"evidence_id": evidence_id})
        return _for_model(stored, deps.settings.model_rows_cap, warnings)
    except ModelRetry as exc:
        await _db(
            store.add_event,
            deps.db_path,
            run_id=deps.run_id,
            conversation_id=deps.conversation_id,
            kind=EventKind.TOOL_CALL.value,
            status=EventStatus.REJECTED.value,
            name=name,
            started_at=started,
            duration_ms=_elapsed_ms(t0),
            payload_json=args_json,
            error=str(exc),
        )
        raise
    except Exception as exc:
        await _db(
            store.add_event,
            deps.db_path,
            run_id=deps.run_id,
            conversation_id=deps.conversation_id,
            kind=EventKind.TOOL_CALL.value,
            status=EventStatus.ERROR.value,
            name=name,
            started_at=started,
            duration_ms=_elapsed_ms(t0),
            payload_json=args_json,
            error=f"{type(exc).__name__}: {exc}",
        )
        raise


async def _record(deps: Deps, kind: EventKind, status: EventStatus, **kw: Any) -> None:
    kw.setdefault("started_at", store.now_iso())
    await _db(
        store.add_event,
        deps.db_path,
        run_id=deps.run_id,
        conversation_id=deps.conversation_id,
        kind=kind.value,
        status=status.value,
        **kw,
    )


async def _answer_problem(
    deps: Deps, output: AgentAnswer, ids: list[str], found: dict[str, str]
) -> str | None:
    unknown = [i for i in ids if i not in found]
    if unknown:
        index = await _db(store.evidence_index, deps.db_path, deps.conversation_id)
        available = ", ".join(eid for eid, _ in index) or "none"
        return f"Unknown evidence ids {unknown}. Evidence available in this conversation: {available}."
    for component in output.components:
        matrix = Matrix.model_validate_json(found[component.evidence_id])
        keys = {c.key for c in matrix.columns}
        bad_cols = [c for c in component.columns or [] if c not in keys]
        if component.sort and component.sort.column not in keys:
            bad_cols.append(component.sort.column)
        if bad_cols:
            return f"Unknown column keys {bad_cols} for {component.evidence_id}; valid: {sorted(keys)}."
        row_ids = {r.hub_id for r in matrix.rows} | {e.hub_id for e in matrix.excluded}
        bad_hubs = [h for h in component.hub_ids or [] if h not in row_ids]
        if bad_hubs:
            return f"Hubs {bad_hubs} are not in {component.evidence_id}."
    return None


def _trace_hooks() -> Hooks:
    """C3: run_events for model requests, tool-argument rejections, output repairs, fallbacks and run errors.
    Tool calls are recorded by the tool wrapper. Error hooks re-raise so normal handling continues."""

    async def event(ctx: RunContext[Deps], kind: EventKind, status: EventStatus, **kw: Any) -> None:
        await _db(
            store.add_event,
            ctx.deps.db_path,
            run_id=ctx.deps.run_id,
            conversation_id=ctx.deps.conversation_id,
            kind=kind.value,
            status=status.value,
            **kw,
        )

    async def before_model_request(ctx: RunContext[Deps], request_context: Any) -> Any:
        ctx.deps.request_started = _now()
        return request_context

    async def after_model_request(
        ctx: RunContext[Deps], *, request_context: Any, response: ModelResponse
    ) -> Any:
        started, t0 = ctx.deps.request_started or _now()
        tool_calls = [p.tool_name for p in response.parts if isinstance(p, ToolCallPart)]
        payload = {
            "model": response.model_name,
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
            "tool_calls": tool_calls,
        }
        await event(
            ctx,
            EventKind.MODEL_REQUEST,
            EventStatus.OK,
            name=response.model_name,
            started_at=started,
            duration_ms=_elapsed_ms(t0),
            payload_json=json.dumps(payload),
        )
        for attempt in response.failed_attempts or []:
            await event(
                ctx, EventKind.FALLBACK, EventStatus.ERROR, name=response.model_name, error=str(attempt)[:500]
            )
        return response

    async def model_request_error(ctx: RunContext[Deps], *, request_context: Any, error: Exception) -> Any:
        started, t0 = ctx.deps.request_started or _now()
        await event(
            ctx,
            EventKind.MODEL_REQUEST,
            EventStatus.ERROR,
            started_at=started,
            duration_ms=_elapsed_ms(t0),
            error=f"{type(error).__name__}: {error}"[:500],
        )
        raise error

    async def tool_validate_error(
        ctx: RunContext[Deps], *, call: ToolCallPart, tool_def: Any, args: Any, error: Exception
    ) -> Any:
        await event(
            ctx,
            EventKind.TOOL_VALIDATION,
            EventStatus.REJECTED,
            name=call.tool_name,
            started_at=store.now_iso(),
            payload_json=json.dumps(args, default=str)[:2000],
            error=str(error)[:500],
        )
        raise error

    async def output_validate_error(
        ctx: RunContext[Deps], *, output_context: Any, output: Any, error: Exception
    ) -> Any:
        await event(
            ctx,
            EventKind.OUTPUT_REPAIR,
            EventStatus.REJECTED,
            started_at=store.now_iso(),
            error=str(error)[:500],
        )
        raise error

    async def run_error(ctx: RunContext[Deps], *, error: BaseException) -> Any:
        await event(
            ctx,
            EventKind.RUN_ERROR,
            EventStatus.ERROR,
            started_at=store.now_iso(),
            error=f"{type(error).__name__}: {error}"[:500],
        )
        raise error

    return Hooks(
        before_model_request=before_model_request,
        after_model_request=after_model_request,
        model_request_error=model_request_error,
        tool_validate_error=tool_validate_error,
        output_validate_error=output_validate_error,
        run_error=run_error,
    )


def build_analyst_agent() -> Agent[Deps, AgentAnswer]:
    agent: Agent[Deps, AgentAnswer] = Agent(
        deps_type=Deps,
        output_type=AgentAnswer,
        instructions=SYSTEM_RULES,
        retries={"tools": 1, "output": 1},
        capabilities=[_trace_hooks()],
    )

    @agent.instructions
    async def dynamic_context(ctx: RunContext[Deps]) -> str:
        hubs = "\n".join(
            f"- {h.hub_id}: {h.name} ({h.county_name}, {h.state}; {h.census_region})"
            for h in ctx.deps.registry.list_active()
        )
        index = await _db(store.evidence_index, ctx.deps.db_path, ctx.deps.conversation_id)
        evidence = "\n".join(f"- {eid}: {summary}" for eid, summary in index) or "- none yet"
        return (
            f"Today's date: {ctx.deps.today.isoformat()}.\n"
            f"Active distribution hubs:\n{hubs}\n"
            f"Metric catalog:\n{metrics.catalog_text()}\n"
            f"Evidence available in this conversation:\n{evidence}"
        )

    @agent.tool
    async def get_hubs(ctx: RunContext[Deps], region: Region | None = None) -> dict[str, Any]:
        """List the active distribution hubs, optionally filtered by US Census region.

        Args:
            region: Optional Census region filter.
        """
        deps = ctx.deps
        snapshots = [deps.registry.snapshot(h.hub_id) for h in deps.registry.list_active(region)]

        async def compute() -> tuple[Matrix, list[str]]:
            return engine.build_hub_list(hubs=snapshots, region=region, generated_at=datetime.now(UTC)), []

        payload = {"region": region, "hubs": [(h.hub_id, h.revision) for h in snapshots]}
        return await _run_tool(deps, "get_hubs", {"region": region}, payload, compute)

    @agent.tool
    async def get_metrics(ctx: RunContext[Deps], metric_ids: list[str] | None = None) -> list[MetricInfo]:
        """Describe metrics from the Metric Registry: dimension, unit (per hazard for hazard_frequency),
        parameters, whether the metric is release-based, and its limitations. Returns no data values.

        Args:
            metric_ids: Metric ids to describe; omit for all metrics.
        """
        deps = ctx.deps
        started, t0 = _now()
        args = {"metric_ids": metric_ids}

        def check() -> list[str]:
            unknown = [m for m in metric_ids or [] if m not in metrics.REGISTRY]
            if unknown:
                raise ModelRetry(
                    f"Unknown metric ids {unknown}. Available: {', '.join(sorted(metrics.REGISTRY))}."
                )
            return list(dict.fromkeys(metric_ids or metrics.REGISTRY))

        ids = await _guarded(deps, "get_metrics", args, check)
        infos = [metrics.describe(m) for m in ids]
        await _record(
            deps,
            EventKind.TOOL_CALL,
            EventStatus.OK,
            name="get_metrics",
            started_at=started,
            duration_ms=_elapsed_ms(t0),
            payload_json=json.dumps(args),
        )
        return infos

    @agent.tool
    async def rank_hubs(
        ctx: RunContext[Deps],
        metric: MetricRequest,
        hubs: HubSelector | None = None,
        order: Literal["desc", "asc"] = "desc",
        limit: Annotated[int | None, Field(ge=1)] = None,
    ) -> dict[str, Any]:
        """Rank distribution hubs by one metric (deterministic, equal values share a rank). Hubs removed by
        `hubs.filters` or without a comparable value are listed in `excluded` with the reason.

        Args:
            metric: The metric to rank by (see the metric catalog).
            hubs: Optional hub selection (specific hubs, a Census region, numeric filters); default all hubs.
            order: 'desc' for highest first (default) or 'asc'.
            limit: Optional number of top hubs to return (top-N after filtering).
        """
        deps = ctx.deps
        args = {
            "metric": metric.model_dump(mode="json"),
            "hubs": hubs.model_dump(mode="json") if hubs else None,
            "order": order,
            "limit": limit,
        }
        selected = await _guarded(deps, "rank_hubs", args, lambda: _check_selection(deps, hubs, [metric]))
        filters = (hubs.filters if hubs else None) or []

        async def compute() -> tuple[Matrix, list[str]]:
            data, sources, warnings = await _load_source_data(
                deps, selected, [metric, *(f.metric for f in filters)]
            )
            matrix = engine.build_ranking(
                metric=metric,
                hubs=selected,
                data=data,
                order=order,
                limit=limit,
                generated_at=datetime.now(UTC),
                sources=sources,
                filters=filters,
            )
            return matrix, warnings

        payload = {**args, "hub_revisions": _hub_keys(selected), "dataset": FEMA_EXPECTED_VERSION}
        return await _run_tool(deps, "rank_hubs", args, payload, compute)

    @agent.tool
    async def compare_hubs(
        ctx: RunContext[Deps],
        hubs: HubSelector,
        metrics: Annotated[list[MetricRequest], Field(min_length=1, max_length=6)],
        group_by: GroupBy | None = None,
    ) -> dict[str, Any]:
        """Compare hubs side by side on 1-6 metrics (e.g. several hazards for two hubs). `context.highest`
        names the hub with the highest value per column. Hubs removed by `hubs.filters` are listed in
        `excluded` with the reason.

        Args:
            hubs: Hub selection (specific hubs, a Census region, numeric filters).
            metrics: The metrics to show as columns (see the metric catalog).
            group_by: Only for metrics with a period (weather); FEMA NRI metrics take no grouping.
        """
        deps = ctx.deps
        requested = metrics  # the parameter name is part of the tool schema; it shadows the module here
        args = {
            "hubs": hubs.model_dump(mode="json"),
            "metrics": [m.model_dump(mode="json") for m in requested],
            "group_by": group_by,
        }

        def check() -> list[HubSnapshot]:
            selected = _check_selection(deps, hubs, requested)
            _check_group_by(requested, group_by)
            return selected

        selected = await _guarded(deps, "compare_hubs", args, check)
        filters = hubs.filters or []

        async def compute() -> tuple[Matrix, list[str]]:
            data, sources, warnings = await _load_source_data(
                deps, selected, [*requested, *(f.metric for f in filters)]
            )
            matrix = engine.build_comparison(
                metric_requests=requested,
                hubs=selected,
                data=data,
                generated_at=datetime.now(UTC),
                sources=sources,
                filters=filters,
            )
            return matrix, warnings

        payload = {**args, "hub_revisions": _hub_keys(selected), "dataset": FEMA_EXPECTED_VERSION}
        return await _run_tool(deps, "compare_hubs", args, payload, compute)

    @agent.tool
    async def analyze_hub(ctx: RunContext[Deps], hub_id: HubId) -> dict[str, Any]:
        """Explain one hub's FEMA profile: rows = its 10 hazards (loss rate and expected annual loss, largest
        first); context = building-loss index and its rank among all active hubs, dominant hazard and shares,
        category totals, and each hazard's loss-rate rank among all active hubs.

        Args:
            hub_id: A registered hub id.
        """
        deps = ctx.deps
        args = {"hub_id": hub_id}

        def check() -> tuple[HubSnapshot, list[HubSnapshot]]:
            try:
                hub = deps.registry.snapshot(hub_id)
            except UnknownHubError:
                known = ", ".join(h.hub_id for h in deps.registry.list_active())
                raise ModelRetry(f"Unknown hub id {hub_id!r}. Registered hubs: {known}.") from None
            peers = [deps.registry.snapshot(h.hub_id) for h in deps.registry.list_active()]
            if len(peers) > deps.settings.max_matrix_hubs:
                raise ModelRetry(
                    f"Too many hubs ({len(peers)}) to rank against; the maximum is "
                    f"{deps.settings.max_matrix_hubs}."
                )
            return hub, peers

        hub, peers = await _guarded(deps, "analyze_hub", args, check)
        everyone = peers if any(p.hub_id == hub.hub_id for p in peers) else [*peers, hub]

        async def compute() -> tuple[Matrix, list[str]]:
            data, sources, warnings = await _load_source_data(
                deps, everyone, [MetricRequest(metric_id="aggregate_building_loss_rate")]
            )
            matrix = engine.build_hub_breakdown(
                hub=hub, peers=peers, data=data, generated_at=datetime.now(UTC), sources=sources
            )
            return matrix, warnings

        payload = {**args, "hub_revisions": _hub_keys(everyone), "dataset": FEMA_EXPECTED_VERSION}
        return await _run_tool(deps, "analyze_hub", args, payload, compute)

    @agent.output_validator
    async def validate_answer(ctx: RunContext[Deps], output: AgentAnswer) -> AgentAnswer:
        """Evidence ids must exist in THIS conversation and be successful results;
        components must fit them."""
        ids = list(dict.fromkeys([*output.evidence_ids, *(c.evidence_id for c in output.components)]))
        found = await _db(store.get_evidence, ctx.deps.db_path, ctx.deps.conversation_id, ids)
        problem = await _answer_problem(ctx.deps, output, ids, found)
        if problem:
            await _record(ctx.deps, EventKind.OUTPUT_REPAIR, EventStatus.REJECTED, error=problem)
            raise ModelRetry(problem)
        return output.model_copy(update={"evidence_ids": ids})

    return agent


_ANALYST: Agent[Deps, AgentAnswer] | None = None


def analyst_agent() -> Agent[Deps, AgentAnswer]:
    global _ANALYST
    if _ANALYST is None:
        _ANALYST = build_analyst_agent()
    return _ANALYST


def _load_history(db_path: Path, conversation_id: str) -> list[ModelMessage]:
    messages: list[ModelMessage] = []
    for raw in store.load_history(db_path, conversation_id):
        messages.extend(ModelMessagesTypeAdapter.validate_json(raw))
    return messages


async def run_question(
    *,
    conversation_id: str,
    text: str,
    settings: Settings,
    db_path: Path,
    registry: HubRegistry,
    fema: FemaClient,
    model: Model | None = None,
    today: date | None = None,
) -> str:
    """Run one user question end to end; everything (answer, messages, usage, events, errors) is persisted.
    Returns the run id; presentation builds the RunView from the store."""
    run_id, _ = await _db(store.start_run, db_path, conversation_id, text)
    deps = Deps(
        settings=settings,
        db_path=db_path,
        registry=registry,
        fema=fema,
        conversation_id=conversation_id,
        run_id=run_id,
        today=today or settings.today_override or date.today(),
    )
    history = await _db(_load_history, db_path, conversation_id)
    status, answer_json, error, usage_json, model_id = RunStatus.FAILED, None, None, None, settings.model_id
    new_messages: list[ModelMessage] = []
    try:
        live = model is None
        model_obj = model or build_model(settings)
        model_id = settings.model_id if live else str(getattr(model_obj, "model_name", "test"))
        with capture_run_messages() as captured:
            try:
                result = await analyst_agent().run(
                    text,
                    deps=deps,
                    model=model_obj,
                    message_history=history or None,
                    model_settings=build_model_settings(settings) if live else None,
                    usage_limits=UsageLimits(
                        request_limit=settings.request_limit, tool_calls_limit=settings.tool_calls_limit
                    ),
                    timeout=settings.run_deadline_s,
                )
                status, answer_json = RunStatus.COMPLETE, result.output.model_dump_json()
                new_messages = result.new_messages()
                usage = result.usage
                usage_json = json.dumps(
                    {
                        "model_id": model_id,
                        "requests": usage.requests,
                        "input_tokens": usage.input_tokens,
                        "output_tokens": usage.output_tokens,
                        "cost_usd": float(usage.cost) if usage.cost is not None else None,
                    }
                )
            except RunTimedOut as exc:
                new_messages = exc.all_messages()[len(history) :]
                error = RunError(
                    code=ErrorCode.DEADLINE, message="The analysis exceeded its time limit.", retryable=True
                )
            except UsageLimitExceeded as exc:
                new_messages = captured[len(history) :]
                error = RunError(
                    code=ErrorCode.LIMIT, message=f"Execution limit reached: {exc}", retryable=False
                )
            except ModelAPIError as exc:
                new_messages = captured[len(history) :]
                error = RunError(
                    code=ErrorCode.PROVIDER, message=f"The model provider failed: {exc}"[:500], retryable=True
                )
            except UnexpectedModelBehavior as exc:
                new_messages = captured[len(history) :]
                error = RunError(
                    code=ErrorCode.OUTPUT_INVALID,
                    message=f"Invalid model output: {exc}"[:500],
                    retryable=True,
                )
    except MissingApiKeyError as exc:
        error = RunError(code=ErrorCode.PROVIDER, message=str(exc), retryable=False)
        await _db(
            store.add_event,
            db_path,
            run_id=run_id,
            conversation_id=conversation_id,
            kind=EventKind.RUN_ERROR.value,
            status=EventStatus.ERROR.value,
            started_at=store.now_iso(),
            error=str(exc),
        )
    except Exception as exc:  # never leave a run in 'running'
        error = RunError(
            code=ErrorCode.INTERNAL, message=f"{type(exc).__name__}: {exc}"[:500], retryable=False
        )
    if error is not None:
        evidence = await _db(store.run_evidence_ids, db_path, run_id)
        status = RunStatus.PARTIAL if evidence else RunStatus.FAILED
    await _db(
        store.finish_run,
        db_path,
        run_id,
        status=status.value,
        answer_json=answer_json,
        model_messages_json=ModelMessagesTypeAdapter.dump_json(new_messages).decode()
        if new_messages
        else None,
        model_id=model_id,
        usage_json=usage_json,
        error_json=error.model_dump_json() if error else None,
    )
    return run_id


# =========================================================================== M0 compatibility check

HubIdFixture = Literal[
    "houston", "miami", "st_louis", "denver", "dallas", "chicago", "minneapolis", "detroit"
]

# Phase 1 values, used ONLY as deterministic fixtures for the compatibility check.
FIXTURE_RANKING: list[dict[str, Any]] = [
    {"rank": 1, "hub_id": "houston", "value": 0.1895},
    {"rank": 2, "hub_id": "miami", "value": 0.1637},
    {"rank": 3, "hub_id": "st_louis", "value": 0.1419},
    {"rank": 4, "hub_id": "denver", "value": 0.1355},
    {"rank": 5, "hub_id": "dallas", "value": 0.1226},
    {"rank": 6, "hub_id": "chicago", "value": 0.1219},
    {"rank": 7, "hub_id": "minneapolis", "value": 0.0894},
    {"rank": 8, "hub_id": "detroit", "value": 0.0749},
]
FIXTURE_SNOW_DAYS_2025: dict[str, int] = {
    "chicago": 45,
    "minneapolis": 52,
    "detroit": 48,
    "st_louis": 19,
    "denver": 34,
    "dallas": 2,
    "houston": 2,
    "miami": 0,
}

COMPAT_INSTRUCTIONS = (
    "You are a compatibility test for a logistics weather-risk analyst. Always use the tools to get data; "
    "never invent numbers. Independent lookups may be requested in parallel. In the final answer, keep the "
    "text short and list in evidence_ids every evidence_id returned by the tools you relied on."
)


class CompatAnswer(BaseModel):
    """Structured final output used by the compatibility check."""

    answer: str = Field(description="Short plain-language answer")
    evidence_ids: list[str] = Field(description="evidence_id values of the tool results the answer relies on")


@dataclass
class CompatDeps:
    calls: list[str] = field(default_factory=list)


def build_compat_agent(
    model: Model, model_settings: GoogleModelSettings | None
) -> Agent[CompatDeps, CompatAnswer]:
    agent: Agent[CompatDeps, CompatAnswer] = Agent(
        model,
        deps_type=CompatDeps,
        output_type=CompatAnswer,
        instructions=COMPAT_INSTRUCTIONS,
        retries={"tools": 1, "output": 1},
        model_settings=model_settings,
    )

    @agent.tool
    def rank_hubs(
        ctx: RunContext[CompatDeps], metric: Literal["aggregate_building_loss_rate"], limit: int | None = None
    ) -> dict:
        """Rank all distribution hubs by a metric, highest first.

        Args:
            metric: The metric to rank by.
            limit: Optional number of top hubs to return.
        """
        ctx.deps.calls.append("rank_hubs")
        rows = FIXTURE_RANKING[:limit] if limit else FIXTURE_RANKING
        return {
            "evidence_id": "E1",
            "metric": metric,
            "unit": "% of county building value per year",
            "rows": rows,
        }

    @agent.tool
    def snowfall_days(ctx: RunContext[CompatDeps], hub_id: HubIdFixture, year: int) -> dict:
        """Number of days with modelled snowfall > 0 at one hub in one calendar year.

        Args:
            hub_id: Hub identifier.
            year: Calendar year.
        """
        if year != 2025:
            raise ModelRetry("Fixture data covers only the year 2025.")
        ctx.deps.calls.append(f"snowfall_days:{hub_id}")
        days = FIXTURE_SNOW_DAYS_2025[hub_id]
        return {
            "evidence_id": f"S-{hub_id}-{year}",
            "hub_id": hub_id,
            "year": year,
            "snow_days": days,
            "valid_days": 365,
            "percentage": round(100 * days / 365, 2),
        }

    return agent


@dataclass(frozen=True)
class CompatScenario:
    name: str
    prompts: tuple[str, ...]  # >1 prompt = multi-turn conversation using message history


COMPAT_SCENARIOS: tuple[CompatScenario, ...] = (
    CompatScenario("tool_call_structured_output", ("Which distribution hubs are most at risk?",)),
    CompatScenario(
        "parallel_calls", ("What percentage of days in 2025 had snowfall in Denver and in Minneapolis?",)
    ),
    CompatScenario(
        "sequential_dependency",
        ("Find the highest-risk hub, then tell me how many snow days it had in 2025.",),
    ),
    CompatScenario(
        "follow_up_with_history",
        ("Which distribution hubs are most at risk?", "Which hub is second on that list?"),
    ),
)

_COMPAT_TOOLS = ("rank_hubs", "snowfall_days")


def mentions_number(text: str, number: str, unit_pattern: str | None = None) -> bool:
    """True if `number` appears as a standalone number (not part of e.g. '20' or '12.5'), optionally followed
    by a unit matching `unit_pattern`."""
    pattern = rf"(?<![\d.]){re.escape(number)}(?![\d]|\.\d)"
    if unit_pattern:
        pattern += rf"\s*{unit_pattern}"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def _tool_calls_by_response(messages: list[ModelMessage]) -> list[list[dict]]:
    """Function-tool calls grouped per model response (output-tool calls excluded)."""
    groups = []
    for msg in messages:
        if isinstance(msg, ModelResponse):
            calls = [
                {"tool": p.tool_name, "args": p.args_as_dict()}
                for p in msg.parts
                if isinstance(p, ToolCallPart) and p.tool_name in _COMPAT_TOOLS
            ]
            if calls:
                groups.append(calls)
    return groups


def _output_mode(messages: list[ModelMessage]) -> str:
    last = next((m for m in reversed(messages) if isinstance(m, ModelResponse)), None)
    if last is None:
        return "none"
    if any(isinstance(p, ToolCallPart) and p.tool_name not in _COMPAT_TOOLS for p in last.parts):
        return "tool_output"
    if any(isinstance(p, TextPart) for p in last.parts):
        return "native_or_prompted_text"
    return "unknown"


def check_scenario(scenario: str, groups: list[list[dict]], outputs: list[CompatAnswer]) -> dict[str, bool]:
    """Deterministic checks; numbers must appear as standalone values (e.g. '20 snow days' is NOT '2')."""
    flat = [c for g in groups for c in g]
    final = outputs[-1]
    if scenario == "tool_call_structured_output":
        return {
            "called_rank_hubs": any(c["tool"] == "rank_hubs" for c in flat),
            "cites_E1": "E1" in final.evidence_ids,
        }
    if scenario == "parallel_calls":
        hubs = {c["args"].get("hub_id") for c in flat if c["tool"] == "snowfall_days"}
        return {
            "queried_both_hubs": {"denver", "minneapolis"} <= hubs,
            "cites_both": {"S-denver-2025", "S-minneapolis-2025"} <= set(final.evidence_ids),
            "states_9.32": mentions_number(final.answer, "9.32"),
            "states_14.25": mentions_number(final.answer, "14.25"),
        }
    if scenario == "sequential_dependency":
        order = [c["tool"] for c in flat]
        snow = [c["args"].get("hub_id") for c in flat if c["tool"] == "snowfall_days"]
        return {
            "ranked_first": bool(order) and order[0] == "rank_hubs",
            "then_queried_top_hub": "houston" in snow,
            "states_2_snow_days": mentions_number(final.answer, "2", r"(?:snow\s*)?days?\b"),
        }
    if scenario == "follow_up_with_history":
        return {
            "turn2_valid_output": isinstance(final, CompatAnswer),
            "turn2_names_miami": "miami" in final.answer.lower(),
        }
    return {}


async def run_compat_check(settings: Settings, model: Model | None = None) -> dict:
    """Run every scenario once and return a JSON-serialisable report (no secrets)."""
    live = model is None
    model = model or build_model(settings)
    agent = build_compat_agent(model, build_model_settings(settings) if live else None)
    limits = UsageLimits(request_limit=settings.request_limit, tool_calls_limit=settings.tool_calls_limit)
    results = []
    for sc in COMPAT_SCENARIOS:
        deps, history, outputs = CompatDeps(), None, []
        all_messages: list[ModelMessage] = []
        usage_total = {
            "requests": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "tool_calls": 0,
            "cost_usd": None,
        }
        start = time.perf_counter()
        error = None
        try:
            for prompt in sc.prompts:
                result = await agent.run(
                    prompt,
                    deps=deps,
                    message_history=history,
                    usage_limits=limits,
                    timeout=settings.run_deadline_s,
                )
                outputs.append(result.output)
                history = result.all_messages()
                all_messages = history
                usage = result.usage
                for key in ("requests", "input_tokens", "output_tokens", "tool_calls"):
                    usage_total[key] += getattr(usage, key, 0) or 0
                cost = getattr(usage, "cost", None)
                if cost is not None:
                    usage_total["cost_usd"] = float(cost) + (usage_total["cost_usd"] or 0.0)
        except Exception as exc:  # recorded, never raised: the report must show partial results
            error = f"{type(exc).__name__}: {exc}"
        latency_ms = round((time.perf_counter() - start) * 1000)
        groups = _tool_calls_by_response(all_messages)
        checks = (
            check_scenario(sc.name, groups, outputs) if outputs and len(outputs) == len(sc.prompts) else {}
        )
        results.append(
            {
                "scenario": sc.name,
                "passed": error is None and bool(checks) and all(checks.values()),
                "checks": checks,
                "error": error,
                "tool_calls_per_response": groups,
                "parallel_calls_in_one_response": any(len(g) > 1 for g in groups),
                "output_mode": _output_mode(all_messages),
                "final_output": outputs[-1].model_dump() if outputs else None,
                "latency_ms": latency_ms,
                "usage": usage_total,
                "model_names": sorted(
                    {m.model_name for m in all_messages if isinstance(m, ModelResponse) and m.model_name}
                ),
            }
        )
    return {
        "generated_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "model_id": settings.model_id,
        "live": live,
        "pydantic_ai_version": pydantic_ai.__version__,
        "settings": settings.redacted(),
        "scenarios": results,
        "summary": {"passed": sum(r["passed"] for r in results), "total": len(results)},
    }


async def describe_model(settings: Settings) -> dict:
    """Ask the Gemini API whether the configured model id exists (one metadata call, no tokens)."""
    provider = GoogleProvider(api_key=settings.google_api_key.get_secret_value())  # type: ignore[union-attr]
    name = settings.model_id.removeprefix("google:")
    try:
        info = await provider.client.aio.models.get(model=name)
        return {
            "found": True,
            "name": info.name,
            "display_name": info.display_name,
            "input_token_limit": info.input_token_limit,
            "output_token_limit": info.output_token_limit,
            "supported_actions": info.supported_actions,
        }
    except Exception as exc:
        return {"found": False, "error": f"{type(exc).__name__}: {exc}"}
