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
from pydantic import ValidationError

from app import __version__, presentation, store
from app.agent import INTERRUPTED_RUN_ERROR, run_question
from app.alerts import AlertChecker, load_rules
from app.config import Settings, load_settings
from app.contracts import (
    AlertCheckResult,
    AlertsView,
    Conversation,
    ConversationDetail,
    ConversationSummary,
    CreateConversationRequest,
    CreateHubRequest,
    HealthResponse,
    Hub,
    HubValidation,
    MessageRequest,
    ProgressView,
    RenameConversationRequest,
    ResolveHubRequest,
    ResolveHubResponse,
    RunView,
    TableComponent,
    UpdateHubRequest,
    ValidateHubRequest,
)
from app.hubs import (
    HubRegistry,
    HubRejectedError,
    HubResolver,
    HubService,
    HubStateError,
    InvalidHubNameError,
    InvalidQueryError,
    UnknownHubError,
    WeatherAvailabilityCheck,
    availability_probe,
)
from app.sources import SourceError, SourceHttp, Transport
from app.sources.fema import FemaClient
from app.sources.geocoding import GeocodingClient
from app.sources.openmeteo import OpenMeteoClient
from app.web import RequestGuard, mount_frontend


def create_app(
    settings: Settings | None = None,
    *,
    model: Any = None,
    transport: Transport | None = None,
    registry: HubRegistry | None = None,
    weather_availability: WeatherAvailabilityCheck | None = None,
) -> FastAPI:
    """`model=None` uses the configured Gemini model; tests pass a FunctionModel.

    The hub registry is backed by the `hubs` table (seeded from hubs.json on first start); an injected
    `registry` replaces it for the agent only (tests with large synthetic networks)."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        s = app.state.settings
        await anyio.to_thread.run_sync(store.init_db, s.db_path)
        # [M9, D72] runs cut off by a crash or restart end as failed (readable message), not "running" forever
        await anyio.to_thread.run_sync(
            store.fail_interrupted_runs, s.db_path, INTERRUPTED_RUN_ERROR.model_dump_json()
        )
        http = SourceHttp(
            s.db_path,
            timeout_s=s.source_timeout_s,
            max_retries=s.source_max_retries,
            concurrency=s.source_concurrency,
            max_retry_wait_s=s.source_max_retry_wait_s,
            transport=transport,
        )
        app.state.fema = FemaClient(http)
        app.state.weather = OpenMeteoClient(http)
        # ----- hub management (M7): onboarding uses M3's Open-Meteo availability probe
        resolver = HubResolver(
            GeocodingClient(http),
            app.state.fema,
            weather_availability or availability_probe(app.state.weather, s),
        )
        app.state.hub_service = await anyio.to_thread.run_sync(HubService.open, s.db_path, resolver)
        # Active hubs reach the agent catalog automatically: the agent reads this same registry object.
        app.state.registry = registry or app.state.hub_service.registry
        # ----- alerts (D70): rules validated at startup; the checker shares the clients, cache and registry
        rules = await anyio.to_thread.run_sync(load_rules, s.alerts_file)
        app.state.alerts = AlertChecker(
            s, rules, fema=app.state.fema, weather=app.state.weather, registry=app.state.registry
        )
        yield

    cfg = settings or load_settings()
    docs = cfg.api_docs  # off in the container (docs/deploy.md); the schema itself is unchanged
    app = FastAPI(
        title="AI Weather Risk Analyst API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.settings = cfg
    token = cfg.access_token.get_secret_value() if cfg.access_token else None
    app.add_middleware(
        RequestGuard,
        max_request_bytes=cfg.max_request_bytes,
        access_token=token or None,
        require_token=cfg.require_access_token,
    )

    @app.get("/api/health", response_model=HealthResponse)
    def health(request: Request) -> HealthResponse:
        s: Settings = request.app.state.settings
        return HealthResponse(
            status="ok",
            version=__version__,
            model_id=s.model_id,
            api_key_configured=s.api_key_configured,
            access=s.access_mode,
        )

    @app.get("/api/hubs", response_model=list[Hub])
    def list_hubs(request: Request, include_archived: bool = False) -> list[Hub]:
        registry: HubRegistry = request.app.state.registry
        return registry.list_all() if include_archived else registry.list_active()

    # ----------------------------------------------------------------- hub management (M7, D26)

    @app.post("/api/hubs/resolve", response_model=ResolveHubResponse)
    async def resolve_hub(body: ResolveHubRequest, request: Request) -> ResolveHubResponse:
        """Location candidates for a place, street address or 'lat, lon'. Never auto-selects."""
        try:
            return await request.app.state.hub_service.resolver.resolve_candidates(body.query)
        except InvalidQueryError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        except SourceError as exc:
            raise HTTPException(status_code=503, detail=f"Location search is unavailable: {exc}") from None

    @app.post("/api/hubs/validate", response_model=HubValidation)
    async def validate_hub(body: ValidateHubRequest, request: Request) -> HubValidation:
        """Run every validation check for a selected candidate; stores nothing."""
        try:
            return await request.app.state.hub_service.validate(body.candidate, body.hub_id)
        except UnknownHubError:
            raise HTTPException(status_code=404, detail="Hub not found") from None

    @app.post("/api/hubs", response_model=Hub, status_code=201)
    async def create_hub(body: CreateHubRequest, request: Request) -> Hub:
        """Re-validate the selected candidate on the server, then activate it as revision 1."""
        try:
            return await request.app.state.hub_service.create(body)
        except (HubRejectedError, InvalidHubNameError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    @app.patch("/api/hubs/{hub_id}", response_model=Hub)
    async def update_hub(hub_id: str, body: UpdateHubRequest, request: Request) -> Hub:
        """Rename and/or relocate (re-validated). Each change creates a new revision."""
        try:
            return await request.app.state.hub_service.update(hub_id, body)
        except UnknownHubError:
            raise HTTPException(status_code=404, detail="Hub not found") from None
        except HubStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except (HubRejectedError, InvalidHubNameError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    @app.delete("/api/hubs/{hub_id}", response_model=Hub)
    async def archive_hub(hub_id: str, request: Request) -> Hub:
        """Archive the hub (never deleted): earlier evidence and revisions are unchanged."""
        try:
            return await request.app.state.hub_service.archive(hub_id)
        except UnknownHubError:
            raise HTTPException(status_code=404, detail="Hub not found") from None
        except HubStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None

    @app.post("/api/hubs/{hub_id}/restore", response_model=Hub)
    async def restore_hub(hub_id: str, request: Request) -> Hub:
        """Reactivate an archived hub under the same id as a new revision (D44). The stored location is
        re-validated first (FEMA record, weather availability); earlier evidence is unchanged."""
        try:
            return await request.app.state.hub_service.restore(hub_id)
        except UnknownHubError:
            raise HTTPException(status_code=404, detail="Hub not found") from None
        except HubStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except HubRejectedError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    # ----------------------------------------------------------------- alerts (D70, bonus A1)

    @app.post("/api/alerts/check", response_model=AlertCheckResult)
    async def check_alerts(request: Request) -> AlertCheckResult:
        """Run every alert rule now (deterministic engine, no LLM) and return the new alerts. Also the inbound
        webhook for an external scheduler. Single-flight: a check requested while one runs joins it."""
        return await request.app.state.alerts.check()

    @app.get("/api/alerts", response_model=AlertsView)
    async def list_alerts(request: Request, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> AlertsView:
        """The rules with their last check and last good snapshot, and the latest alerts (newest first)."""
        return await anyio.to_thread.run_sync(request.app.state.alerts.view, limit)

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
        gone = HTTPException(status_code=404, detail="Conversation not found (deleted during the analysis)")
        try:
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
        except (store.RunMissingError, presentation.RunNotFoundError):
            # D40 (proposed, option b): the conversation was deleted while this question ran. The delete
            # stands; the run is gone with it, so there is no RunView to return.
            raise gone from None

    @app.get("/api/conversations/{conversation_id}/progress", response_model=ProgressView)
    async def get_progress(conversation_id: str, request: Request) -> ProgressView:
        """[M12, D74 U21] The steps the conversation's running run has recorded so far, polled by the UI while
        `POST …/messages` is pending. Read-only: it never changes or streams the run, and carries no model
        text or result values."""
        state = request.app.state
        names = {h.hub_id: h.name for h in state.registry.list_all()}
        view = await anyio.to_thread.run_sync(
            presentation.build_progress, state.settings.db_path, conversation_id, names
        )
        if view is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return view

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

    if cfg.static_dir is not None:
        mount_frontend(app, cfg.static_dir)  # last: the catch-all must not shadow any API route
    return app


app = create_app()
