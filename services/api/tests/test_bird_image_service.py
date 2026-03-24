"""Tests for BirdImageService.

Covers:
- Fetching images from Macaulay Library API
- Local image caching
- Database metadata storage
- Cache hit (return cached images on subsequent requests)
- Graceful error handling (API errors, network errors)

All HTTP calls are mocked using httpx transport mocking.
Database uses SQLite in-memory with async sessions.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.bird_image_service import (
    BirdImageConfig,
    BirdImageResult,
    BirdImageService,
    _guess_extension,
)
from api.database import Base, create_engine, create_session_factory
from api.models import BirdImageModel, SpeciesModel


# ---- Fixtures ---------------------------------------------------------------


@pytest.fixture
async def engine():
    eng = create_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine) -> AsyncSession:
    factory = create_session_factory(engine)
    async with factory() as sess:
        yield sess


@pytest.fixture
def tmp_cache_dir(tmp_path: Path) -> str:
    cache = tmp_path / "bird_images"
    cache.mkdir()
    return str(cache)


def _config(tmp_cache_dir: str, **overrides) -> BirdImageConfig:
    defaults = dict(
        api_key="test-key",
        base_url="https://search.macaulaylibrary.org/api/v1",
        cache_dir=tmp_cache_dir,
        cache_ttl_hours=168,
        timeout=5.0,
        default_limit=3,
    )
    defaults.update(overrides)
    return BirdImageConfig(**defaults)


def _api_response(count: int = 2) -> list:
    """Build a mock Macaulay API response."""
    items = []
    for i in range(count):
        items.append({
            "previewUrl": f"https://cdn.macaulaylibrary.org/img{i}.jpg",
            "userDisplayName": f"Photographer {i}",
            "licenseName": "CC BY-NC 4.0",
        })
    return items


# Fake image bytes for download mocking
FAKE_IMAGE_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


class MockTransport(httpx.AsyncBaseTransport):
    """Mock transport that routes requests to different responses."""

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


class ErrorTransport(httpx.AsyncBaseTransport):
    """Mock transport that raises network errors."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")


# ---- Helpers ----------------------------------------------------------------


async def _seed_species(session: AsyncSession, code: str = "amrob") -> None:
    """Insert a species row so FK constraints are satisfied."""
    sp = SpeciesModel(
        code=code,
        common_name="American Robin",
        scientific_name="Turdus migratorius",
    )
    session.add(sp)
    await session.commit()


# ---- Fetch from API Tests ---------------------------------------------------


class TestFetchFromAPI:
    async def test_successful_fetch(self, session: AsyncSession, tmp_cache_dir: str):
        await _seed_species(session)
        transport = MockTransport()
        api_data = _api_response(2)
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=api_data),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            results = await svc.get_species_images("amrob", session, limit=2)

        assert len(results) == 2
        assert results[0].species_code == "amrob"
        assert results[0].source == "macaulay"
        assert "img0.jpg" in results[0].image_url

    async def test_fetch_sends_correct_params(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=_api_response(1)),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(
                _config(tmp_cache_dir, api_key="my-key"), http_client=client
            )
            await svc.get_species_images("amrob", session, limit=5)

        # Find the search request
        search_reqs = [r for r in transport.requests if "/api/v1/search" in str(r.url)]
        assert len(search_reqs) >= 1
        url = str(search_reqs[0].url)
        assert "taxonCode=amrob" in url
        assert "mediaType=photo" in url
        assert "count=5" in url
        assert search_reqs[0].headers.get("x-api-key") == "my-key"

    async def test_api_returns_dict_with_results_key(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        """API may return {results: [...]} instead of a bare list."""
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json={"results": _api_response(1)}),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            results = await svc.get_species_images("amrob", session, limit=1)

        assert len(results) == 1

    async def test_default_limit_from_config(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=_api_response(3)),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(
                _config(tmp_cache_dir, default_limit=3), http_client=client
            )
            # limit=0 should use config default
            results = await svc.get_species_images("amrob", session, limit=0)

        assert len(results) == 3


# ---- Image Caching Tests ----------------------------------------------------


