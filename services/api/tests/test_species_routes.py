"""Tests for species REST endpoints (routes/species.py).

Covers: list species, get species, get species images.
Requirements: 3.4
"""

import pytest
from httpx import ASGITransport, AsyncClient

from api.app import create_app
from api.database import Base, create_engine, create_session_factory
from api.models import BirdImageModel, SpeciesModel


# ---- Fixtures ---------------------------------------------------------------


@pytest.fixture
async def app():
    application = create_app(database_url="sqlite+aiosqlite:///:memory:")
    engine = create_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    application.state.engine = engine
    application.state.session_factory = create_session_factory(engine)
    yield application
    await engine.dispose()


@pytest.fixture
async def client(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


# ---- Helpers ----------------------------------------------------------------


async def _seed_species(client, code="AMRO", common_name="American Robin",
                        scientific_name="Turdus migratorius", taxonomy_order=1):
    app = client._transport.app
    async with app.state.session_factory() as session:
        session.add(SpeciesModel(
            code=code,
            common_name=common_name,
            scientific_name=scientific_name,
            taxonomy_order=taxonomy_order,
        ))
        await session.commit()


async def _seed_image(client, species_code="AMRO", image_url="https://example.com/robin.jpg",
                      source="ebird", photographer="Jane Doe"):
    app = client._transport.app
    async with app.state.session_factory() as session:
        session.add(BirdImageModel(
            species_code=species_code,
            image_url=image_url,
            source=source,
            photographer=photographer,
        ))
        await session.commit()


# ---- GET /api/v1/species ---------------------------------------------------


class TestListSpecies:
    async def test_list_empty(self, client):
        resp = await client.get("/api/v1/species")
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0

    async def test_list_returns_species(self, client):
        await _seed_species(client, code="AMRO", common_name="American Robin")
        await _seed_species(client, code="NOCA", common_name="Northern Cardinal",
                            scientific_name="Cardinalis cardinalis", taxonomy_order=2)
        resp = await client.get("/api/v1/species")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        # Ordered by common_name
        assert data["items"][0]["common_name"] == "American Robin"
        assert data["items"][1]["common_name"] == "Northern Cardinal"


# ---- GET /api/v1/species/{code} -------------------------------------------


class TestGetSpecies:
    async def test_get_existing(self, client):
        await _seed_species(client)
        resp = await client.get("/api/v1/species/AMRO")
        assert resp.status_code == 200
        data = resp.json()
        assert data["code"] == "AMRO"
        assert data["common_name"] == "American Robin"
        assert data["scientific_name"] == "Turdus migratorius"

    async def test_get_not_found(self, client):
        resp = await client.get("/api/v1/species/XXXX")
        assert resp.status_code == 404


# ---- GET /api/v1/species/{code}/images ------------------------------------


class TestGetSpeciesImages:
    async def test_images_empty(self, client):
        await _seed_species(client)
        resp = await client.get("/api/v1/species/AMRO/images")
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0

    async def test_images_returns_images(self, client):
        await _seed_species(client)
        await _seed_image(client, species_code="AMRO")
        resp = await client.get("/api/v1/species/AMRO/images")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["species_code"] == "AMRO"
        assert data["items"][0]["photographer"] == "Jane Doe"

    async def test_images_species_not_found(self, client):
        resp = await client.get("/api/v1/species/XXXX/images")
        assert resp.status_code == 404
