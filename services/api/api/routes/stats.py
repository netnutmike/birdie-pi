"""Statistics REST endpoints.

Provides detection statistics, species diversity metrics, and hourly
activity patterns.

Validates: Requirements 13.1, 13.2, 13.3
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.detection_service import DetectionService
from api.models import DetectionModel


async def _get_db_session(request: Request) -> AsyncSession:
    """Yield a database session from the app-level session factory."""
    async with request.app.state.session_factory() as session:
        yield session


router = APIRouter(prefix="/api/v1/stats", tags=["statistics"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class SpeciesCount(BaseModel):
    species_code: str = Field(..., description="Species code", examples=["amerob"])
    common_name: str = Field(..., description="Common name", examples=["American Robin"])
    count: int = Field(..., description="Number of detections", examples=[47])


class HourlyActivity(BaseModel):
    hour: int = Field(..., description="Hour of day (0-23)", examples=[6])
    count: int = Field(..., description="Number of detections in this hour", examples=[12])


class DetectionStatsResponse(BaseModel):
    """Overall detection statistics."""

    total_detections: int = Field(..., description="Total number of detections", examples=[1250])
    unique_species: int = Field(..., description="Number of unique species detected", examples=[34])
    avg_confidence: float = Field(..., description="Average confidence score across detections", examples=[0.85])
    species_counts: List[SpeciesCount] = Field(..., description="Detection counts per species")
    hourly_activity: List[HourlyActivity] = Field(..., description="Detection counts per hour of day")


class DiversityMetrics(BaseModel):
    """Species diversity metrics."""

    unique_species: int = Field(..., description="Number of unique species detected", examples=[34])
    total_detections: int = Field(..., description="Total number of detections", examples=[1250])
    species_counts: List[SpeciesCount] = Field(..., description="Detection counts per species")


class HourlyActivityResponse(BaseModel):
    """Hourly detection patterns."""

    hourly_activity: List[HourlyActivity] = Field(..., description="Detection counts per hour of day")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/detections",
    response_model=DetectionStatsResponse,
    summary="Detection statistics",
    description="Get overall detection statistics including totals, averages, species counts, and hourly activity patterns.",
)
async def detection_statistics(
    start_time: Optional[datetime] = Query(None, description="Start of time range (ISO 8601)"),
    end_time: Optional[datetime] = Query(None, description="End of time range (ISO 8601)"),
    listener_id: Optional[str] = Query(None, description="Filter by listener ID"),
    session: AsyncSession = Depends(_get_db_session),
) -> DetectionStatsResponse:
    """Get overall detection statistics.

    Returns aggregated statistics including total detections, unique species,
    average confidence, per-species counts, and hourly activity breakdown.
    """
    svc = DetectionService(session)
    stats = await svc.get_statistics(
        start_time=start_time,
        end_time=end_time,
        listener_id=listener_id,
    )
    return DetectionStatsResponse(**stats)


@router.get(
    "/species-diversity",
    response_model=DiversityMetrics,
    summary="Species diversity",
    description="Get species diversity metrics including unique species count and per-species detection counts.",
)
async def species_diversity(
    start_time: Optional[datetime] = Query(None, description="Start of time range (ISO 8601)"),
    end_time: Optional[datetime] = Query(None, description="End of time range (ISO 8601)"),
    listener_id: Optional[str] = Query(None, description="Filter by listener ID"),
    session: AsyncSession = Depends(_get_db_session),
) -> DiversityMetrics:
    """Get species diversity metrics."""
    svc = DetectionService(session)
    stats = await svc.get_statistics(
        start_time=start_time,
        end_time=end_time,
        listener_id=listener_id,
    )
    return DiversityMetrics(
        unique_species=stats["unique_species"],
        total_detections=stats["total_detections"],
        species_counts=stats["species_counts"],
    )


@router.get(
    "/hourly-activity",
    response_model=HourlyActivityResponse,
    summary="Hourly activity",
    description="Get detection counts broken down by hour of day (0-23).",
)
async def hourly_activity(
    start_time: Optional[datetime] = Query(None, description="Start of time range (ISO 8601)"),
    end_time: Optional[datetime] = Query(None, description="End of time range (ISO 8601)"),
    listener_id: Optional[str] = Query(None, description="Filter by listener ID"),
    session: AsyncSession = Depends(_get_db_session),
) -> HourlyActivityResponse:
    """Get hourly detection patterns.

    Returns detection counts for each hour of the day (0-23), useful for
    understanding peak bird activity times.
    """
    svc = DetectionService(session)
    stats = await svc.get_statistics(
        start_time=start_time,
        end_time=end_time,
        listener_id=listener_id,
    )
    return HourlyActivityResponse(hourly_activity=stats["hourly_activity"])
