"""Single-container deployment (M9a): built frontend + SPA fallback, request size limit, optional access gate,
API docs switch. Defaults keep local development unchanged."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, load_settings
from app.main import create_app

INDEX = "<!doctype html><title>app</title><div id=root></div>"
TOKEN = "test-access-token-0123"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(INDEX, encoding="utf-8")
    (root / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    (root / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside the static dir", encoding="utf-8")
    return root


def _client(tmp_path: Path, **overrides) -> TestClient:
    return TestClient(create_app(Settings(db_path=tmp_path / "t.db", **overrides)))


def _basic(password: str, user: str = "anyone") -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


# ----------------------------------------------------------------- static frontend + SPA fallback


def test_without_static_dir_the_root_is_not_served(tmp_path):
    with _client(tmp_path) as client:
        assert client.get("/").status_code == 404
        assert client.get("/api/health").status_code == 200


def test_index_assets_and_spa_fallback(tmp_path, dist):
    with _client(tmp_path, static_dir=dist) as client:
        root = client.get("/")
        assert root.status_code == 200 and root.text == INDEX
        assert root.headers["content-type"].startswith("text/html")
        assert root.headers["cache-control"] == "no-cache"

        asset = client.get("/assets/index-abc123.js")
        assert asset.status_code == 200 and asset.text == "console.log(1)"
        assert "immutable" in asset.headers["cache-control"]
        assert client.get("/favicon.svg").text == "<svg/>"

        # client-side routes survive a reload
        for path in ("/conversations/abc", "/hubs", "/some/deep/route"):
            response = client.get(path)
            assert response.status_code == 200 and response.text == INDEX, path


def test_missing_files_and_unknown_api_paths_stay_404(tmp_path, dist):
    with _client(tmp_path, static_dir=dist) as client:
        assert client.get("/assets/old-hash.js").status_code == 404
        for path in ("/api", "/api/", "/api/nope", "/api/conversations/x/unknown"):
            response = client.get(path)
            assert response.status_code == 404, path
            assert response.json() == {"detail": "Not Found"}


def test_api_routes_are_unchanged_with_static_dir(tmp_path, dist):
    with _client(tmp_path, static_dir=dist) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        hubs = client.get("/api/hubs")
        assert hubs.status_code == 200 and isinstance(hubs.json(), list) and hubs.json()
        created = client.post("/api/conversations", json={"title": "t"})
        assert created.status_code == 201
        assert client.get("/api/conversations/does-not-exist").status_code == 404
        # POST to a non-API path is not swallowed by the GET-only catch-all
        assert client.post("/anything").status_code == 405


def test_path_traversal_is_not_served(tmp_path, dist):
    with _client(tmp_path, static_dir=dist) as client:
        for path in ("/..%2Fsecret.txt", "/assets/..%2F..%2Fsecret.txt", "/%2e%2e/secret.txt"):
            response = client.get(path)
            assert "outside the static dir" not in response.text, path


def test_openapi_schema_is_identical_with_static_dir(tmp_path, dist):
    plain = create_app(Settings(db_path=tmp_path / "a.db")).openapi()
    served = create_app(Settings(db_path=tmp_path / "b.db", static_dir=dist)).openapi()
    assert plain == served
    assert "/{path}" not in served["paths"]


def test_static_dir_without_index_fails_fast(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(RuntimeError, match="index.html"):
        create_app(Settings(db_path=tmp_path / "t.db", static_dir=tmp_path / "empty"))


# ----------------------------------------------------------------- request size limit


def test_oversized_request_body_gets_413(tmp_path):
    with _client(tmp_path, max_request_bytes=1024) as client:
        assert client.post("/api/conversations", json={"title": "ok"}).status_code == 201
        big = client.post(
            "/api/conversations", content=b"x" * 2048, headers={"Content-Type": "application/json"}
        )
        assert big.status_code == 413


def test_body_without_declared_length_gets_411(tmp_path):
    def chunks():
        yield b'{"title": "chunked"}'

    with _client(tmp_path) as client:
        response = client.post(
            "/api/conversations", content=chunks(), headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 411


def test_default_limit_admits_the_largest_message(tmp_path):
    """MessageRequest.text allows 2000 characters; the 64 KiB default leaves ample room."""
    assert Settings().max_request_bytes >= 4 * 2000 + 1024


# ----------------------------------------------------------------- optional access gate


def test_access_gate_is_off_by_default(tmp_path, dist):
    with _client(tmp_path, static_dir=dist) as client:
        assert client.get("/").status_code == 200
        assert client.get("/api/hubs").status_code == 200


def test_access_gate_requires_the_token(tmp_path, dist):
    with _client(tmp_path, static_dir=dist, access_token=TOKEN) as client:
        for path in ("/", "/api/hubs", "/api/conversations", "/assets/index-abc123.js"):
            denied = client.get(path)
            assert denied.status_code == 401, path
            assert denied.headers["www-authenticate"].startswith("Basic ")
            assert TOKEN not in denied.text
        assert client.get("/api/hubs", headers=_basic("wrong")).status_code == 401
        assert client.get("/api/hubs", headers={"Authorization": "Basic !!notbase64"}).status_code == 401
        assert client.get("/api/hubs", headers={"Authorization": f"Token {TOKEN}"}).status_code == 401

        assert client.get("/", headers=_basic(TOKEN)).text == INDEX
        assert client.get("/api/hubs", headers=_basic(TOKEN, user="")).status_code == 200
        assert client.get("/api/hubs", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200


def test_health_stays_open_for_platform_checks(tmp_path):
    with _client(tmp_path, access_token=TOKEN) as client:
        assert client.get("/api/health").status_code == 200


# ----------------------------------------------------------------- API docs switch


def test_api_docs_can_be_turned_off(tmp_path):
    with _client(tmp_path) as client:
        assert client.get("/docs").status_code == 200
    with _client(tmp_path, api_docs=False) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 404, path
    # the schema used by `export-openapi` is still generated
    assert "/api/health" in create_app(Settings(db_path=tmp_path / "x.db", api_docs=False)).openapi()["paths"]


# ----------------------------------------------------------------- settings


def test_deployment_settings_from_env(tmp_path):
    s = load_settings(
        {
            "STATIC_DIR": str(tmp_path),
            "ACCESS_TOKEN": TOKEN,
            "API_DOCS": "false",
            "MAX_REQUEST_BYTES": "4096",
        },
        env_file=tmp_path / "missing.env",
    )
    assert s.static_dir == tmp_path
    assert s.access_token is not None and s.access_token.get_secret_value() == TOKEN
    assert s.api_docs is False
    assert s.max_request_bytes == 4096
    shown = s.redacted()
    assert shown["access_token"] == "***configured***"
    assert TOKEN not in repr(s) and TOKEN not in str(shown)


def test_deployment_defaults_keep_local_development_unchanged(tmp_path):
    s = load_settings({}, env_file=tmp_path / "missing.env")
    assert s.static_dir is None and s.access_token is None and s.api_docs is True


# ----------------------------------------------------------------- Render Blueprint (M9c)

RENDER_YAML = Path(__file__).resolve().parents[2] / "render.yaml"


def _render_env() -> dict[str, list[str]]:
    """envVars of render.yaml as key -> its other lines (stdlib only: PyYAML is not a dependency)."""
    env: dict[str, list[str]] = {}
    current = None
    for raw in RENDER_YAML.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("- key: "):
            current = line.removeprefix("- key: ")
            env[current] = []
        elif current and line and not line.startswith("#"):
            env[current].append(line)
    return env


def test_render_blueprint_declares_the_service_and_no_secret_values():
    text = RENDER_YAML.read_text(encoding="utf-8")
    for line in (
        "- type: web",
        "runtime: docker",
        "region: frankfurt",
        "dockerfilePath: ./Dockerfile",
        'autoDeployTrigger: "off"',
        "healthCheckPath: /api/health",
        "name: data",
        "mountPath: /data",
        "sizeGB: 1",
    ):
        assert f"\n    {line}\n" in text or f"\n      {line}\n" in text or f"\n  {line}\n" in text, line
    assert text.count("- type:") == 1  # exactly one service
    assert "autoDeploy:" not in text  # Render rejects the deprecated key alongside autoDeployTrigger
    env = _render_env()
    assert env["GOOGLE_API_KEY"] == ["sync: false"] and env["ACCESS_TOKEN"] == ["sync: false"]
    assert env["MODEL_ID"] == ["value: google:gemini-3.6-flash"] and env["THINKING_LEVEL"] == ["value: LOW"]
    assert env["DB_PATH"] == ["value: /data/app.db"] and env["REQUIRE_ACCESS_TOKEN"] == ['value: "true"']
    dockerfile = (RENDER_YAML.parent / "Dockerfile").read_text(encoding="utf-8")
    (static,) = env["STATIC_DIR"]
    assert f"STATIC_DIR={static.removeprefix('value: ')}" in dockerfile
    assert env["API_DOCS"] == ['value: "false"']


def test_the_image_includes_the_alert_rules():
    """D70: the alert rules file must be in the build context and copied next to the app (BACKEND_DIR)."""
    root = Path(__file__).resolve().parents[2]
    assert "!backend/alerts.json" in (root / ".dockerignore").read_text(encoding="utf-8")
    assert "COPY backend/alerts.json ./alerts.json" in (root / "Dockerfile").read_text(encoding="utf-8")
