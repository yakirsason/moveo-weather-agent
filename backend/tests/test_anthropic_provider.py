"""D67: the evaluation-only Anthropic provider (offline: no network, no key ever printed)."""

import pytest
from pydantic_ai.models.anthropic import AnthropicModel

from app.agent import MissingApiKeyError, build_model, build_model_settings
from app.config import Settings, load_settings

FAKE = "fake-anthropic-test-key-not-real"


def test_anthropic_model_and_adaptive_thinking_effort_per_level():
    for level, effort in (("LOW", "low"), ("MEDIUM", "medium"), ("HIGH", "high")):
        s = Settings(model_id="anthropic:claude-haiku-5-5", anthropic_api_key=FAKE, thinking_level=level)
        model = build_model(s)
        assert isinstance(model, AnthropicModel) and model.model_name == "claude-haiku-5-5"
        ms = build_model_settings(s)
        assert ms["anthropic_thinking"] == {"type": "adaptive"}  # budget_tokens is rejected on 5.x models
        assert ms["anthropic_effort"] == effort
        assert ms["max_retries"] == 2 and "google_thinking_config" not in ms
        assert ms["anthropic_cache_instructions"] and ms["anthropic_cache_tool_definitions"]


def test_anthropic_without_thinking_level_sends_no_effort_and_unknown_levels_are_rejected():
    s = Settings(model_id="anthropic:claude-opus-5-5", anthropic_api_key=FAKE, thinking_level=None)
    assert "anthropic_effort" not in build_model_settings(s)
    with pytest.raises(ValueError):
        build_model_settings(s.model_copy(update={"thinking_level": "MINIMAL"}))


def test_anthropic_key_is_required_and_never_redacted_in_clear():
    s = Settings(model_id="anthropic:claude-sonnet-5-5", google_api_key="g-key-not-real")
    assert not s.api_key_configured  # the google key does not count for an anthropic model
    with pytest.raises(MissingApiKeyError):
        build_model(s)
    shown = Settings(model_id="anthropic:claude-sonnet-5-5", anthropic_api_key=FAKE).redacted()
    assert shown["anthropic_api_key"] == "***configured***" and FAKE not in repr(shown)


def test_gemini_default_is_unchanged(tmp_path):
    s = load_settings({}, env_file=tmp_path / "missing.env")
    assert s.provider == "google" and s.model_id.startswith("google:")
    assert "anthropic_thinking" not in build_model_settings(s)


def test_anthropic_key_loads_from_env(tmp_path):
    s = load_settings(
        {"ANTHROPIC_API_KEY": FAKE, "MODEL_ID": "anthropic:claude-haiku-5-5"}, env_file=tmp_path / "x"
    )
    assert s.api_key_configured and s.anthropic_api_key.get_secret_value() == FAKE


def test_unsupported_provider_is_rejected():
    with pytest.raises(ValueError):
        build_model(Settings(model_id="openai:gpt-x"))
