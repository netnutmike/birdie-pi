"""Listener REST endpoints.

Provides registration, heartbeat, status management, and CRUD operations
for audio listeners.

Validates: Requirements 3.3
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_role
from api.errors import ErrorResponse
from api.listener_service import ListenerService
from api.models import ListenerModel


async def _get_db_session(request: Request) -> AsyncSession:
    """Yield a database session from the app-level session factory."""
    async with request.app.state.session_factory() as session:
        yield session


router = APIRouter(prefix="/api/v1/listeners", tags=["listeners"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class ListenerCreate(BaseModel):
    """Request body for registering a new listener."""

    id: str = Field(..., description="Unique listener identifier", examples=["listener-01"])
    location: str = Field(..., description="Human-readable location name", examples=["backyard-north"])
    latitude: Optional[float] = Field(None, ge=-90, le=90, description="Latitude coordinate", examples=[40.7128])
    longitude: Optional[float] = Field(None, ge=-180, le=180, description="Longitude coordinate", examples=[-74.006])
    config: Optional[Dict[str, Any]] = Field(None, description="Optional listener configuration", examples=[{"sample_rate": 48000, "channels": 1}])


class ListenerResponse(BaseModel):
    """Serialised listener returned by the API."""

    id: str = Field(..., description="Unique listener identifier", examples=["listener-01"])
    location: str = Field(..., description="Human-readable location name", examples=["backyard-north"])
    latitude: Optional[float] = Field(None, description="Latitude coordinate", examples=[40.7128])
    longitude: Optional[float] = Field(None, description="Longitude coordinate", examples=[-74.006])
    registered_at: Optional[datetime] = Field(None, description="Registration timestamp", examples=["2024-06-15T08:00:00Z"])
    last_seen: Optional[datetime] = Field(None, description="Last heartbeat timestamp", examples=["2024-06-15T10:30:00Z"])
    status: str = Field(..., description="Listener status (active/inactive)", examples=["active"])
    config: Optional[Dict[str, Any]] = Field(None, description="Listener configuration")

    model_config = {"from_attributes": True}


class ListenerListResponse(BaseModel):
    """List of listeners."""

    items: List[ListenerResponse] = Field(..., description="List of listener records")
    total: int = Field(..., description="Total number of listeners", examples=[3])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _to_response(listener: ListenerModel) -> ListenerResponse:
    return ListenerResponse(
        id=listener.id,
        location=listener.location,
        latitude=float(listener.latitude) if listener.latitude is not None else None,
        longitude=float(listener.longitude) if listener.longitude is not None else None,
        registered_at=listener.registered_at,
        last_seen=listener.last_seen,
        status=listener.status,
        config=listener.config,
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=ListenerListResponse,
    summary="List listeners",
    description="Retrieve all registered listeners, optionally filtered by status.",
)
async def list_listeners(
    status: Optional[str] = Query(None, description="Filter by status (active/inactive)"),
    session: AsyncSession = Depends(_get_db_session),
) -> ListenerListResponse:
    """List all registered listeners."""
    svc = ListenerService(session)
    items = await svc.list_listeners(status=status)
    return ListenerListResponse(
        items=[_to_response(l) for l in items],
        total=len(items),
    )


@router.get(
    "/{listener_id}",
    response_model=ListenerResponse,
    summary="Get listener",
    description="Retrieve a single listener by its unique identifier.",
    responses={
        404: {"model": ErrorResponse, "description": "Listener not found"},
    },
)
async def get_listener(
    listener_id: str,
    session: AsyncSession = Depends(_get_db_session),
) -> ListenerResponse:
    """Get a single listener by ID."""
    svc = ListenerService(session)
    listener = await svc.get_listener(listener_id)
    return _to_response(listener)


@router.post(
    "",
    response_model=ListenerResponse,
    status_code=201,
    summary="Register listener",
    description="Register a new audio listener device. This is a public endpoint used by listeners for self-registration.",
    responses={422: {"model": ErrorResponse, "description": "Validation error"}},
)
async def register_listener(
    body: ListenerCreate,
    session: AsyncSession = Depends(_get_db_session),
) -> ListenerResponse:
    """Register a new listener (public — listener self-registration)."""
    svc = ListenerService(session)
    listener = await svc.register_listener(body.model_dump())
    await session.commit()
    return _to_response(listener)


@router.put(
    "/{listener_id}/heartbeat",
    response_model=ListenerResponse,
    summary="Update heartbeat",
    description="Update the heartbeat timestamp for a listener. Used by listeners to indicate they are still active.",
    responses={
        404: {"model": ErrorResponse, "description": "Listener not found"},
    },
)
async def update_heartbeat(
    listener_id: str,
    session: AsyncSession = Depends(_get_db_session),
) -> ListenerResponse:
    """Update listener heartbeat (public — listener self-heartbeat)."""
    svc = ListenerService(session)
    listener = await svc.update_heartbeat(listener_id)
    await session.commit()
    return _to_response(listener)


@router.delete(
    "/{listener_id}",
    status_code=204,
    summary="Unregister listener",
    description="Remove a listener registration. Requires admin role authentication via Bearer token or API key.",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient permissions (admin only)"},
        404: {"model": ErrorResponse, "description": "Listener not found"},
    },
)
async def unregister_listener(
    listener_id: str,
    session: AsyncSession = Depends(_get_db_session),
    _user=Depends(require_role("admin")),
) -> None:
    """Unregister (delete) a listener (admin only).

    Requires Bearer token or API key with admin role.
    """
    svc = ListenerService(session)
    await svc.unregister_listener(listener_id)
    await session.commit()
