"""Tests for statistics REST endpoints (routes/stats.py).

Covers: detection stats, species diversity, hourly activity.
Requirements: 13.1, 13.2, 13.3
"""

from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from api.app import create_app
from api.database import Base, create_engine, create_session_factory
from api.models import DetectionModel, ListenerModel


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

_BASE = datetime(2024, 6, 15, 10, 0, 0, tzinfo=timezone.utc)


async def _seed_listener(client, lid="pi-01"):
    app = client._transport.app
    async with app.state.session_factory() as session:
        session.add(ListenerModel(
            id=lid, location="Garden", status="active",
            registered_at=_BASE, last_seen=_BASE,
        ))
        await session.commit()


async def _seed_detection(client, listener_id="pi-01", species_code="AMRO",
                          common_name="American Robin",
                          scientific_name="Turdus migratorius",
                          confidence=0.9, detected_at=None):
    app = client._transport.app
    async with app.state.session_factory() as session:
        session.add(DetectionModel(
            listener_id=listener_id,
            species_code=species_code,
            common_name=common_name,
            scientific_name=scientific_name,
            confidence=confidence,
            detected_at=detected_at or _BASE,
            start_time=1.0,
            end_time=4.0,
        ))
        await session.commit()


# ---- GET /api/v1/stats/detections ------------------------------------------


class TestDetectionStats:
    async def test_empty_stats(self, client):
        resp = await client.get("/api/v1/stats/detections")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_detections"] == 0
        assert data["unique_species"] == 0

    async def test_stats_with_data(self, client):
        await _seed_listener(client)
        await _seed_detection(client, species_code="AMRO", confidence=0.8)
        await _seed_detection(client, species_code="AMRO", confidence=0.6)
        await _seed_detection(client, species_code="NOCA", common_name="Northern Cardinal",
                              scientific_name="Cardinalis cardinalis", confidence=0.9)
        resp = await client.get("/api/v1/stats/detections")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_detections"] == 3
        assert data["unique_species"] == 2
        assert len(data["species_counts"]) == 2
        assert len(data["hourly_activity"]) >= 1

    async def test_stats_with_listener_filter(self, client):
        await _seed_listener(client, "pi-01")
        await _seed_listener(client, "pi-02")
        await _seed_detection(client, listener_id="pi-01")
        await _seed_detection(client, listener_id="pi-02")
        resp = await client.get("/api/v1/stats/detections?listener_id=pi-01")
        assert resp.status_code == 200
        assert resp.json()["total_detections"] == 1


# ---- GET /api/v1/stats/species-diversity -----------------------------------


class TestSpeciesDiversity:
    async def test_empty_diversity(self, client):
        resp = await client.get("/api/v1/stats/species-diversity")
        assert resp.status_code == 200
        data = resp.json()
        assert data["unique_species"] == 0
        assert data["total_detections"] == 0
        assert data["species_counts"] == []

    async def test_diversity_with_data(self, client):
        await _seed_listener(client)
        await _seed_detection(client, species_code="AMRO")
        await _seed_detection(client, species_code="NOCA", common_name="Northern Cardinal",
                              scientific_name="Cardinalis cardinalis")
        resp = await client.get("/api/v1/stats/species-diversity")
        assert resp.status_code == 200
        data = resp.json()
        assert data["unique_species"] == 2
        assert data["total_detections"] == 2
        assert len(data["species_counts"]) == 2


# ---- GET /api/v1/stats/hourly-activity ------------------------------------


class TestHourlyActivity:
    async def test_empty_activity(self, client):
        resp = await client.get("/api/v1/stats/hourly-activity")
        assert resp.status_code == 200
        data = resp.json()
        assert data["hourly_activity"] == []

    async def test_activity_with_data(self, client):
        await _seed_listener(client)
        await _seed_detection(client, detected_at=datetime(2024, 6, 15, 10, 0, tzinfo=timezone.utc))
        await _seed_detection(client, detected_at=datetime(2024, 6, 15, 10, 30, tzinfo=timezone.utc))
        await _seed_detection(client, detected_at=datetime(2024, 6, 15, 14, 0, tzinfo=timezone.utc))
        resp = await client.get("/api/v1/stats/hourly-activity")
        assert resp.status_code == 200
        data = resp.json()
        hourly = data["hourly_activity"]
        assert len(hourly) == 2
        hour_map = {h["hour"]: h["count"] for h in hourly}
        assert hour_map[10] == 2
        assert hour_map[14] == 1
