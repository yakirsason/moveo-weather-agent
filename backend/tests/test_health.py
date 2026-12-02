from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

FAKE_KEY = "fake-test-key-not-real-0123456789"


def test_health_without_key(tmp_path):
    app = create_app(Settings(db_path=tmp_path / "t.db"))
    body = TestClient(app).get("/api/health").json()
    assert body == {
        "status": "ok",
        "version": "0.1.0",
        "model_id": "google:gemini-3.6-flash",  # D71
        "api_key_configured": False,
        "access": "open",
    }


def test_health_never_returns_the_key(tmp_path):
    app = create_app(Settings(google_api_key=FAKE_KEY, db_path=tmp_path / "t.db"))
    response = TestClient(app).get("/api/health")
    assert response.json()["api_key_configured"] is True
    assert FAKE_KEY not in response.text


def test_openapi_schema_available(tmp_path):
    schema = TestClient(create_app(Settings(db_path=tmp_path / "t.db"))).get("/openapi.json").json()
    for path in (
        "/api/health",
        "/api/hubs",
        "/api/conversations",
        "/api/conversations/{conversation_id}/messages",
    ):
        assert path in schema["paths"]
