"""FastAPI application (HTTP routes and error mapping only).

`create_app()` takes optional injections (settings, model, HTTP transport) so tests run the real stack
offline: a temporary database, a FunctionModel and an httpx MockTransport.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

import anyio
from fastapi import FastAPI, HTTPException, Query, Request, Response

from app import __version__, presentation, store
from app.agent import run_question
from app.config import Settings, load_settings
from app.contracts import (
    Conversation,
    ConversationDetail,
    ConversationSummary,
    CreateConversationRequest,
    HealthResponse,
    Hub,
    MessageRequest,
    RenameConversationRequest,
    RunView,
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

    # ----- conversations (M4): sidebar list, resume, rename, delete. 404 for unknown ids.

    @app.get("/api/conversations", response_model=list[ConversationSummary])
    async def list_conversations(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[ConversationSummary]:
        """Newest activity first."""
        rows = await anyio.to_thread.run_sync(
            store.list_conversations, request.app.state.settings.db_path, limit, offset
        )
        return [ConversationSummary.model_validate(r.__dict__) for r in rows]

    @app.get("/api/conversations/{conversation_id}", response_model=ConversationDetail)
    async def get_conversation(conversation_id: str, request: Request) -> ConversationDetail:
        """The conversation with every run as a RunView, in order (resume after a reload)."""
        detail = await anyio.to_thread.run_sync(
            presentation.build_conversation_detail, request.app.state.settings.db_path, conversation_id
        )
        if detail is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return detail

    @app.patch("/api/conversations/{conversation_id}", response_model=Conversation)
    async def rename_conversation(
        conversation_id: str, body: RenameConversationRequest, request: Request
    ) -> Conversation:
        row = await anyio.to_thread.run_sync(
            store.rename_conversation, request.app.state.settings.db_path, conversation_id, body.title
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return Conversation.model_validate(row.__dict__)

    @app.delete("/api/conversations/{conversation_id}", status_code=204)
    async def delete_conversation(conversation_id: str, request: Request) -> Response:
        """Removes the conversation, its runs and their events (trace and evidence). The source cache and
        other conversations are untouched."""
        deleted = await anyio.to_thread.run_sync(
            store.delete_conversation, request.app.state.settings.db_path, conversation_id
        )
        if not deleted:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return Response(status_code=204)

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

    return app


app = create_app()
