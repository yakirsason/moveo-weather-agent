"""The compatibility harness itself, verified offline with a scripted FunctionModel (no paid calls)."""

import json

import pytest
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.agent import MissingApiKeyError, build_model, build_model_settings, run_compat_check
from app.config import Settings

FAKE_KEY = "fake-test-key-not-real-0123456789"


def scripted(messages: list, info: AgentInfo) -> ModelResponse:
    """Plays a well-behaved model for each compat scenario, based on the current prompt."""
    prompt_idx = max(
        i
        for i, m in enumerate(messages)
        if isinstance(m, ModelRequest) and any(isinstance(p, UserPromptPart) for p in m.parts)
    )
    prompt = next(p.content for p in messages[prompt_idx].parts if isinstance(p, UserPromptPart))
    returned = [
        p.tool_name
        for m in messages[prompt_idx:]
        if isinstance(m, ModelRequest)
        for p in m.parts
        if isinstance(p, ToolReturnPart)
    ]
    output_tool = info.output_tools[0].name

    def final(answer: str, ids: list[str]) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart(output_tool, {"answer": answer, "evidence_ids": ids})])

    def call(*calls: tuple[str, dict]) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart(name, args) for name, args in calls])

    if "second" in prompt:
        return final("Miami is second on that list.", ["E1"])
    if "most at risk" in prompt:
        if not returned:
            return call(("rank_hubs", {"metric": "aggregate_building_loss_rate"}))
        return final("Houston ranks first.", ["E1"])
    if "Denver and in Minneapolis" in prompt:
        if not returned:
            return call(
                ("snowfall_days", {"hub_id": "denver", "year": 2025}),
                ("snowfall_days", {"hub_id": "minneapolis", "year": 2025}),
            )
        return final("Denver 9.32%, Minneapolis 14.25%.", ["S-denver-2025", "S-minneapolis-2025"])
    if "highest-risk hub" in prompt:
        if not returned:
            return call(("rank_hubs", {"metric": "aggregate_building_loss_rate"}))
        if returned == ["rank_hubs"]:
            return call(("snowfall_days", {"hub_id": "houston", "year": 2025}))
        return final("Houston had 2 snow days in 2025.", ["E1", "S-houston-2025"])
    raise AssertionError(f"unexpected prompt: {prompt}")


@pytest.mark.anyio
async def test_compat_harness_passes_with_scripted_model():
    settings = Settings(google_api_key=FAKE_KEY)
    report = await run_compat_check(settings, model=FunctionModel(scripted))
    assert report["live"] is False
    assert report["summary"] == {"passed": 4, "total": 4}, json.dumps(report["scenarios"], indent=2)
    by_name = {r["scenario"]: r for r in report["scenarios"]}
    assert by_name["parallel_calls"]["parallel_calls_in_one_response"] is True
    assert by_name["sequential_dependency"]["tool_calls_per_response"][0][0]["tool"] == "rank_hubs"
    assert all(r["output_mode"] == "tool_output" for r in report["scenarios"])
    assert FAKE_KEY not in json.dumps(report, default=str)


@pytest.mark.anyio
async def test_compat_harness_reports_failures_instead_of_raising():
    def lazy(messages: list, info: AgentInfo) -> ModelResponse:  # answers without using tools
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, {"answer": "No idea.", "evidence_ids": []})]
        )

    report = await run_compat_check(Settings(), model=FunctionModel(lazy))
    assert report["summary"]["passed"] == 0
    assert all(r["error"] is None for r in report["scenarios"])


def test_build_model_requires_key_and_gemini():
    with pytest.raises(MissingApiKeyError):
        build_model(Settings())
    with pytest.raises(ValueError):
        build_model(Settings(model_id="openai:gpt-x", google_api_key=FAKE_KEY))


def test_model_settings_explicit_retries_and_thinking():
    assert build_model_settings(Settings()) == {"max_retries": 2}
    s = build_model_settings(Settings(thinking_level="LOW", model_max_retries=1))
    assert s == {"max_retries": 1, "google_thinking_config": {"thinking_level": "LOW"}}
