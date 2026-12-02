"""Product evaluation runner (`python -m app.cli run-evals`, implementation-plan §M8, §5.2).

Drives the real FastAPI app in-process (TestClient) with the configured model, live sources served from a
warm cache, a fresh temporary SQLite database and the cases' clock (`TODAY_OVERRIDE`). Each case runs
`repeats` times; follow-up cases run as later turns of the conversation of the case they follow. Every turn
is scored deterministically by `evals.scoring` (evidence first, then narrative rules where required).

Robust to features that are still landing: a case whose tool, metric, component type, parameter or
limitation code does not exist yet is reported as `not_ready` (with the reason) and not run, unless
`force` is set, in which case only the affected rules are `not_ready`.
"""

from __future__ import annotations

import json
import re
import statistics
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from app import metrics, store
from app.config import Settings
from app.contracts import AgentAnswer, LimitationCode, Matrix, RunView, UsageView
from app.main import create_app
from app.usage import estimate_cost_usd
from evals.goldens import CASES_PATH, load_cases
from evals.scoring import (
    FAIL,
    NOT_READY,
    PASS,
    Capabilities,
    RuleResult,
    ScoreContext,
    ToolCall,
    TurnObservation,
    readiness_reasons,
    score_turn,
    turn_status,
)

SKIPPED, ERROR = "skipped", "error"
DEFAULT_COST_PER_CALL = 0.02  # USD; budget estimate before a priced cost is known (M8a live: ~$0.02/call)
Out = Callable[[str], None]


@dataclass
class EvalOptions:
    case_ids: list[str] | None = None  # None = every case
    repeats: int = 2
    max_cost: float | None = None  # USD; stop before a chain would exceed it
    force: bool = False  # also run cases that are not ready (their affected rules become not_ready)
    cost_per_call: float = DEFAULT_COST_PER_CALL
    cases_file: str | None = None  # D68: None = evals/product_cases.json


# =========================================================================== capabilities


def _property_names(schema: Any) -> set[str]:
    names: set[str] = set()
    if isinstance(schema, dict):
        props = schema.get("properties")
        if isinstance(props, dict):
            names.update(props)
        for value in schema.values():
            names |= _property_names(value)
    elif isinstance(schema, list):
        for item in schema:
            names |= _property_names(item)
    return names


def _component_types(schema: Mapping[str, Any]) -> set[str]:
    """The `type` constants of every component model the final answer accepts."""
    defs = schema.get("$defs", {})
    items = schema.get("properties", {}).get("components", {}).get("items", {})
    stack, kinds = [items], set()
    while stack:
        node = stack.pop()
        if "$ref" in node:
            stack.append(defs.get(node["$ref"].rsplit("/", 1)[-1], {}))
            continue
        for key in ("anyOf", "oneOf"):
            stack.extend(node.get(key, []))
        kind = node.get("properties", {}).get("type", {})
        if isinstance(kind.get("enum"), list):  # M6: one component shape, `type` is an enum
            kinds.update(v for v in kind["enum"] if isinstance(v, str))
        value = kind.get("const", kind.get("default"))
        if isinstance(value, str):
            kinds.add(value)
    return kinds


def detect_capabilities() -> Capabilities:
    """Tools (with their parameter names), metrics, component types and limitation codes of the app as it is
    now. Reads the agent's tool schemas without calling any model."""
    from app.agent import analyst_agent  # the agent module owns pydantic_ai (A1); attribute access only

    tools: dict[str, frozenset[str]] = {}
    for toolset in getattr(analyst_agent(), "toolsets", []):
        for name, tool in (getattr(toolset, "tools", None) or {}).items():
            schema = getattr(getattr(tool, "function_schema", None), "json_schema", {})
            tools[name] = frozenset(_property_names(schema))
    return Capabilities(
        tools=tools,
        metrics=frozenset(metrics.REGISTRY),
        component_types=frozenset(_component_types(AgentAnswer.model_json_schema())),
        limitation_codes=frozenset(c.value for c in LimitationCode),
    )


