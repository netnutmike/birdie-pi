"""Bird image service with eBird/Macaulay Library API integration.

Implements:
- Fetching bird images from eBird/Macaulay Library API by species code
- Local image caching to reduce API calls
- Storing image metadata in the database via BirdImageModel
- Graceful error handling (returns empty results, logs errors)

Validates: Requirements 26.2, 26.3, 26.8
"""

from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models import BirdImageModel

logger = logging.getLogger(__name__)


@dataclass
class BirdImageConfig:
    """Configuration for the bird image service."""

    api_key: str = ""
    base_url: str = "https://search.macaulaylibrary.org/api/v1"
    cache_dir: str = "/data/bird_images"
    cache_ttl_hours: int = 168  # 1 week
    timeout: float = 15.0
    default_limit: int = 5


@dataclass
class BirdImageResult:
    """A single bird image result."""

    species_code: str
    image_url: str
    local_path: Optional[str] = None
    photographer: Optional[str] = None
    license: Optional[str] = None
    source: str = "macaulay"


class BirdImageService:
    """Service for fetching, caching, and storing bird species images.

    Integrates with the eBird/Macaulay Library API to retrieve images,
    caches them locally, and stores metadata in the database.
    """

    def __init__(
        self,
        config: BirdImageConfig,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self._config = config
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=config.timeout)

    @property
    def config(self) -> BirdImageConfig:
        return self._config

    async def close(self) -> None:
        """Close the underlying HTTP client if we own it."""
        if self._owns_client:
            await self._client.aclose()

    async def get_species_images(
        self,
        species_code: str,
        session: AsyncSession,
        limit: int = 0,
    ) -> List[BirdImageResult]:
        """Fetch images for a species, using cached data when available.

        1. Check the database for cached images.
        2. If cached images exist, return them.
        3. Otherwise, fetch from the Macaulay Library API.
        4. Cache downloaded images locally and store metadata in the DB.
        5. On API errors, return empty results and log the error.

        Args:
            species_code: eBird species code (e.g. "amrob").
            session: Async SQLAlchemy session for DB operations.
            limit: Max images to return. 0 means use config default.

        Returns:
            List of BirdImageResult objects.
        """
        if limit <= 0:
            limit = self._config.default_limit

        # 1. Check database cache
        cached = await self._get_cached_images(species_code, session, limit)
        if cached:
            logger.debug(
                "Returning %d cached images for species %s", len(cached), species_code
            )
            return cached

        # 2. Fetch from API
        api_results = await self._fetch_from_api(species_code, limit)
        if not api_results:
            return []

        # 3. Cache images locally and store metadata
        results: List[BirdImageResult] = []
        for item in api_results:
            local_path = await self._cache_image(item["image_url"], species_code)
            result = BirdImageResult(
                species_code=species_code,
                image_url=item["image_url"],
                local_path=local_path,
                photographer=item.get("photographer"),
                license=item.get("license"),
                source="macaulay",
            )
            await self._store_metadata(result, session)
            results.append(result)

        try:
            await session.commit()
        except Exception:
            logger.exception("Failed to commit image metadata for %s", species_code)
            await session.rollback()

        return results

    async def _get_cached_images(
        self,
        species_code: str,
        session: AsyncSession,
        limit: int,
    ) -> List[BirdImageResult]:
        """Query the database for previously cached images."""
        try:
            stmt = (
                select(BirdImageModel)
                .where(BirdImageModel.species_code == species_code)
                .limit(limit)
            )
            result = await session.execute(stmt)
            rows = result.scalars().all()

            return [
                BirdImageResult(
                    species_code=row.species_code,
                    image_url=row.image_url,
                    local_path=row.cached_path,
                    photographer=row.photographer,
                    license=row.license,
                    source=row.source,
                )
                for row in rows
            ]
        except Exception:
            logger.exception("Error querying cached images for %s", species_code)
            return []

    async def _fetch_from_api(
        self, species_code: str, limit: int
    ) -> List[Dict[str, Any]]:
        """Fetch image data from the Macaulay Library API.

        Returns a list of dicts with keys: image_url, photographer, license.
        Returns an empty list on any error.
        """
        try:
            url = f"{self._config.base_url}/search"
            params = {
                "taxonCode": species_code,
                "mediaType": "photo",
                "count": limit,
                "sort": "rating_rank_desc",
            }
            headers = {}
            if self._config.api_key:
                headers["x-api-key"] = self._config.api_key

            response = await self._client.get(url, params=params, headers=headers)

            if response.status_code != 200:
                logger.warning(
                    "Macaulay API returned %d for species %s",
                    response.status_code,
                    species_code,
                )
                return []

            data = response.json()
            return self._parse_api_response(data)

        except httpx.HTTPError as exc:
            logger.warning(
                "Network error fetching images for %s: %s", species_code, exc
            )
            return []
        except Exception:
            logger.exception("Unexpected error fetching images for %s", species_code)
            return []

    @staticmethod
    def _parse_api_response(data: Any) -> List[Dict[str, Any]]:
        """Parse the Macaulay Library API response into a list of image dicts."""
        results: List[Dict[str, Any]] = []

        items = data if isinstance(data, list) else data.get("results", [])

        for item in items:
            if not isinstance(item, dict):
                continue
            image_url = item.get("previewUrl") or item.get("mediaUrl", "")
            if not image_url:
                continue
            results.append(
                {
                    "image_url": image_url,
                    "photographer": item.get("userDisplayName", ""),
                    "license": item.get("licenseName", ""),
                }
            )

        return results

    async def _cache_image(
        self, image_url: str, species_code: str
    ) -> Optional[str]:
        """Download an image and cache it to local storage.

        Returns the local file path on success, None on failure.
        """
        try:
            cache_dir = Path(self._config.cache_dir) / species_code
            cache_dir.mkdir(parents=True, exist_ok=True)

            # Deterministic filename from URL
            url_hash = hashlib.sha256(image_url.encode()).hexdigest()[:16]
            ext = _guess_extension(image_url)
            filename = f"{url_hash}{ext}"
            local_path = cache_dir / filename

            # Skip download if already cached on disk
            if local_path.exists():
                return str(local_path)

            response = await self._client.get(image_url)
            if response.status_code != 200:
                logger.warning(
                    "Failed to download image %s (status %d)",
                    image_url,
                    response.status_code,
                )
                return None

            local_path.write_bytes(response.content)
            return str(local_path)

        except httpx.HTTPError as exc:
            logger.warning("Network error downloading image %s: %s", image_url, exc)
            return None
        except Exception:
            logger.exception("Error caching image %s", image_url)
            return None

    async def _store_metadata(
        self, result: BirdImageResult, session: AsyncSession
    ) -> None:
        """Store image metadata in the database."""
        try:
            image = BirdImageModel(
                species_code=result.species_code,
                image_url=result.image_url,
                cached_path=result.local_path,
                photographer=result.photographer,
                license=result.license,
                source=result.source,
            )
            session.add(image)
        except Exception:
            logger.exception("Error storing image metadata for %s", result.image_url)


def _guess_extension(url: str) -> str:
    """Guess a file extension from a URL path."""
    path = url.split("?")[0].split("#")[0]
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        if path.lower().endswith(ext):
            return ext
    return ".jpg"
