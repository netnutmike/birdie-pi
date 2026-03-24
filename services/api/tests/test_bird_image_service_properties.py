"""Property-based tests for BirdImageService caching.

Feature: modular-birdnet
- Property 34: Bird image caching

Validates: Requirements 26.3

Uses Hypothesis to generate random species codes and API result counts,
then verifies that the second call to get_species_images returns cached
results from the database without making additional API calls, and that
cached images on disk are not re-downloaded.
"""

from __future__ import annotations

import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.ext.asyncio import AsyncSession

from api.bird_image_service import BirdImageConfig, BirdImageService
from api.database import Base, create_engine, create_session_factory
from api.models import SpeciesModel


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Species codes: short lowercase alphanumeric strings (like eBird codes)
_alpha = "abcdefghijklmnopqrstuvwxyz"
species_code_st = st.text(alphabet=_alpha, min_size=3, max_size=8)

# Number of API results (1–5 to keep tests fast)
result_count_st = st.integers(min_value=1, max_value=5)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

FAKE_IMAGE_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


def _config(cache_dir: str, **overrides) -> BirdImageConfig:
    defaults = dict(
        api_key="test-key",
        base_url="https://search.macaulaylibrary.org/api/v1",
        cache_dir=cache_dir,
        cache_ttl_hours=168,
        timeout=5.0,
        default_limit=5,
    )
    defaults.update(overrides)
    return BirdImageConfig(**defaults)


def _api_response(count: int) -> list:
    """Build a mock Macaulay API response with *count* items."""
    items = []
    for i in range(count):
        items.append({
            "previewUrl": f"https://cdn.macaulaylibrary.org/img{i}.jpg",
            "userDisplayName": f"Photographer {i}",
            "licenseName": "CC BY-NC 4.0",
        })
    return items


class _MockTransport(httpx.AsyncBaseTransport):
    """Mock transport that records requests and returns configured responses."""

    def __init__(self):
        self.responses: dict[str, httpx.Response] = {}
        self.requests: list[httpx.Request] = []
        self._default_response = httpx.Response(200, content=FAKE_IMAGE_BYTES)

    def set_response(self, url_contains: str, response: httpx.Response) -> None:
        self.responses[url_contains] = response

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        for pattern, resp in self.responses.items():
            if pattern in url:
                return resp
        return self._default_response


@asynccontextmanager
async def _db_session():
    """Create a fresh in-memory SQLite engine + session for each test input."""
    eng = create_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = create_session_factory(eng)
    async with factory() as sess:
        yield sess
    await eng.dispose()


async def _seed_species(session: AsyncSession, code: str) -> None:
    """Insert a species row so FK constraints are satisfied."""
    sp = SpeciesModel(
        code=code,
        common_name="Test Bird",
        scientific_name="Testus birdus",
    )
    session.add(sp)
    await session.commit()


# ---------------------------------------------------------------------------
# Property 34: Bird image caching
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    species_code=species_code_st,
    num_results=result_count_st,
)
@pytest.mark.asyncio
async def test_second_call_returns_cached_without_api_call(
    species_code,
    num_results,
):
    """Property 34: Bird image caching – database cache hit.

    For any species code and any number of API results, the second call
    to get_species_images should return cached results from the database
    without making additional API search requests.

    **Validates: Requirements 26.3**
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        cache_dir = str(Path(tmp_dir) / "bird_images")
        Path(cache_dir).mkdir()

        async with _db_session() as session:
            await _seed_species(session, species_code)

            transport = _MockTransport()
            transport.set_response(
                "/api/v1/search",
                httpx.Response(200, json=_api_response(num_results)),
            )

            async with httpx.AsyncClient(transport=transport) as client:
                svc = BirdImageService(_config(cache_dir), http_client=client)

                # First call: fetches from API
                results1 = await svc.get_species_images(
                    species_code, session, limit=num_results
                )
                assert len(results1) == num_results

                # Record how many requests were made after the first call
                requests_after_first = len(transport.requests)

                # Second call: should use DB cache, no new API search requests
                results2 = await svc.get_species_images(
                    species_code, session, limit=num_results
                )
                assert len(results2) == num_results

                # No additional API search requests should have been made
                search_reqs_after = [
                    r
                    for r in transport.requests[requests_after_first:]
                    if "/api/v1/search" in str(r.url)
                ]
                assert len(search_reqs_after) == 0, (
                    f"Expected 0 API search requests on second call, "
                    f"got {len(search_reqs_after)}"
                )

            # Cached results should match original results
            for r1, r2 in zip(results1, results2):
                assert r1.species_code == r2.species_code == species_code
                assert r1.image_url == r2.image_url
                assert r1.photographer == r2.photographer
                assert r1.source == r2.source


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    species_code=species_code_st,
    num_results=result_count_st,
)
@pytest.mark.asyncio
async def test_cached_images_on_disk_not_redownloaded(
    species_code,
    num_results,
):
    """Property 34: Bird image caching – disk cache hit.

    For any species code and any number of API results, images already
    cached on disk should not be re-downloaded on subsequent calls.

    **Validates: Requirements 26.3**
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        cache_dir = str(Path(tmp_dir) / "bird_images")
        Path(cache_dir).mkdir()

        async with _db_session() as session:
            await _seed_species(session, species_code)

            transport = _MockTransport()
            transport.set_response(
                "/api/v1/search",
                httpx.Response(200, json=_api_response(num_results)),
            )

            async with httpx.AsyncClient(transport=transport) as client:
                svc = BirdImageService(_config(cache_dir), http_client=client)

                # First call: fetches from API and downloads images
                results1 = await svc.get_species_images(
                    species_code, session, limit=num_results
                )
                assert len(results1) == num_results

                # Count image download requests (to CDN, not the search API)
                download_reqs_first = [
                    r
                    for r in transport.requests
                    if "cdn.macaulaylibrary.org" in str(r.url)
                ]

                # All images should have been downloaded
                assert len(download_reqs_first) == num_results

                # Verify all images exist on disk
                for result in results1:
                    assert result.local_path is not None
                    assert Path(result.local_path).exists()

                total_after_first = len(transport.requests)

                # Second call: should use DB cache, no new downloads
                results2 = await svc.get_species_images(
                    species_code, session, limit=num_results
                )
                assert len(results2) == num_results

                # No new requests at all (no search, no downloads)
                new_requests = transport.requests[total_after_first:]
                assert len(new_requests) == 0, (
                    f"Expected 0 new requests on second call, "
                    f"got {len(new_requests)}: "
                    f"{[str(r.url) for r in new_requests]}"
                )