# =========================================================================== planning


@dataclass(frozen=True)
class Turn:
    case_id: str
    counted: bool  # False = a prerequisite turn (setup for a follow-up), recorded but not counted


@dataclass(frozen=True)
class Chain:
    turns: tuple[Turn, ...]

    @property
    def counted_ids(self) -> list[str]:
        return [t.case_id for t in self.turns if t.counted]


def plan_chains(cases: Sequence[Mapping[str, Any]], selected: Sequence[str] | None = None) -> list[Chain]:
    """Group the selected cases into conversations. A follow-up extends the chain whose last turn is the case
    it follows; otherwise it starts a new conversation that first re-runs its ancestors as prerequisites."""
    by_id = {c["id"]: c for c in cases}
    wanted = [c["id"] for c in cases if selected is None or c["id"] in selected]
    unknown = [i for i in selected or [] if i not in by_id]
    if unknown:
        raise ValueError(f"unknown case ids: {unknown}")
    chains: list[list[Turn]] = []
    for cid in wanted:
        parent = by_id[cid].get("follows")
        target = next((ch for ch in chains if parent and ch[-1].case_id == parent), None)
        if target is not None:
            target.append(Turn(cid, True))
        else:
            ancestors: list[str] = []
            while parent:
                ancestors.insert(0, parent)
                parent = by_id[parent].get("follows")
            chains.append([*(Turn(a, False) for a in ancestors), Turn(cid, True)])
    return [Chain(tuple(ch)) for ch in chains]


def estimate_calls(case: Mapping[str, Any]) -> int:
    """Rough model requests for one turn: tool rounds + the final answer."""
    expect = case["expect"]
    if expect.get("max_tool_calls") == 0:
        return 1
    return 1 + max(expect.get("min_tool_calls", 1), 1)


def chain_readiness(
    chain: Chain, by_id: Mapping[str, Mapping[str, Any]], caps: Capabilities
) -> dict[str, list[str]]:
    """Readiness reasons per case of the chain; a turn inherits the reasons of earlier turns."""
    reasons: dict[str, list[str]] = {}
    inherited: list[str] = []
    for turn in chain.turns:
        own = readiness_reasons(by_id[turn.case_id]["expect"], caps)
        reasons[turn.case_id] = own + inherited
        if own:
            inherited = [*inherited, f"depends on {turn.case_id} ({'; '.join(own)})"]
    return reasons


def runnable_turns(chain: Chain, reasons: Mapping[str, list[str]], force: bool) -> list[Turn]:
    """The turns that run: all when forced, else the ready prefix (a follow-up that is not ready yet does not
    stop the case it follows from running)."""
    if force:
        return list(chain.turns)
    runnable = []
    for turn in chain.turns:
        if reasons[turn.case_id]:
            break
        runnable.append(turn)
    return runnable


# =========================================================================== source request counting


