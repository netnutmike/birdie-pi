"""Species REST endpoints.

Provides read-only access to species data and associated bird images.

Validates: Requirements 3.4
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.errors import ErrorResponse, NotFoundError
from api.models import BirdImageModel, SpeciesModel


async def _get_db_session(request: Request) -> AsyncSession:
    """Yield a database session from the app-level session factory."""
    async with request.app.state.session_factory() as session:
        yield session


router = APIRouter(prefix="/api/v1/species", tags=["species"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class BirdImageResponse(BaseModel):
    """Serialised bird image."""

    id: str = Field(..., description="Unique image identifier", examples=["550e8400-e29b-41d4-a716-446655440000"])
    species_code: str = Field(..., description="Species code this image belongs to", examples=["amerob"])
    image_url: str = Field(..., description="Original image URL", examples=["https://cdn.example.com/birds/amerob_01.jpg"])
    cached_path: Optional[str] = Field(None, description="Local cached file path")
    photographer: Optional[str] = Field(None, description="Photographer attribution", examples=["John Doe"])
    license: Optional[str] = Field(None, description="Image license", examples=["CC BY-NC 4.0"])
    source: str = Field(..., description="Image source provider", examples=["macaulay"])

    model_config = {"from_attributes": True}


class SpeciesResponse(BaseModel):
    """Serialised species."""

    code: str = Field(..., description="Unique species code", examples=["amerob"])
    common_name: str = Field(..., description="Common name", examples=["American Robin"])
    scientific_name: str = Field(..., description="Scientific name", examples=["Turdus migratorius"])
    taxonomy_order: Optional[int] = Field(None, description="Taxonomic order number", examples=[42])

    model_config = {"from_attributes": True}


class SpeciesListResponse(BaseModel):
    """List of species."""

    items: List[SpeciesResponse] = Field(..., description="List of species records")
    total: int = Field(..., description="Total number of species", examples=[150])


class SpeciesImagesResponse(BaseModel):
    """Images for a species."""

    items: List[BirdImageResponse] = Field(..., description="List of bird images")
    total: int = Field(..., description="Total number of images", examples=[5])


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "",
    response_model=SpeciesListResponse,
    summary="List species",
    description="Retrieve all known species ordered by common name.",
)
async def list_species(
    session: AsyncSession = Depends(_get_db_session),
) -> SpeciesListResponse:
    """List all species ordered by common name."""
    result = await session.execute(
        select(SpeciesModel).order_by(SpeciesModel.common_name)
    )
    items = list(result.scalars().all())
    return SpeciesListResponse(
        items=[SpeciesResponse.model_validate(s) for s in items],
        total=len(items),
    )


@router.get(
    "/{code}",
    response_model=SpeciesResponse,
    summary="Get species",
    description="Retrieve a single species by its unique code.",
    responses={
        404: {"model": ErrorResponse, "description": "Species not found"},
    },
)
async def get_species(
    code: str,
    session: AsyncSession = Depends(_get_db_session),
) -> SpeciesResponse:
    """Get a single species by code."""
    result = await session.execute(
        select(SpeciesModel).where(SpeciesModel.code == code)
    )
    species = result.scalar_one_or_none()
    if species is None:
        raise NotFoundError(
            message=f"Species with code '{code}' not found",
            code="SPECIES_NOT_FOUND",
        )
    return SpeciesResponse.model_validate(species)


@router.get(
    "/{code}/images",
    response_model=SpeciesImagesResponse,
    summary="Get species images",
    description="Retrieve bird images for a species. Returns cached images from external providers.",
    responses={
        404: {"model": ErrorResponse, "description": "Species not found"},
    },
)
async def get_species_images(
    code: str,
    session: AsyncSession = Depends(_get_db_session),
) -> SpeciesImagesResponse:
    """Get images for a species.

    Returns images from external providers (eBird, Macaulay Library) that
    have been cached locally.
    """
    # Verify species exists
    sp_result = await session.execute(
        select(SpeciesModel).where(SpeciesModel.code == code)
    )
    if sp_result.scalar_one_or_none() is None:
        raise NotFoundError(
            message=f"Species with code '{code}' not found",
            code="SPECIES_NOT_FOUND",
        )

    result = await session.execute(
        select(BirdImageModel).where(BirdImageModel.species_code == code)
    )
    images = list(result.scalars().all())
    return SpeciesImagesResponse(
        items=[BirdImageResponse.model_validate(img) for img in images],
        total=len(images),
    )
