"""FastAPI application factory for the BirdNET API backend.

Provides ``create_app()`` which builds a fully-configured FastAPI instance
with CORS, request logging, error handlers, and database lifecycle management.
"""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from birdnet_shared.logging import get_logger, setup_logging, correlation_id_var

from api.database import Base, create_engine, create_session_factory
from api.errors import AppError, ErrorDetail, ErrorResponse
from api.routes.detections import router as detections_router
from api.routes.listeners import router as listeners_router
from api.routes.species import router as species_router
from api.routes.stats import router as stats_router
from api.routes.system import router as system_router
from api.websocket import ConnectionManager, router as ws_router

logger = get_logger(__name__)


def create_app(
    database_url: str = "sqlite+aiosqlite:///:memory:",
    cors_origins: Optional[list[str]] = None,
    log_level: str = "INFO",
) -> FastAPI:
    """Build and return a configured FastAPI application.

    Args:
        database_url: Async database URL (SQLite or PostgreSQL).
        cors_origins: Allowed CORS origins. Defaults to ``["*"]``.
        log_level: Logging level string.

    Returns:
        A ready-to-run FastAPI instance.
    """
    setup_logging("api", level=log_level)

    if cors_origins is None:
        cors_origins = ["*"]

    # --- lifespan -----------------------------------------------------------

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Startup: create engine + tables. Shutdown: dispose engine."""
        engine = create_engine(database_url)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.ws_manager = ConnectionManager()
        logger.info("Database engine created", extra={"context": {"url": database_url}})
        yield
        await engine.dispose()
        logger.info("Database engine disposed")

    app = FastAPI(
        title="BirdNET API",
        description=(
            "REST API for the Modular BirdNET bird detection system. "
            "Provides endpoints for managing detections, listeners, species data, "
            "statistics, system configuration, and real-time WebSocket updates."
        ),
        version="0.1.0",
        docs_url="/docs",
        openapi_url="/openapi.json",
        lifespan=lifespan,
        swagger_ui_parameters={"persistAuthorization": True},
        openapi_tags=[
            {
                "name": "detections",
                "description": "CRUD operations for bird detections including audio clips and spectrograms.",
            },
            {
                "name": "listeners",
                "description": "Registration, heartbeat, and management of audio listener devices.",
            },
            {
                "name": "species",
                "description": "Read-only access to species data and associated bird images.",
            },
            {
                "name": "statistics",
                "description": "Detection statistics, species diversity metrics, and hourly activity patterns.",
            },
            {
                "name": "system",
                "description": "Health checks, system configuration, and administrative operations.",
            },
            {
                "name": "websocket",
                "description": "Real-time detection updates via WebSocket connections.",
            },
        ],
    )

    # --- CORS ---------------------------------------------------------------

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # --- request logging middleware -----------------------------------------

    @app.middleware("http")
    async def request_logging_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", uuid.uuid4().hex)
        request.state.request_id = request_id
        token = correlation_id_var.set(request_id)

        start = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = (time.monotonic() - start) * 1000
            logger.error(
                "Request failed",
                extra={
                    "context": {
                        "method": request.method,
                        "path": request.url.path,
                        "duration_ms": round(duration_ms, 2),
                        "request_id": request_id,
                    }
                },
            )
            raise
        finally:
            correlation_id_var.reset(token)

        duration_ms = (time.monotonic() - start) * 1000
        logger.info(
            "Request completed",
            extra={
                "context": {
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round(duration_ms, 2),
                    "request_id": request_id,
                }
            },
        )
        response.headers["X-Request-ID"] = request_id
        return response

    # --- error handlers -----------------------------------------------------

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        body = ErrorResponse(
            error=ErrorDetail(
                code=exc.code,
                message=exc.message,
                details=exc.details,
                request_id=request_id,
            )
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        body = ErrorResponse(
            error=ErrorDetail(
                code="VALIDATION_ERROR",
                message="Request validation failed",
                details={"errors": exc.errors()},
                request_id=request_id,
            )
        )
        return JSONResponse(status_code=422, content=body.model_dump())

    @app.exception_handler(404)
    async def not_found_handler(request: Request, _exc) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        body = ErrorResponse(
            error=ErrorDetail(
                code="NOT_FOUND",
                message=f"Path {request.url.path} not found",
                request_id=request_id,
            )
        )
        return JSONResponse(status_code=404, content=body.model_dump())

    @app.exception_handler(500)
    async def internal_error_handler(request: Request, _exc) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        body = ErrorResponse(
            error=ErrorDetail(
                code="INTERNAL_ERROR",
                message="An unexpected error occurred",
                request_id=request_id,
            )
        )
        return JSONResponse(status_code=500, content=body.model_dump())

    # --- dependency: database session ---------------------------------------

    async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
        async with app.state.session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = get_db_session

    # --- routes -------------------------------------------------------------

    app.include_router(detections_router)
    app.include_router(listeners_router)
    app.include_router(species_router)
    app.include_router(stats_router)
    app.include_router(system_router)
    app.include_router(ws_router)

    return app
