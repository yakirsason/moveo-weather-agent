"""The committed OpenAPI schema (input of the frontend type generator) must match the backend."""

import json

from app.cli import OPENAPI_FILE
from app.config import Settings
from app.main import create_app


def test_frontend_openapi_schema_is_current(tmp_path):
    current = create_app(Settings(db_path=tmp_path / "t.db")).openapi()
    committed = json.loads(OPENAPI_FILE.read_text(encoding="utf-8"))
    assert committed == current, (
        "Run `python -m app.cli export-openapi` (backend) then `npm run gen:api` (frontend)"
    )
