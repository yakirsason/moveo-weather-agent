"""FastAPI application (HTTP routes and error mapping only)."""

from __future__ import annotations

from fastapi import FastAPI

from app import __version__
from app.config import load_settings
from app.contracts import HealthResponse

app = FastAPI(title="AI Weather Risk Analyst API", version=__version__)


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    settings = load_settings()
    return HealthResponse(
        status="ok",
        version=__version__,
        model_id=settings.model_id,
        api_key_configured=settings.api_key_configured,
    )
