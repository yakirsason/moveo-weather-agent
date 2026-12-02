import json
from datetime import date

import pytest
from pydantic import ValidationError

from app.config import Settings, load_settings, read_env_file

FAKE_KEY = "fake-test-key-not-real-0123456789"


def test_env_file_parsing(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "# comment\nMODEL_ID=google:some-model\nexport THINKING_LEVEL='low'\n"
        'GOOGLE_API_KEY="quoted"\nNO_EQUALS_LINE\n\nTODAY_OVERRIDE=2026-12-02\n',
        encoding="utf-8",
    )
    values = read_env_file(env)
    assert values["MODEL_ID"] == "google:some-model"
    assert values["THINKING_LEVEL"] == "low"
    assert values["GOOGLE_API_KEY"] == "quoted"
    assert "NO_EQUALS_LINE" not in values


def test_process_env_overrides_file_and_defaults(tmp_path):
    env = tmp_path / ".env"
    env.write_text("MODEL_ID=google:from-file\nREQUEST_LIMIT=7\n", encoding="utf-8")
    s = load_settings({"MODEL_ID": "google:from-env"}, env_file=env)
    assert s.model_id == "google:from-env"
    assert s.request_limit == 7
    assert s.tool_calls_limit == 24 and s.run_deadline_s == 90 and s.model_max_retries == 2


def test_defaults_without_env_file(tmp_path):
    s = load_settings({}, env_file=tmp_path / "missing.env")
    assert s.model_id == "google:gemini-3.6-flash"  # D71
    assert not s.api_key_configured
    assert s.thinking_level == "LOW"  # D71


def test_empty_values_mean_not_set(tmp_path):
    s = load_settings(
        {"GOOGLE_API_KEY": "", "THINKING_LEVEL": "  ", "TODAY_OVERRIDE": ""}, env_file=tmp_path / "x"
    )
    assert not s.api_key_configured and s.thinking_level == "LOW" and s.today_override is None  # default


def test_legacy_gemini_key_name_and_parsing(tmp_path):
    s = load_settings(
        {"GEMINI_API_KEY": FAKE_KEY, "THINKING_LEVEL": "medium", "TODAY_OVERRIDE": "2026-12-02"},
        env_file=tmp_path / "x",
    )
    assert s.api_key_configured
    assert s.thinking_level == "MEDIUM"
    assert s.today_override == date(2026, 12, 2)


def test_invalid_values_rejected(tmp_path):
    with pytest.raises(ValidationError):
        load_settings({"THINKING_LEVEL": "extreme"}, env_file=tmp_path / "x")
    with pytest.raises(ValidationError):
        load_settings({"REQUEST_LIMIT": "0"}, env_file=tmp_path / "x")


def test_secret_never_leaks():
    s = Settings(google_api_key=FAKE_KEY)
    assert FAKE_KEY not in repr(s)
    assert FAKE_KEY not in str(s)
    redacted = s.redacted()
    assert FAKE_KEY not in json.dumps(redacted)
    assert redacted["google_api_key"] == "***configured***"


def test_source_retry_wait_limit_is_configurable(tmp_path):
    assert load_settings({}, env_file=tmp_path / "x").source_max_retry_wait_s == 5
    s = load_settings({"SOURCE_MAX_RETRY_WAIT_S": "2.5"}, env_file=tmp_path / "x")
    assert s.source_max_retry_wait_s == 2.5
