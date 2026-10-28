"""FastAPI application entry point for the Eyot backend."""

import asyncio
import json
import os
import traceback
from contextlib import asynccontextmanager, suppress

import uvicorn
from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.db import get_session_factory
from app.core.errors import (
    ConflictError,  # noqa: F401
    EyotError,
    ForbiddenError,  # noqa: F401
    InternalError,  # noqa: F401
    NotFoundError,
    UnauthorizedError,  # noqa: F401
    ValidationError,  # noqa: F401
    error_response,
)
from app.core.event_types import SYSTEM_SHUTDOWN, SYSTEM_STARTUP
from app.core.events import emit
from app.core.logging import configure_logging
from app.core.middleware.auth import AuthMiddleware
from app.core.middleware.logging import LoggingMiddleware
from app.core.middleware.rate_limit import RateLimitMiddleware
from app.core.middleware.request_id import RequestIDMiddleware
from app.core.queue import InMemoryTaskQueue


async def _noop_handler(payload: dict) -> None:
    """No-op handler for system.noop — smoke test for the task queue."""


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown lifecycle."""
    configure_logging()

    # Task queue (in-memory; P5/P7 replaces with Redis, protocol unchanged).
    queue = InMemoryTaskQueue()
    queue.register_task("system.noop", _noop_handler)
    app.state.task_queue = queue
    await queue.start()

    # P7.5: 启动 daily_report 定时同步（P5 activation → P8 harness 消费）
    # P7.5-comprehensive-review: module-level `_pending_daily_report` would otherwise
    # prevent registration on subsequent queue instances (e.g., test lifespan re-entry).
    # Reset to None so the new queue always gets registered.
    from app.core import activation as act_mod

    act_mod._pending_daily_report = None
    act_mod._task_queue = None
    from app.core.activation import schedule_daily_report_sync

    await schedule_daily_report_sync(queue)

    # P8: supervisor registration order is load-bearing — register the
    # TaskQueue handler BEFORE enqueue (ValueError on unknown task name)
    # and start the supervisor BEFORE rehydrate (registry must exist).
    from app.core.activation_consumer import register_activation_consumer
    from app.core.continuation import idle_check_handler
    from app.core.harness_supervisor import supervisor

    queue.register_task("idle_check", idle_check_handler)
    try:
        register_activation_consumer()
        if not settings.EYOT_RUNTIME_V2_ENABLED:
            await supervisor.start()
            await queue.enqueue("idle_check", delay=0, payload={"task_queue": queue})
            async with get_session_factory()() as rehydrate_session:
                await supervisor.rehydrate(rehydrate_session)
    except Exception:
        logger.opt(exception=True).warning("Harness supervisor init failed; continuing without rehydrate")

    from app.services.lifecycle_coordinator import run_lifecycle_coordinator
    lifecycle_coordinator = asyncio.create_task(run_lifecycle_coordinator())

    upgrade_coordinator = None
    if settings.EYOT_GENE_VERSIONS_ENABLED:
        from app.services.upgrade_driver import run_upgrade_coordinator
        upgrade_coordinator = asyncio.create_task(run_upgrade_coordinator())

    runtime_coordinator = None
    if settings.EYOT_RUNTIME_V2_ENABLED:
        from app.services.runtime_coordinator import run_coordinator

        runtime_coordinator = asyncio.create_task(run_coordinator())

    # Seed BEFORE the preset registry so a missing animal (coyote) is in the
    # DB the first time spawn looks it up. Test clones skip: they are seeded
    # at the conftest template build.
    if "eyot_test" not in settings.DATABASE_URL:
        try:
            from app.core.knowledge import ensure_knowledge_seeds
            from app.core.seeds import ensure_system_seeds

            async with get_session_factory()() as s:
                await ensure_knowledge_seeds(s)
                await ensure_system_seeds(s)
        except Exception:
            logger.opt(exception=True).error("Failed to ensure system / knowledge seeds")

    if settings.EYOT_GENE_VERSIONS_ENABLED:
        from app.core.configuration_conversion import require_conversion

        async with get_session_factory()() as s:
            await require_conversion(s)

    # Load preset registry from DB after seeds so coyote (and aliases) exist.
    try:
        from app.core.preset_registry import registry

        async with get_session_factory()() as s:
            await registry.load(s)
    except Exception:
        logger.opt(exception=True).error("Failed to load preset registry")

    try:
        async with get_session_factory()() as s:
            await emit(
                SYSTEM_STARTUP,
                actor_type="system",
                payload={"env": settings.ENV},
                session=s,
            )
            await s.commit()
    except Exception:
        logger.opt(exception=True).error("Failed to emit system.startup event")

    # P11c: in K8s pod mode the backend polls the events table so handlers
    # registered on this pod also fire on events emitted by sibling pods.
    if os.environ.get("EYOT_POD_MODE", "").lower() == "true":
        try:
            from app.core.event_watcher import event_watcher

            await event_watcher.start()
        except Exception:
            logger.opt(exception=True).warning("EventWatcher start failed")

    # v4.8: brainstem scheduled-task runner (60s tick, FOR UPDATE SKIP LOCKED).
    brainstem_task: asyncio.Task[None] | None = None
    try:
        from app.core.brainstem_runner import brainstem_runner_loop

        brainstem_task = asyncio.create_task(brainstem_runner_loop())
    except Exception:
        logger.opt(exception=True).warning("Brainstem runner start failed")

    from app.services.fornix_reconciler import run_reconciler

    file_reconciler = asyncio.create_task(run_reconciler())
    yield
    file_reconciler.cancel()
    try:
        await file_reconciler
    except asyncio.CancelledError:
        pass

    if brainstem_task is not None:
        brainstem_task.cancel()
        try:
            await brainstem_task
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.opt(exception=True).warning("Brainstem runner stop failed")

    try:
        async with get_session_factory()() as s:
            await emit(
                SYSTEM_SHUTDOWN,
                actor_type="system",
                session=s,
            )
            await s.commit()
    except Exception:
        logger.opt(exception=True).error("Failed to emit system.shutdown event")

    lifecycle_coordinator.cancel()
    with suppress(asyncio.CancelledError):
        await lifecycle_coordinator
    if upgrade_coordinator:
        upgrade_coordinator.cancel()
        with suppress(asyncio.CancelledError):
            await upgrade_coordinator
    if runtime_coordinator:
        runtime_coordinator.cancel()
        try:
            await runtime_coordinator
        except asyncio.CancelledError:
            pass
    await queue.stop()

    try:
        from app.core.harness_supervisor import supervisor

        await supervisor.shutdown()
    except Exception:
        logger.opt(exception=True).warning("Supervisor shutdown failed")

    # P11c: stop EventWatcher polling task before closing K8s clients so the
    # poll loop cannot issue another DB round-trip mid-shutdown.
    if os.environ.get("EYOT_POD_MODE", "").lower() == "true":
        try:
            from app.core.event_watcher import event_watcher

            await event_watcher.stop()
        except Exception:
            logger.opt(exception=True).warning("EventWatcher stop failed")

    try:
        from app.services.k8s.client_manager import k8s_manager

        await k8s_manager.close_all()
    except Exception:
        logger.opt(exception=True).warning("K8s client manager close failed")


app = FastAPI(
    title="Eyot API",
    description="Multi-agent control studio API",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
    swagger_ui_parameters={"defaultModelsExpandDepth": -1},
    openapi_tags=[
        {"name": "Health", "description": "Liveness and readiness probes"},
        {"name": "Auth", "description": "Authentication and registration"},
        {"name": "BaseClasss", "description": "Agent preset template management"},
        {"name": "Entitys", "description": "Entity and agent cell management"},
        {"name": "Workspaces", "description": "Workspace workspace management"},
        {"name": "Instances", "description": "Instance lifecycle"},
        {"name": "Messaging", "description": "Agent messaging"},
        {"name": "CentralHub", "description": "Shared collaboration surface"},
        {"name": "Learning", "description": "Persistent learning and /distill"},
    ],
)


@app.exception_handler(EyotError)
async def eyot_error_handler(request: Request, exc: EyotError) -> JSONResponse:
    """Serialize EyotError subclasses into the standard error envelope."""
    response = error_response(exc)
    content = json.loads(response.body)
    content["request_id"] = getattr(request.state, "request_id", None)
    return JSONResponse(status_code=exc.status_code, content=content)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Convert native 404/405/etc into the standard error envelope."""
    return JSONResponse(
        status_code=exc.status_code,
        headers=exc.headers,
        content={
            "error_code": f"http.{exc.status_code}",
            "message_key": f"errors.http.{exc.status_code}",
            "message": exc.detail,
            "details": None,
            "request_id": getattr(request.state, "request_id", None),
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Convert request-schema validation failures into the standard envelope."""
    return JSONResponse(
        status_code=422,
        content={
            "error_code": "validation_error",
            "message_key": "errors.validation",
            "message": "Request validation failed",
            "details": {"errors": jsonable_encoder([
                {key: value for key, value in item.items() if key not in {"input", "ctx"}}
                for item in exc.errors()
            ])},
            "request_id": getattr(request.state, "request_id", None),
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch-all for unexpected failures; traceback leaks only in dev."""
    details = None
    if settings.ENV == "dev":
        details = {"traceback": "".join(traceback.format_list(traceback.extract_tb(exc.__traceback__)))}
    return JSONResponse(
        status_code=500,
        content={
            "error_code": "internal_error",
            "message_key": "errors.internal",
            "message": "Internal server error",
            "details": details,
            "request_id": getattr(request.state, "request_id", None),
        },
    )


if settings.ENV == "dev":
    # Permanently retained for integration tests (Todo 8) and rate-limit QA (Todo 2).
    @app.get("/api/v1/error-test")
    async def error_test() -> None:
        """Dev-only endpoint that always raises a structured 404."""
        raise NotFoundError("test.not_found", "errors.test.not_found", "Test error endpoint")


# Registration order is REVERSED vs execution order because Starlette inserts each
# middleware at stack position 0 (`user_middleware.insert(0, ...)`), so the LAST
# add_middleware call ends up outermost and executes FIRST.
# Execution order (outer → inner): RequestID → Logging → CORS → Auth → RateLimit.
# Registration call order:          RateLimit → Auth → CORS → Logging → RequestID.
app.add_middleware(RateLimitMiddleware)
app.add_middleware(AuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(LoggingMiddleware)
app.add_middleware(RequestIDMiddleware)


app.include_router(api_router)


@app.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe. Returns 200 while the process is up."""
    return {"status": "ok", "version": "1.0.0"}


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=4510, log_config=None)
