"""Detection REST endpoints.

Provides CRUD operations for bird detections including audio clip
and spectrogram retrieval.

Validates: Requirements 3.1, 3.2
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import get_current_user, require_role
from api.detection_service import DetectionService
from api.errors import ErrorResponse, NotFoundError
from api.models import DetectionModel


async def _get_db_session(request: Request) -> AsyncSession:
    """Yield a database session from the app-level session factory."""
    async with request.app.state.session_factory() as session:
        yield session

router = APIRouter(prefix="/api/v1/detections", tags=["detections"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class DetectionCreate(BaseModel):
    """Request body for creating a detection (internal / decoder use)."""

    listener_id: str = Field(..., description="ID of the listener that captured the audio", examples=["listener-01"])
    species_code: str = Field(..., description="BirdNET species code", examples=["amerob"])
    common_name: str = Field(..., description="Common name of the species", examples=["American Robin"])
    scientific_name: str = Field(..., description="Scientific name of the species", examples=["Turdus migratorius"])
    confidence: float = Field(..., ge=0, le=1, description="Detection confidence score (0-1)", examples=[0.92])
    detected_at: datetime = Field(..., description="Timestamp when the bird was detected", examples=["2024-06-15T08:30:00Z"])
    start_time: float = Field(..., description="Start time offset in seconds within the audio segment", examples=[1.5])
    end_time: float = Field(..., description="End time offset in seconds within the audio segment", examples=[4.5])
    audio_clip_path: Optional[str] = Field(None, description="Path to the extracted audio clip file", examples=["/data/clips/det-abc123.wav"])
    spectrogram_path: Optional[str] = Field(None, description="Path to the spectrogram image file", examples=["/data/spectrograms/det-abc123.png"])


class DetectionResponse(BaseModel):
    """Serialised detection returned by the API."""

    id: str = Field(..., description="Unique detection identifier", examples=["550e8400-e29b-41d4-a716-446655440000"])
    listener_id: str = Field(..., description="ID of the listener that captured the audio", examples=["listener-01"])
    species_code: str = Field(..., description="BirdNET species code", examples=["amerob"])
    common_name: str = Field(..., description="Common name of the species", examples=["American Robin"])
    scientific_name: str = Field(..., description="Scientific name of the species", examples=["Turdus migratorius"])
    confidence: float = Field(..., description="Detection confidence score (0-1)", examples=[0.92])
    detected_at: datetime = Field(..., description="Timestamp when the bird was detected", examples=["2024-06-15T08:30:00Z"])
    start_time: float = Field(..., description="Start time offset in seconds", examples=[1.5])
    end_time: float = Field(..., description="End time offset in seconds", examples=[4.5])
    audio_clip_path: Optional[str] = Field(None, description="Path to the extracted audio clip file", examples=["/data/clips/det-abc123.wav"])
    spectrogram_path: Optional[str] = Field(None, description="Path to the spectrogram image file", examples=["/data/spectrograms/det-abc123.png"])

    model_config = {"from_attributes": True}


class DetectionListResponse(BaseModel):
    """Paginated list of detections."""

    items: List[DetectionResponse] = Field(..., description="List of detection records")
    total: int = Field(..., description="Total number of detections matching the filters", examples=[142])
    offset: int = Field(..., description="Current pagination offset", examples=[0])
    limit: int = Field(..., description="Page size", examples=[50])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _to_response(det: DetectionModel) -> DetectionResponse:
    return DetectionResponse(
        id=det.id,
        listener_id=det.listener_id,
        species_code=det.species_code,
        common_name=det.common_name,
        scientific_name=det.scientific_name,
        confidence=float(det.confidence),
        detected_at=det.detected_at,
        start_time=float(det.start_time),
        end_time=float(det.end_time),
        audio_clip_path=det.audio_clip_path,
        spectrogram_path=det.spectrogram_path,
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=DetectionListResponse,
    summary="List detections",
    description="Retrieve a paginated list of detections with optional filters for species, listener, confidence, and time range.",
    responses={422: {"model": ErrorResponse, "description": "Validation error"}},
)
async def list_detections(
    species_code: Optional[str] = Query(None, description="Filter by species code"),
    listener_id: Optional[str] = Query(None, description="Filter by listener ID"),
    min_confidence: Optional[float] = Query(None, ge=0, le=1, description="Minimum confidence threshold (0-1)"),
    start_time: Optional[datetime] = Query(None, description="Start of time range (ISO 8601)"),
    end_time: Optional[datetime] = Query(None, description="End of time range (ISO 8601)"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    limit: int = Query(50, ge=1, le=200, description="Page size (1-200)"),
    session: AsyncSession = Depends(_get_db_session),
) -> DetectionListResponse:
    """List detections with optional filters and pagination.

    Returns detections ordered by detection time. All filter parameters are
    optional and can be combined.
    """
    svc = DetectionService(session)
    items, total = await svc.list_detections(
        species_code=species_code,
        listener_id=listener_id,
        min_confidence=min_confidence,
        start_time=start_time,
        end_time=end_time,
        offset=offset,
        limit=limit,
    )
    return DetectionListResponse(
        items=[_to_response(d) for d in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/{detection_id}",
    response_model=DetectionResponse,
    summary="Get detection",
    description="Retrieve a single detection by its unique identifier.",
    responses={
        404: {"model": ErrorResponse, "description": "Detection not found"},
    },
)
async def get_detection(
    detection_id: str,
    session: AsyncSession = Depends(_get_db_session),
) -> DetectionResponse:
    """Get a single detection by ID."""
    svc = DetectionService(session)
    det = await svc.get_detection(detection_id)
    return _to_response(det)


@router.get(
    "/{detection_id}/audio",
    summary="Download detection audio clip",
    description="Download the WAV audio clip associated with a detection.",
    responses={
        404: {"model": ErrorResponse, "description": "Detection or audio clip not found"},
    },
)
async def get_detection_audio(
    detection_id: str,
    session: AsyncSession = Depends(_get_db_session),
) -> FileResponse:
    """Download the audio clip for a detection.

    Returns the audio file as a WAV download. Returns 404 if the detection
    has no associated audio clip or the file is missing from disk.
    """
    svc = DetectionService(session)
    det = await svc.get_detection(detection_id)
    if not det.audio_clip_path:
        raise NotFoundError(
            message=f"No audio clip for detection {detection_id}",
            code="AUDIO_NOT_FOUND",
        )
    path = Path(det.audio_clip_path)
    if not path.is_file():
        raise NotFoundError(
            message=f"Audio file not found on disk for detection {detection_id}",
            code="AUDIO_FILE_MISSING",
        )
    return FileResponse(path, media_type="audio/wav", filename=path.name)


@router.get(
    "/{detection_id}/spectrogram",
    summary="Get detection spectrogram",
    description="Retrieve the spectrogram PNG image for a detection.",
    responses={
        404: {"model": ErrorResponse, "description": "Detection or spectrogram not found"},
    },
)
async def get_detection_spectrogram(
    detection_id: str,
    session: AsyncSession = Depends(_get_db_session),
) -> FileResponse:
    """Get the spectrogram image for a detection.

    Returns the spectrogram as a PNG image. Returns 404 if the detection
    has no associated spectrogram or the file is missing from disk.
    """
    svc = DetectionService(session)
    det = await svc.get_detection(detection_id)
    if not det.spectrogram_path:
        raise NotFoundError(
            message=f"No spectrogram for detection {detection_id}",
            code="SPECTROGRAM_NOT_FOUND",
        )
    path = Path(det.spectrogram_path)
    if not path.is_file():
        raise NotFoundError(
            message=f"Spectrogram file not found on disk for detection {detection_id}",
            code="SPECTROGRAM_FILE_MISSING",
        )
    return FileResponse(path, media_type="image/png", filename=path.name)


@router.delete(
    "/{detection_id}",
    status_code=204,
    summary="Delete detection",
    description="Delete a detection record. Requires admin role authentication.",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient permissions (admin only)"},
        404: {"model": ErrorResponse, "description": "Detection not found"},
    },
)
async def delete_detection(
    detection_id: str,
    session: AsyncSession = Depends(_get_db_session),
    _user=Depends(require_role("admin")),
) -> None:
    """Delete a detection (admin only).

    Requires Bearer token or API key with admin role.
    """
    svc = DetectionService(session)
    await svc.delete_detection(detection_id)
    await session.commit()


@router.post(
    "",
    response_model=DetectionResponse,
    status_code=201,
    summary="Create detection",
    description="Create a new detection record. Intended for internal use by the decoder service.",
    responses={422: {"model": ErrorResponse, "description": "Validation error"}},
)
async def create_detection(
    body: DetectionCreate,
    session: AsyncSession = Depends(_get_db_session),
) -> DetectionResponse:
    """Create a new detection (internal use by decoder service)."""
    svc = DetectionService(session)
    det = await svc.create_detection(body.model_dump())
    await session.commit()
    return _to_response(det)
