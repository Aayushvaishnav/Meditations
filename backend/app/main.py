from __future__ import annotations

import asyncio
import hmac
import math
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.webhooks import capture as webhook_capture  # noqa: F401 — registers SQLAlchemy hooks
from app.webhooks.router import router as webhook_router
from app import db
from app.config import get_app_settings
from app.routers import (
    agents,
    ai_settings,
    backup,
    data_export,
    focus,
    habits,
    insights,
    journal,
    lists,
    preferences,
    scores,
    search,
    tasks,
    time_blocks,
    calendar,
    calendar_connections,
    calendar_imports,
)


@asynccontextmanager
async def lifespan(application: FastAPI):
    if not db.engine_initialized():  # tests pre-initialise an in-memory engine
        settings = get_app_settings()
        db.init_engine(f"sqlite+aiosqlite:///{settings.journal_db_path}")
    worker = None
    calendar_worker = None
    webhook_worker = None
    backfill_worker = None
    try:
        await db.init_db()
        from app.calendar_sync.connections import require_verification_on_startup
        from app.calendar_sync.dependencies import create_manager

        application.state.calendar_connection_manager = create_manager(db.get_engine())
        async with db.get_sessionmaker()() as session:
            await require_verification_on_startup(session)
        from app import search

        async def _run_startup_backfill() -> None:
            try:
                async with db.get_sessionmaker()() as session:
                    await search.backfill_missing(session)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — background backfill must not crash the server
                pass

        # In-memory StaticPool tests share a single connection; run backfill inline
        # there to avoid concurrent connection contention, and in the background for file DBs.
        if db._is_memory(str(db.get_engine().url)):
            async with db.get_sessionmaker()() as session:
                await search.backfill_missing(session)
        else:
            backfill_worker = asyncio.create_task(_run_startup_backfill())
        if get_app_settings().journal_scheduled_reviews:
            from app.review_scheduler import serve

            worker = asyncio.create_task(serve(db.get_sessionmaker()))
        from app.calendar_sync.queue_worker import QueueWorker, serve as serve_calendar

        application.state.calendar_queue_worker = QueueWorker(
            db.get_sessionmaker(), application.state.calendar_connection_manager,
        )

        calendar_worker = asyncio.create_task(serve_calendar(
            db.get_sessionmaker(), application.state.calendar_connection_manager,
            worker=application.state.calendar_queue_worker,
        ))
        from app.webhooks.service import create_service, serve as serve_webhooks

        application.state.webhook_service = create_service(db.get_engine(), db.get_sessionmaker())
        webhook_worker = asyncio.create_task(serve_webhooks(application.state.webhook_service))
        yield
    finally:
        workers = [
            task
            for task in (backfill_worker, worker, calendar_worker, webhook_worker)
            if task is not None
        ]
        for task in workers:
            task.cancel()
        try:
            await asyncio.gather(*workers, return_exceptions=True)
        finally:
            from app.search import shutdown_embeddings

            try:
                await shutdown_embeddings()
            finally:
                await db.dispose_engine()


app = FastAPI(title="Journal API", version="0.1.0", lifespan=lifespan)


def _sanitize_json_value(value: object) -> object:
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {k: _sanitize_json_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_json_value(v) for v in value]
    return value


@app.exception_handler(RequestValidationError)
async def _validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": _sanitize_json_value(jsonable_encoder(exc.errors()))},
    )

_TAURI_ORIGINS = (
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
)
_LOCALHOST_ORIGIN_RE = re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$")
_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _extract_host(raw_host: str) -> str:
    host = raw_host.strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        end = host.find("]")
        if end != -1:
            return host[1:end]
        return host
    return host.split(":", 1)[0]


def _is_allowed_origin(origin: str, *, allow_localhost: bool) -> bool:
    if not origin:
        return False
    if origin in _TAURI_ORIGINS:
        return True
    if allow_localhost and _LOCALHOST_ORIGIN_RE.match(origin):
        return True
    return False


