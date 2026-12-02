"""FastAPI application (HTTP routes and error mapping only).

`create_app()` takes optional injections (settings, model, HTTP transport) so tests run the real stack
offline: a temporary database, a FunctionModel and an httpx MockTransport.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import anyio
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import ValidationError

from app import __version__, presentation, store
from app.agent import run_question
from app.config import Settings, load_settings
from app.contracts import (
    Conversation,
    CreateConversationRequest,
    HealthResponse,
    Hub,
    MessageRequest,
    RunView,
    TableComponent,
)
from app.hubs import HubRegistry, load_registry
from app.sources import SourceHttp, Transport
from app.sources.fema import FemaClient
from app.sources.openmeteo import OpenMeteoClient


def create_app(
    settings: Settings | None = None,
    *,
    model: Any = None,
    transport: Transport | None = None,
    registry: HubRegistry | None = None,
) -> FastAPI:
    """`model=None` uses the configured Gemini model; tests pass a FunctionModel."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        s = app.state.settings
        await anyio.to_thread.run_sync(store.init_db, s.db_path)
        http = SourceHttp(
            s.db_path,
            timeout_s=s.source_timeout_s,
            max_retries=s.source_max_retries,
            concurrency=s.source_concurrency,
            transport=transport,
        )
        app.state.fema = FemaClient(http)
        app.state.weather = OpenMeteoClient(http)
        app.state.registry = registry or load_registry()
        yield

    app = FastAPI(title="AI Weather Risk Analyst API", version=__version__, lifespan=lifespan)
    app.state.settings = settings or load_settings()

    @app.get("/api/health", response_model=HealthResponse)
    def health(request: Request) -> HealthResponse:
        s: Settings = request.app.state.settings
        return HealthResponse(
            status="ok", version=__version__, model_id=s.model_id, api_key_configured=s.api_key_configured
        )

    @app.get("/api/hubs", response_model=list[Hub])
    def list_hubs(request: Request) -> list[Hub]:
        return request.app.state.registry.list_active()

    @app.post("/api/conversations", response_model=Conversation, status_code=201)
    async def create_conversation(
        request: Request, body: CreateConversationRequest | None = None
    ) -> Conversation:
        title = (body.title if body and body.title else None) or "New conversation"
        row = await anyio.to_thread.run_sync(
            store.create_conversation, request.app.state.settings.db_path, title
        )
        return Conversation.model_validate(row.__dict__)

    @app.post("/api/conversations/{conversation_id}/messages", response_model=RunView)
    async def post_message(conversation_id: str, body: MessageRequest, request: Request) -> RunView:
        """Synchronous in M1: returns the finished run (complete, partial or failed)."""
        state = request.app.state
        db_path = state.settings.db_path
        if await anyio.to_thread.run_sync(store.get_conversation, db_path, conversation_id) is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        run_id = await run_question(
            conversation_id=conversation_id,
            text=body.text,
            settings=state.settings,
            db_path=db_path,
            registry=state.registry,
            fema=state.fema,
            model=model,
            weather=state.weather,
        )
        return await anyio.to_thread.run_sync(presentation.build_run_view, db_path, run_id)

    @app.get(
        "/api/conversations/{conversation_id}/evidence/{evidence_id}.csv",
        response_class=Response,
        responses={200: {"content": {"text/csv": {}}, "description": "The component's view as CSV"}},
    )
    async def evidence_csv(
        conversation_id: str, evidence_id: str, request: Request, view: str | None = None
    ) -> Response:
        """CSV of one evidence item with the same view options as the component (§5.7). `view` is the
        component JSON from `csv_url`; without it the whole matrix is exported."""
        try:
            component = (
                TableComponent.model_validate_json(view) if view else TableComponent(evidence_id=evidence_id)
            )
        except ValidationError:
            raise HTTPException(status_code=422, detail="Invalid view") from None
        if component.evidence_id != evidence_id:
            raise HTTPException(status_code=422, detail="The view refers to another evidence id")
        db_path = request.app.state.settings.db_path
        text = await anyio.to_thread.run_sync(presentation.evidence_csv, db_path, conversation_id, component)
        if text is None:
            raise HTTPException(status_code=404, detail="Evidence not found in this conversation")
        return Response(
            content="\ufeff" + text,  # BOM so spreadsheet apps read UTF-8
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{evidence_id}.csv"'},
        )

    return app


app = create_app()