class CountingTransport(httpx.AsyncBaseTransport):
    """Counts outbound source requests (cache misses and retries). Closing is a no-op so one transport can
    serve the per-request clients of `SourceHttp`; `close()` releases the wrapped transport."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner
        self.count = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.count += 1
        return await self.inner.handle_async_request(request)

    async def aclose(self) -> None:  # called by each short-lived AsyncClient
        return None

    async def close(self) -> None:
        await self.inner.aclose()


# =========================================================================== observation


def _event_args(payload_json: str | None) -> tuple[str | None, str | None]:
    """(arguments JSON, reused evidence id) from a tool event payload."""
    if not payload_json:
        return None, None
    try:
        data = json.loads(payload_json)
    except ValueError:
        return payload_json, None
    if (
        isinstance(data, dict)
        and "args" in data
        and set(data) <= {"args", "warnings", "evidence_id", "source_requests", "cache"}
    ):
        reused = data.get("evidence_id")
        return json.dumps(data["args"]), reused if isinstance(reused, str) else None
    return payload_json, None


def _requested_tools(payload_json: str | None) -> list[str] | None:
    """The tool calls (function and output tools) one model response asked for, from its trace event."""
    try:
        data = json.loads(payload_json or "")
    except ValueError:
        return None
    tools = data.get("tool_calls") if isinstance(data, dict) else None
    return [str(t) for t in tools] if isinstance(tools, list) else None


def collect_observation(
    db_path: Path,
    case_id: str,
    view: RunView | None,
    latency_ms: int,
    source_requests: int,
    error: str | None,
) -> TurnObservation:
    obs = TurnObservation(
        case_id=case_id,
        run_view=view,
        answer=None,
        source_requests=source_requests,
        latency_ms=latency_ms,
        error=error,
    )
    if view is None:
        return obs
    run = store.get_run(db_path, view.run_id)
    if run is not None and run["answer_json"]:
        obs.answer = AgentAnswer.model_validate_json(run["answer_json"])
    if run is not None and run["model_messages_json"]:
        try:
            obs.model_messages = len(json.loads(run["model_messages_json"]))
        except ValueError:
            obs.model_messages = None
    origins: dict[str, list[str]] = {}
    for e in store.list_events(db_path, view.run_id):
        if e["kind"] == "model_request":
            obs.model_requests += 1
            obs.model_ms += e["duration_ms"] or 0
            obs.tool_call_sequence.append(_requested_tools(e["payload_json"]))
        if e["kind"] == "output_repair":  # D68 (S2): rejected outputs keep their reason
            obs.output_repairs.append({"status": e["status"], "error": e["error"]})
        if e["kind"] not in ("tool_call", "tool_validation"):
            continue
        args, reused = _event_args(e["payload_json"])
        evidence_id = e["evidence_id"] or reused
        obs.tool_calls.append(
            ToolCall(e["kind"], e["name"], e["status"], args, evidence_id, e["error"], e["duration_ms"])
        )
        if e["evidence_id"]:
            obs.produced_ids.append(e["evidence_id"])
            origins.setdefault(e["evidence_id"], []).append("produced")
        elif reused:
            origins.setdefault(reused, []).append("reused")
    if obs.answer is not None:
        for eid in [*obs.answer.evidence_ids, *(c.evidence_id for c in obs.answer.components)]:
            if "referenced" not in origins.setdefault(eid, []):
                origins[eid].append("referenced")
    stored = store.get_evidence(db_path, view.conversation_id, list(origins))
    obs.evidence = {eid: Matrix.model_validate_json(raw) for eid, raw in stored.items()}
    obs.origins = {eid: o for eid, o in origins.items() if eid in obs.evidence}
    return obs


# =========================================================================== report entries


def _cells(cells: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {key: {"value": c.value, "status": c.status.value} for key, c in cells.items()}


def _evidence_summary(obs: TurnObservation) -> list[dict[str, Any]]:
    """Every evidence matrix of the run: all rows and all cells (D68, S2); `value` keeps the first column's
    value for readers of earlier reports."""
    out = []
    for eid, matrix in obs.evidence.items():
        first = matrix.columns[0].key if matrix.columns else None
        out.append(
            {
                "evidence_id": eid,
                "origin": obs.origins.get(eid, []),
                "kind": matrix.kind.value,
                "columns": [c.key for c in matrix.columns],
                "periods": sorted({f"{c.period.start}..{c.period.end}" for c in matrix.columns if c.period}),
                "rows": [
                    {
                        "hub_id": r.hub_id,
                        **({"period": r.period_label} if r.period_label else {}),
                        **({"hazard": r.hazard.value} if r.hazard else {}),
                        **({"rank": r.rank} if r.rank is not None else {}),
                        "value": r.cells[first].value if first and first in r.cells else None,
                        "cells": _cells(r.cells),
                    }
                    for r in matrix.rows
                ],
                "row_count": len(matrix.rows),
                "excluded": [
                    {"hub_id": e.hub_id, "reason": e.reason, "cells": _cells(e.cells)}
                    for e in matrix.excluded
                ],
                "limitations": [c.value for c in matrix.limitation_codes],
            }
        )
    return out


def _component_summary(obs: TurnObservation) -> list[dict[str, Any]]:
    """Each displayed component with the view options the answer asked for (top_n, hub filter, columns,
    sort) and what it showed: its rows (hub, rank) and its exclusion list (D68, S2)."""
    view = obs.run_view
    resolved = list(view.components) if view else []
    asked = list(obs.answer.components) if obs.answer else []
    out = []
    for i, component in enumerate(resolved):
        spec = asked[i] if len(asked) == len(resolved) else None
        spec = spec or next((a for a in asked if a.evidence_id == component.evidence_id), None)
        out.append(
            {
                "type": component.type,
                "evidence_id": component.evidence_id,
                "title": component.title,
                "top_n": spec.top_n if spec else None,
                "hub_ids": spec.hub_ids if spec else None,
                "columns": spec.columns if spec else None,
                "sort": spec.sort.model_dump() if spec and spec.sort else None,
                "rows_shown": [
                    {
                        "hub_id": r.hub_id,
                        **({"rank": r.rank} if r.rank is not None else {}),
                        **({"period": r.period_label} if r.period_label else {}),
                        **({"hazard": r.hazard.value} if r.hazard else {}),
                    }
                    for r in component.rows
                ],
                "excluded": [{"hub_id": e.hub_id, "reason": e.reason} for e in component.excluded],
            }
        )
    return out


def _turn_entry(
    case: Mapping[str, Any], repeat: int, counted: bool, obs: TurnObservation, results: list[RuleResult]
) -> dict[str, Any]:
    view = obs.run_view
    usage = view.trace.usage if view and view.trace.usage else None
    tool_ms = sum(c.duration_ms or 0 for c in obs.tool_calls)
    return {
        "case_id": case["id"],
        "repeat": repeat,
        "counted": counted,
        "status": turn_status(results),
        "conversation_id": view.conversation_id if view else None,
        "run_id": view.run_id if view else None,
        "run_status": view.status.value if view else None,
        "error": obs.error or (view.error.message if view and view.error else None),
        # M5b: the banner message is user-readable; the raw failure is the trace's error events
        "error_events": [
            f"{e.kind.value} {e.name or ''}: {e.detail}".replace(" :", ":")
            for e in (view.trace.events if view else [])
            if e.status.value in ("error", "failed", "partial") and e.detail
        ],
        "latency_ms": obs.latency_ms,
        "trace_duration_ms": view.trace.duration_ms if view else None,
        "model_requests": obs.model_requests,
        "model_messages": obs.model_messages,  # D68 (S2): messages the run added to the conversation
        "tool_call_sequence": obs.tool_call_sequence,  # D68 (S2): tools asked for, per model response
        "output_repairs": obs.output_repairs,  # D68 (S2): rejected outputs with their reason
        "model_ms": obs.model_ms,
        "tool_ms": tool_ms,
        "usage": {
            "requests": usage.requests if usage else 0,
            "input_tokens": usage.input_tokens if usage else 0,
            "output_tokens": usage.output_tokens if usage else 0,
            "cost_usd": _estimated_cost(usage),
            "reported_cost_usd": usage.cost_usd if usage else None,  # what the app recorded for the run
        },
        "source_requests": obs.source_requests,
        "tool_calls": [
            {
                "kind": c.kind,
                "name": c.name,
                "status": c.status,
                "args": json.loads(c.args_json)
                if c.args_json and c.args_json.startswith(("{", "["))
                else c.args_json,
                "evidence_id": c.evidence_id,
                "error": c.error,
                "duration_ms": c.duration_ms,
            }
            for c in obs.tool_calls
        ],
        "evidence": _evidence_summary(obs),
        "components": _component_summary(obs),
        "limitations": [lim.code.value for lim in view.limitations] if view else [],
        "answer": obs.text,
        "rules": [asdict(r) for r in results],
        "failures": [f"{r.rule}: {r.detail}" for r in results if r.status == FAIL],
    }


def _estimated_cost(usage: UsageView | None) -> float | None:
    """Cost from the single price table (`config.MODEL_PRICES`). The run's own `cost_usd` is computed by
    `usage.usage_view` from the same table WITH the cache-read/write split (D67: Anthropic cache writes cost
    more than input), so it is used when present; otherwise the tokens are priced without the split. None for
    models without a price entry (scripted/test models)."""
    if usage is None or not usage.model_id:
        return None
    if usage.cost_usd is not None:
        return usage.cost_usd
    cost = estimate_cost_usd(
        usage.model_id, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens
    )
    return float(cost) if cost is not None else None


def _turn_cost(entry: Mapping[str, Any], cost_per_call: float) -> float:
    usage = entry["usage"]
    return usage["cost_usd"] if usage["cost_usd"] is not None else usage["requests"] * cost_per_call


def _aggregate(runs: Sequence[Mapping[str, Any]]) -> str:
    statuses = [r["status"] for r in runs]
    if FAIL in statuses:
        return FAIL
    if NOT_READY in statuses:
        return NOT_READY
    return PASS


# =========================================================================== running


@dataclass
class _Budget:
    max_cost: float | None
    cost_per_call: float
    spent: float = 0.0
    requests: int = 0
    stopped: str | None = None

    def per_call(self) -> float:
        return self.spent / self.requests if self.requests and self.spent else self.cost_per_call

    def allows(self, estimated_calls: int) -> bool:
        if self.max_cost is None:
            return True
        estimate = estimated_calls * self.per_call()
        if self.spent + estimate > self.max_cost:
            self.stopped = (
                f"budget: spent ${self.spent:.4f}; next conversation estimated ${estimate:.4f} "
                f"would exceed --max-cost ${self.max_cost:.4f}"
            )
            return False
        return True


def _hub_maps(client: TestClient) -> tuple[dict[str, str], dict[str, str]]:
    hubs = client.get("/api/hubs").json()
    return {h["hub_id"]: h["census_region"] for h in hubs}, {h["hub_id"]: h["name"] for h in hubs}


def _ask(
    client: TestClient,
    db_path: Path,
    conversation_id: str,
    case: Mapping[str, Any],
    counter: CountingTransport,
) -> TurnObservation:
    before, t0 = counter.count, time.perf_counter()
    view, error = None, None
    try:
        response = client.post(
            f"/api/conversations/{conversation_id}/messages", json={"text": case["prompt"]}
        )
        if response.status_code == 200:
            view = RunView.model_validate(response.json())
        else:
            error = f"HTTP {response.status_code}: {response.text[:300]}"
    except Exception as exc:  # the report must show the failure, never crash the whole evaluation
        error = f"{type(exc).__name__}: {exc}"[:500]
    latency = round((time.perf_counter() - t0) * 1000)
    return collect_observation(db_path, case["id"], view, latency, counter.count - before, error)


def _cases(options: EvalOptions, cases_doc: Mapping[str, Any] | None) -> tuple[Mapping[str, Any], str]:
    """(cases document, where it came from): an in-memory document, `options.cases_file` or the default."""
    if cases_doc is not None:
        return cases_doc, "(in-memory cases document)"
    path = Path(options.cases_file) if options.cases_file else CASES_PATH
    return load_cases(path), str(path.resolve())


def run_evals(
    options: EvalOptions,
    *,
    settings: Settings,
    model: Any = None,
    transport: httpx.AsyncBaseTransport | None = None,
    cache_db: Path | None = None,
    cases_doc: Mapping[str, Any] | None = None,
    caps: Capabilities | None = None,
    out: Out = print,
) -> dict[str, Any]:
    """Run the selected cases and return the report (JSON-serialisable). `model=None` = configured Gemini;
    `transport=None` = live HTTP. The source cache of `cache_db` (default: the app database) is copied into
    a fresh temporary database first, so the run starts with a warm cache and no conversations. The cases come
    from `cases_doc`, else `options.cases_file`, else evals/product_cases.json; the report records which."""
    doc, cases_file = _cases(options, cases_doc)
    cases = doc["cases"]
    by_id = {c["id"]: c for c in cases}
    caps = caps or detect_capabilities()
    chains = plan_chains(cases, options.case_ids)
    clock = date.fromisoformat(doc["clock"]["TODAY_OVERRIDE"])
    budget = _Budget(options.max_cost, options.cost_per_call)
    counter = CountingTransport(transport or httpx.AsyncHTTPTransport())
    case_runs: dict[str, list[dict[str, Any]]] = {cid: [] for ch in chains for cid in ch.counted_ids}
    readiness: dict[str, list[str]] = {}
    prerequisites: list[dict[str, Any]] = []
    started = datetime.now(UTC)
    cache_source = cache_db or settings.db_path
    copied = 0

    with tempfile.TemporaryDirectory(prefix="evals-", ignore_cleanup_errors=True) as tmp:
        eval_settings = settings.model_copy(
            update={"db_path": Path(tmp) / "evals.db", "today_override": clock}
        )
        store.init_db(eval_settings.db_path)
        if cache_source.is_file():
            copied = store.copy_source_cache(cache_source, eval_settings.db_path)
        out(f"Source cache: {copied} rows copied from {cache_source}")
        app = create_app(eval_settings, model=model, transport=counter)
        with TestClient(app) as client:
            hub_regions, hub_names = _hub_maps(client)
            for chain in chains:
                reasons = chain_readiness(chain, by_id, caps)
                readiness.update({cid: reasons[cid] for cid in chain.counted_ids})
                turns = runnable_turns(chain, reasons, options.force)
                for cid in chain.counted_ids[len([t for t in turns if t.counted]) :]:
                    out(f"{cid}  NOT READY  {'; '.join(reasons[cid])}")
                if not any(t.counted for t in turns):
                    continue
                for repeat in range(1, options.repeats + 1):
                    if budget.stopped or not budget.allows(
                        sum(estimate_calls(by_id[t.case_id]) for t in turns)
                    ):
                        break
                    title = f"eval {'+'.join(t.case_id for t in turns if t.counted)} #{repeat}"
                    conversation = client.post("/api/conversations", json={"title": title}).json()["id"]
                    prior: dict[str, TurnObservation] = {}
                    for turn in turns:
                        case = by_id[turn.case_id]
                        obs = _ask(client, eval_settings.db_path, conversation, case, counter)
                        ctx = ScoreContext(
                            caps, hub_regions, hub_names, doc.get("global_forbidden_patterns", []), prior
                        )
                        results = score_turn(case, obs, ctx)
                        prior = {**prior, case["id"]: obs}
                        entry = _turn_entry(case, repeat, turn.counted, obs, results)
                        budget.spent += _turn_cost(entry, options.cost_per_call)
                        budget.requests += entry["usage"]["requests"]
                        (case_runs[case["id"]] if turn.counted else prerequisites).append(entry)
                        fails = len(entry["failures"])
                        out(
                            f"{case['id']}#{repeat}{'' if turn.counted else ' (setup)'}"
                            f"  {entry['status'].upper()}"
                            f"  {entry['latency_ms']} ms  req={entry['usage']['requests']}"
                            f"  tools={[c['name'] for c in entry['tool_calls']]}"
                            + (f"  {fails} failed rule(s)" if fails else "")
                        )
            portal = getattr(client, "portal", None)
            if portal is not None:
                portal.call(counter.close)

    report_cases = []
    for cid in [c["id"] for c in cases if c["id"] in case_runs]:
        runs = case_runs[cid]
        if runs:
            status = _aggregate(runs)
        elif readiness.get(cid):
            status = NOT_READY
        else:
            status = SKIPPED
        report_cases.append(
            {
                "id": cid,
                "title": by_id[cid]["title"],
                "priority": by_id[cid].get("priority"),
                "follows": by_id[cid].get("follows"),
                "status": status,
                "readiness": readiness.get(cid, []),
                "runs_passed": sum(1 for r in runs if r["status"] == PASS),
                "runs_total": len(runs),
                "runs": runs,
            }
        )
    turns = [r for c in report_cases for r in c["runs"]] + prerequisites
    latencies = [t["latency_ms"] for t in turns]
    costs = [t["usage"]["cost_usd"] for t in turns]
    return {
        "generated_utc": started.isoformat(timespec="seconds"),
        "model_id": settings.model_id if model is None else str(getattr(model, "model_name", "test")),
        "live_model": model is None,
        "live_sources": transport is None,
        "clock": doc["clock"],
        "cases_file": cases_file,
        "options": asdict(options),
        "settings": eval_settings.redacted(),
        "source_cache_rows_copied": copied,
        "capabilities": {
            "tools": {k: sorted(v) for k, v in sorted(caps.tools.items())},
            "metrics": sorted(caps.metrics),
            "component_types": sorted(caps.component_types),
        },
        "stopped": budget.stopped,
        "summary": {
            "cases": len(report_cases),
            **{s: sum(1 for c in report_cases if c["status"] == s) for s in (PASS, FAIL, NOT_READY, SKIPPED)},
            "turns_run": len(turns),
            "model_requests": sum(t["usage"]["requests"] for t in turns),
            "input_tokens": sum(t["usage"]["input_tokens"] for t in turns),
            "output_tokens": sum(t["usage"]["output_tokens"] for t in turns),
            "cost_usd": round(sum(c for c in costs if c is not None), 6)
            if any(c is not None for c in costs)
            else None,
            "source_requests": sum(t["source_requests"] for t in turns),
            "latency_ms_median": statistics.median(latencies) if latencies else None,
            "latency_ms_max": max(latencies) if latencies else None,
            "model_share_of_latency": round(sum(t["model_ms"] for t in turns) / sum(latencies), 3)
            if latencies and sum(latencies)
            else None,
        },
        "cases": report_cases,
        "prerequisite_turns": prerequisites,
    }


# =========================================================================== dry run and report files


def dry_run_plan(
    options: EvalOptions, *, caps: Capabilities | None = None, cases_doc: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The conversations, readiness and estimated model requests, without starting the app or a model."""
    doc, cases_file = _cases(options, cases_doc)
    by_id = {c["id"]: c for c in doc["cases"]}
    caps = caps or detect_capabilities()
    plan, total = [], 0
    for chain in plan_chains(doc["cases"], options.case_ids):
        reasons = chain_readiness(chain, by_id, caps)
        turns = runnable_turns(chain, reasons, options.force)
        runs = any(t.counted for t in turns)
        calls = sum(estimate_calls(by_id[t.case_id]) for t in turns) * options.repeats if runs else 0
        total += calls
        plan.append(
            {
                "turns": [
                    {
                        "case_id": t.case_id,
                        "counted": t.counted,
                        "runs": runs and t in turns,
                        "prompt": by_id[t.case_id]["prompt"],
                    }
                    for t in chain.turns
                ],
                "ready": not any(reasons[t.case_id] for t in chain.turns),
                "reasons": {cid: r for cid, r in reasons.items() if r},
                "estimated_calls": calls,
            }
        )
    return {
        "cases_file": cases_file,
        "chains": plan,
        "repeats": options.repeats,
        "estimated_calls": total,
        "estimated_cost_usd": round(total * options.cost_per_call, 4),
        "cost_per_call_usd": options.cost_per_call,
    }