class DynamicTrustedHostMiddleware:
    """Rejects requests with unexpected Host headers (DNS rebinding defense)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            settings = get_app_settings()
            allowed_fn = getattr(settings, "allowed_hosts_list", None)
            allowed = allowed_fn() if callable(allowed_fn) else ["127.0.0.1", "localhost", "testserver", "::1"]
            if "*" not in allowed:
                raw_host = ""
                for key, value in scope.get("headers", ()):
                    if key == b"host":
                        raw_host = value.decode("latin-1")
                        break
                host = _extract_host(raw_host)
                if host not in allowed:
                    response = PlainTextResponse("Invalid host header", status_code=400)
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)


class DynamicCORSMiddleware:
    """Switches between dev (localhost allowed) and packaged (Tauri-only) CORS."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app
        self._dev = CORSMiddleware(
            app,
            allow_origins=list(_TAURI_ORIGINS),
            allow_origin_regex=_LOCALHOST_ORIGIN_RE.pattern,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        self._prod = CORSMiddleware(
            app,
            allow_origins=list(_TAURI_ORIGINS),
            allow_methods=["*"],
            allow_headers=["*"],
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        allow_local = getattr(get_app_settings(), "journal_allow_localhost_cors", True)
        delegate = self._dev if allow_local else self._prod
        await delegate(scope, receive, send)


class ApiSecurityMiddleware:
    """Enforces per-launch Bearer auth (when configured) and CSRF Sec-Fetch-Site checks."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        path = scope.get("path", "")
        if method == "OPTIONS" or (method == "GET" and path == "/api/health") or not path.startswith("/api/"):
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v.decode("latin-1") for k, v in scope.get("headers", ())}
        settings = get_app_settings()
        token = (getattr(settings, "journal_api_token", None) or "").strip()
        authenticated = False

        if token:
            auth = headers.get(b"authorization", "")
            prefix = "Bearer "
            if not auth.startswith(prefix) or not hmac.compare_digest(auth[len(prefix):], token):
                response = JSONResponse(
                    status_code=401,
                    content={"detail": "Unauthorized"},
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
            authenticated = True

        if not authenticated and method in _STATE_CHANGING_METHODS:
            sec_fetch_site = headers.get(b"sec-fetch-site", "").strip().lower()
            if sec_fetch_site == "cross-site":
                origin = headers.get(b"origin", "").strip()
                allow_local = getattr(settings, "journal_allow_localhost_cors", True)
                if not _is_allowed_origin(origin, allow_localhost=allow_local):
                    response = JSONResponse(
                        status_code=403,
                        content={"detail": "Cross-site state-changing request blocked"},
                    )
                    await response(scope, receive, send)
                    return

        await self.app(scope, receive, send)


# Middleware order (Starlette wraps last-added outermost):
# 1. DynamicTrustedHostMiddleware (outermost: blocks bad Host before CORS/auth)
# 2. DynamicCORSMiddleware (middle: handles OPTIONS + attaches CORS headers on errors)
# 3. ApiSecurityMiddleware (inner: enforces Bearer token + CSRF check)
app.add_middleware(ApiSecurityMiddleware)
app.add_middleware(DynamicCORSMiddleware)
app.add_middleware(DynamicTrustedHostMiddleware)

for router in (
    webhook_router,
    backup.router,
    data_export.router,
    lists.router,
    tasks.router,
    time_blocks.router,
    calendar.router,
    calendar_connections.router,
    calendar_imports.router,
    focus.router,
    habits.router,
    journal.router,
    scores.router,
    ai_settings.router,
    agents.router,
    search.router,
    insights.router,
    preferences.router,
):
    app.include_router(router)


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/internal/shutdown")
async def internal_shutdown(request: Request) -> dict[str, str]:
    trigger = getattr(request.app.state, "request_shutdown", None)
    if trigger is None:
        raise HTTPException(status_code=404, detail="Shutdown endpoint is only active in sidecar mode")
    trigger()
    return {"status": "shutting_down"}
