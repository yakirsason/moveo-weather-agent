"""Pydantic AI integration. This is the ONLY module that imports `pydantic_ai` (A1 boundary).

M0 scope:
- `build_model` / `build_model_settings`: Gemini model from `Settings` (D22).
- `run_compat_check`: the minimal live compatibility check (docs/implementation-plan.md §5.1).
  It uses deterministic FIXTURE tools (Phase 1 values), not live data sources, so the check
  measures model/contract compatibility only: tool calling, structured output, parallel calls,
  sequential dependency, and a two-turn follow-up with message history.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

import pydantic_ai
from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry, RunContext, UsageLimits
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.models.google import GoogleModel, GoogleModelSettings
from pydantic_ai.providers.google import GoogleProvider

from app.config import Settings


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


# --------------------------------------------------------------------------- compatibility check

HubId = Literal["houston", "miami", "st_louis", "denver", "dallas", "chicago", "minneapolis", "detroit"]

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
    def snowfall_days(ctx: RunContext[CompatDeps], hub_id: HubId, year: int) -> dict:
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


def _tool_calls_by_response(messages: list[ModelMessage]) -> list[list[dict]]:
    """Function-tool calls grouped per model response (output-tool calls excluded)."""
    groups = []
    for msg in messages:
        if isinstance(msg, ModelResponse):
            calls = [
                {"tool": p.tool_name, "args": p.args_as_dict()}
                for p in msg.parts
                if isinstance(p, ToolCallPart) and p.tool_name in ("rank_hubs", "snowfall_days")
            ]
            if calls:
                groups.append(calls)
    return groups


def _output_mode(messages: list[ModelMessage]) -> str:
    last = next((m for m in reversed(messages) if isinstance(m, ModelResponse)), None)
    if last is None:
        return "none"
    if any(
        isinstance(p, ToolCallPart) and p.tool_name not in ("rank_hubs", "snowfall_days") for p in last.parts
    ):
        return "tool_output"
    if any(isinstance(p, TextPart) for p in last.parts):
        return "native_or_prompted_text"
    return "unknown"


def _check(scenario: str, groups: list[list[dict]], outputs: list[CompatAnswer]) -> dict[str, bool]:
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
        }
    if scenario == "sequential_dependency":
        order = [c["tool"] for c in flat]
        snow = [c["args"].get("hub_id") for c in flat if c["tool"] == "snowfall_days"]
        return {
            "ranked_first": bool(order) and order[0] == "rank_hubs",
            "then_queried_top_hub": "houston" in snow,
            "answer_mentions_2_days": "2" in final.answer,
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
        checks = _check(sc.name, groups, outputs) if outputs and len(outputs) == len(sc.prompts) else {}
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
