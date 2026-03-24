"""System REST endpoints.

Provides health check, configuration retrieval, and configuration updates.

Validates: Requirements 3.4, 19.1
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_role
from api.errors import ErrorResponse, NotFoundError
from api.models import SystemConfigModel


async def _get_db_session(request: Request) -> AsyncSession:
    """Yield a database session from the app-level session factory."""
    async with request.app.state.session_factory() as session:
        yield session


router = APIRouter(prefix="/api/v1/system", tags=["system"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class HealthResponse(BaseModel):
    """System health status."""

    status: str = Field(..., description="Overall system status", examples=["healthy"])
    database: str = Field(..., description="Database connectivity status", examples=["healthy"])
    timestamp: str = Field(..., description="Current server timestamp (ISO 8601)", examples=["2024-06-15T10:30:00Z"])


class ConfigEntryResponse(BaseModel):
    """A single system configuration entry."""

    key: str = Field(..., description="Configuration key", examples=["notifications.enabled"])
    value: Any = Field(..., description="Configuration value (JSON)", examples=[True])
    updated_at: Optional[datetime] = Field(None, description="Last update timestamp", examples=["2024-06-15T10:30:00Z"])

    model_config = {"from_attributes": True}


class ConfigListResponse(BaseModel):
    """List of all system configuration entries."""

    items: List[ConfigEntryResponse] = Field(..., description="List of configuration entries")
    total: int = Field(..., description="Total number of configuration entries", examples=[5])


class ConfigUpdateRequest(BaseModel):
    """Request body for updating a configuration entry."""

    key: str = Field(..., description="Configuration key", examples=["notifications.enabled"])
    value: Any = Field(..., description="Configuration value (JSON)", examples=[True])


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Health check",
    description="Check system health including database connectivity. No authentication required.",
)
async def health_check(
    request: Request,
    session: AsyncSession = Depends(_get_db_session),
) -> HealthResponse:
    """System health status including database connectivity.

    Returns 'healthy' when all components are operational, or 'degraded'
    when the database is unreachable.
    """
    db_status = "healthy"
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        db_status = "unhealthy"

    return HealthResponse(
        status="healthy" if db_status == "healthy" else "degraded",
        database=db_status,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


@router.get(
    "/config",
    response_model=ConfigListResponse,
    summary="Get configuration",
    description="Retrieve all system configuration entries.",
)
async def get_config(
    session: AsyncSession = Depends(_get_db_session),
) -> ConfigListResponse:
    """Get all system configuration entries."""
    result = await session.execute(select(SystemConfigModel))
    items = result.scalars().all()
    return ConfigListResponse(
        items=[
            ConfigEntryResponse(key=c.key, value=c.value, updated_at=c.updated_at)
            for c in items
        ],
        total=len(items),
    )


@router.put(
    "/config",
    response_model=ConfigEntryResponse,
    summary="Update configuration",
    description="Create or update a system configuration entry. Requires admin role authentication.",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient permissions (admin only)"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
async def update_config(
    body: ConfigUpdateRequest,
    session: AsyncSession = Depends(_get_db_session),
    _user=Depends(require_role("admin")),
) -> ConfigEntryResponse:
    """Update a system configuration entry (admin only).

    Creates the entry if it doesn't exist, updates it otherwise.
    Requires Bearer token or API key with admin role.
    """
    result = await session.execute(
        select(SystemConfigModel).where(SystemConfigModel.key == body.key)
    )
    entry = result.scalar_one_or_none()
    now = datetime.now(timezone.utc)

    if entry is None:
        entry = SystemConfigModel(key=body.key, value=body.value, updated_at=now)
        session.add(entry)
    else:
        entry.value = body.value
        entry.updated_at = now

    await session.commit()
    await session.refresh(entry)
    return ConfigEntryResponse(key=entry.key, value=entry.value, updated_at=entry.updated_at)
