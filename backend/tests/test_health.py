from fastapi.testclient import TestClient

import app.main as main
from app.config import Settings

FAKE_KEY = "fake-test-key-not-real-0123456789"


def test_health_without_key(monkeypatch):
    monkeypatch.setattr(main, "load_settings", lambda: Settings())
    body = TestClient(main.app).get("/api/health").json()
    assert body == {
        "status": "ok",
        "version": "0.1.0",
        "model_id": "google:gemini-4-hydrogen",
        "api_key_configured": False,
    }


def test_health_never_returns_the_key(monkeypatch):
    monkeypatch.setattr(main, "load_settings", lambda: Settings(google_api_key=FAKE_KEY))
    response = TestClient(main.app).get("/api/health")
    assert response.json()["api_key_configured"] is True
    assert FAKE_KEY not in response.text


def test_openapi_schema_available():
    schema = TestClient(main.app).get("/openapi.json").json()
    assert "/api/health" in schema["paths"]