class TestImageCaching:
    async def test_images_cached_to_disk(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=_api_response(1)),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            results = await svc.get_species_images("amrob", session, limit=1)

        assert len(results) == 1
        assert results[0].local_path is not None
        assert Path(results[0].local_path).exists()
        assert Path(results[0].local_path).read_bytes() == FAKE_IMAGE_BYTES

    async def test_cache_directory_created_per_species(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=_api_response(1)),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            await svc.get_species_images("amrob", session, limit=1)

        species_dir = Path(tmp_cache_dir) / "amrob"
        assert species_dir.is_dir()
        assert len(list(species_dir.iterdir())) == 1

    async def test_skip_download_if_already_on_disk(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        """If the file already exists on disk, don't re-download."""
        await _seed_species(session)

        # Pre-create the cached file
        import hashlib

        url = "https://cdn.macaulaylibrary.org/img0.jpg"
        url_hash = hashlib.sha256(url.encode()).hexdigest()[:16]
        species_dir = Path(tmp_cache_dir) / "amrob"
        species_dir.mkdir(parents=True)
        cached_file = species_dir / f"{url_hash}.jpg"
        cached_file.write_bytes(b"existing-data")

        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=_api_response(1)),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            results = await svc.get_species_images("amrob", session, limit=1)

        assert results[0].local_path == str(cached_file)
        # The image download request should NOT have been made
        download_reqs = [
            r for r in transport.requests if "cdn.macaulaylibrary.org" in str(r.url)
        ]
        assert len(download_reqs) == 0

    async def test_cache_failure_returns_none_local_path(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        """If image download fails, local_path should be None."""
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=_api_response(1)),
        )
        # Image download returns 404
        transport.set_response(
            "cdn.macaulaylibrary.org",
            httpx.Response(404, content=b"Not Found"),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            results = await svc.get_species_images("amrob", session, limit=1)

        assert len(results) == 1
        assert results[0].local_path is None


# ---- Database Metadata Storage Tests ----------------------------------------


class TestMetadataStorage:
    async def test_metadata_stored_in_database(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=_api_response(2)),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            await svc.get_species_images("amrob", session, limit=2)

        result = await session.execute(
            select(BirdImageModel).where(BirdImageModel.species_code == "amrob")
        )
        rows = result.scalars().all()
        assert len(rows) == 2
        assert rows[0].source == "macaulay"
        assert rows[0].photographer == "Photographer 0"
        assert rows[0].license == "CC BY-NC 4.0"

    async def test_metadata_includes_local_path(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=_api_response(1)),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            await svc.get_species_images("amrob", session, limit=1)

        result = await session.execute(select(BirdImageModel))
        row = result.scalar_one()
        assert row.cached_path is not None
        assert "amrob" in row.cached_path


# ---- Cache Hit (Subsequent Requests) Tests ----------------------------------


class TestCacheHit:
    async def test_returns_cached_images_on_second_call(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=_api_response(2)),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)

            # First call: fetches from API
            results1 = await svc.get_species_images("amrob", session, limit=2)
            assert len(results1) == 2

            # Count requests so far
            first_call_count = len(transport.requests)

            # Second call: should use DB cache
            results2 = await svc.get_species_images("amrob", session, limit=2)
            assert len(results2) == 2

            # No additional API search requests should have been made
            search_reqs_after = [
                r
                for r in transport.requests[first_call_count:]
                if "/api/v1/search" in str(r.url)
            ]
            assert len(search_reqs_after) == 0

    async def test_cached_results_match_original(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=_api_response(1)),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            results1 = await svc.get_species_images("amrob", session, limit=1)
            results2 = await svc.get_species_images("amrob", session, limit=1)

        assert results1[0].image_url == results2[0].image_url
        assert results1[0].photographer == results2[0].photographer


# ---- Error Handling Tests ---------------------------------------------------


class TestErrorHandling:
    async def test_api_error_returns_empty(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(500, text="Internal Server Error"),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            results = await svc.get_species_images("amrob", session)

        assert results == []

    async def test_api_404_returns_empty(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(404, text="Not Found"),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            results = await svc.get_species_images("amrob", session)

        assert results == []

    async def test_network_error_returns_empty(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        async with httpx.AsyncClient(transport=ErrorTransport()) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            results = await svc.get_species_images("amrob", session)

        assert results == []

    async def test_malformed_api_response_returns_empty(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        """API returns valid JSON but unexpected structure."""
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json={"unexpected": "data"}),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            results = await svc.get_species_images("amrob", session)

        assert results == []

    async def test_empty_api_response_returns_empty(
        self, session: AsyncSession, tmp_cache_dir: str
    ):
        await _seed_species(session)
        transport = MockTransport()
        transport.set_response(
            "/api/v1/search",
            httpx.Response(200, json=[]),
        )

        async with httpx.AsyncClient(transport=transport) as client:
            svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
            results = await svc.get_species_images("amrob", session)

        assert results == []


# ---- Utility Tests ----------------------------------------------------------


class TestGuessExtension:
    def test_jpg(self):
        assert _guess_extension("https://example.com/photo.jpg") == ".jpg"

    def test_png(self):
        assert _guess_extension("https://example.com/photo.png") == ".png"

    def test_webp(self):
        assert _guess_extension("https://example.com/photo.webp") == ".webp"

    def test_with_query_params(self):
        assert _guess_extension("https://example.com/photo.png?w=400") == ".png"

    def test_unknown_defaults_to_jpg(self):
        assert _guess_extension("https://example.com/photo") == ".jpg"


# ---- Client Lifecycle Tests -------------------------------------------------


class TestClientLifecycle:
    async def test_close_owned_client(self, tmp_cache_dir: str):
        svc = BirdImageService(_config(tmp_cache_dir))
        await svc.close()

    async def test_close_external_client_not_closed(self, tmp_cache_dir: str):
        transport = MockTransport()
        client = httpx.AsyncClient(transport=transport)
        svc = BirdImageService(_config(tmp_cache_dir), http_client=client)
        await svc.close()
        assert not client.is_closed
        await client.aclose()