def render_markdown(report: Mapping[str, Any]) -> str:
    s = report["summary"]
    cost = f"${s['cost_usd']:.4f}" if s["cost_usd"] is not None else "n/a"
    lines = [
        f"# Product evaluation {report['generated_utc']}",
        "",
        f"Cases file: `{report.get('cases_file', 'evals/product_cases.json')}`.",
        "",
        f"Model `{report['model_id']}` (live: {report['live_model']}), "
        f"live sources: {report['live_sources']}, "
        f"clock {report['clock']['TODAY_OVERRIDE']}, repeats {report['options']['repeats']}.",
        "",
        f"**{s[PASS]} pass, {s[FAIL]} fail, {s[NOT_READY]} not ready, {s[SKIPPED]} skipped** "
        f"of {s['cases']} cases. "
        f"Turns run: {s['turns_run']}; model requests: {s['model_requests']}; tokens in/out: "
        f"{s['input_tokens']}/{s['output_tokens']}; cost: {cost}; source requests: {s['source_requests']}; "
        f"median latency: {s['latency_ms_median']} ms; "
        f"model share of latency: {s['model_share_of_latency']}.",
        "",
    ]
    if report.get("stopped"):
        lines += [f"Stopped early: {report['stopped']}", ""]
    lines += ["| Case | Status | Runs passed | Cost | Latency (ms) | Notes |", "|---|---|---|---|---|---|"]
    for case in report["cases"]:
        runs = case["runs"]
        run_cost = [r["usage"]["cost_usd"] for r in runs if r["usage"]["cost_usd"] is not None]
        notes = "; ".join(case["readiness"]) if case["status"] in (NOT_READY, SKIPPED) and not runs else ""
        if runs and case["status"] == FAIL:
            notes = f"{sum(len(r['failures']) for r in runs)} failed rule(s)"
        lines.append(
            f"| {case['id']} {case['title']} | {case['status']} | "
            f"{case['runs_passed']}/{case['runs_total']} | "
            f"{f'${sum(run_cost):.4f}' if run_cost else '-'} | "
            f"{', '.join(str(r['latency_ms']) for r in runs) or '-'} | {notes.replace('|', '/')} |"
        )
    failures = [(c["id"], r) for c in report["cases"] for r in c["runs"] if r["failures"]]
    if failures:
        lines += ["", "## Failures", ""]
        for cid, run in failures:
            lines.append(f"- **{cid}#{run['repeat']}**")
            lines += [f"  - {f}".replace("|", "/") for f in run["failures"]]
    return "\n".join(lines) + "\n"


def write_report(report: Mapping[str, Any], reports_dir: Path) -> tuple[Path, Path]:
    reports_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromisoformat(report["generated_utc"]).strftime("%Y%m%dT%H%M%SZ")
    # Parallel runs can start in the same second: the model and thinking level keep their reports apart, and
    # an existing file is never overwritten (a numeric suffix is added instead).
    settings = report.get("settings") or {}
    model = str(report.get("model_id") or settings.get("model_id") or "model").removeprefix("google:")
    thinking = str(settings.get("thinking_level") or "default")
    base = re.sub(r"[^A-Za-z0-9._-]", "_", f"evals-{stamp}-{model}-{thinking}")
    name, n = base, 1
    while (reports_dir / f"{name}.json").exists() or (reports_dir / f"{name}.md").exists():
        n += 1
        name = f"{base}-{n}"
    json_path, md_path = reports_dir / f"{name}.json", reports_dir / f"{name}.md"
    json_path.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path


__all__ = [
    "Chain",
    "CountingTransport",
    "EvalOptions",
    "Turn",
    "detect_capabilities",
    "dry_run_plan",
    "plan_chains",
    "render_markdown",
    "run_evals",
    "write_report",
]
