"""Tests for detection REST endpoints (routes/detections.py).

Covers: list, get, create, delete, audio download, spectrogram download.
Requirements: 3.1, 3.2
"""

import tempfile
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from api.app import create_app
from api.auth import hash_password
from api.database import Base, create_engine, create_session_factory
from api.models import ListenerModel, UserModel


# ---- Fixtures ---------------------------------------------------------------


@pytest.fixture
async def app():
    """Create a test app with lifespan properly initialized."""
    application = create_app(database_url="sqlite+aiosqlite:///:memory:")
    # Manually trigger lifespan startup to set up engine + session_factory
    from api.database import create_engine as _create_engine, create_session_factory as _create_sf, Base as _Base
    engine = _create_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(_Base.metadata.create_all)
    application.state.engine = engine
    application.state.session_factory = _create_sf(engine)
    yield application
    await engine.dispose()


@pytest.fixture
async def client(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


# ---- Helpers ----------------------------------------------------------------

_BASE = datetime(2024, 6, 15, 10, 0, 0, tzinfo=timezone.utc)


def _detection_payload(**overrides) -> dict:
    data = {
        "listener_id": "pi-01",
        "species_code": "AMRO",
        "common_name": "American Robin",
        "scientific_name": "Turdus migratorius",
        "confidence": 0.90,
        "detected_at": _BASE.isoformat(),
        "start_time": 1.0,
        "end_time": 4.0,
    }
    data.update(overrides)
    return data


async def _seed_listener(client: AsyncClient):
    """Seed a listener directly via the app's session factory."""
    app = client._transport.app  # type: ignore[attr-defined]
    async with app.state.session_factory() as session:
        session.add(
            ListenerModel(
                id="pi-01",
                location="Garden",
                status="active",
                registered_at=_BASE,
                last_seen=_BASE,
            )
        )
        await session.commit()


async def _seed_admin_user(client: AsyncClient) -> str:
    """Create an admin user and return a JWT token."""
    from api.auth import create_access_token

    app = client._transport.app  # type: ignore[attr-defined]
    user_id = "admin-user-id"
    async with app.state.session_factory() as session:
        session.add(
            UserModel(
                id=user_id,
                username="admin",
                email="admin@test.com",
                password_hash=hash_password("password"),
                role="admin",
            )
        )
        await session.commit()
    return create_access_token(user_id, "admin")


async def _create_detection(client: AsyncClient, **overrides) -> dict:
    """Create a detection via the API and return the response JSON."""
    resp = await client.post("/api/v1/detections", json=_detection_payload(**overrides))
    assert resp.status_code == 201
    return resp.json()


# ---- POST /api/v1/detections ------------------------------------------------


class TestCreateDetection:
    async def test_create_returns_201(self, client):
        await _seed_listener(client)
        resp = await client.post("/api/v1/detections", json=_detection_payload())
        assert resp.status_code == 201
        data = resp.json()
        assert data["species_code"] == "AMRO"
        assert data["id"] is not None

    async def test_create_invalid_confidence(self, client):
        await _seed_listener(client)
        resp = await client.post(
            "/api/v1/detections",
            json=_detection_payload(confidence=1.5),
        )
        assert resp.status_code == 422

    async def test_create_missing_fields(self, client):
        resp = await client.post("/api/v1/detections", json={"listener_id": "pi-01"})
        assert resp.status_code == 422


# ---- GET /api/v1/detections -------------------------------------------------


class TestListDetections:
    async def test_list_empty(self, client):
        resp = await client.get("/api/v1/detections")
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0

    async def test_list_returns_created(self, client):
        await _seed_listener(client)
        await _create_detection(client)
        resp = await client.get("/api/v1/detections")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert len(data["items"]) == 1

    async def test_filter_by_species(self, client):
        await _seed_listener(client)
        await _create_detection(client, species_code="AMRO")
        await _create_detection(
            client,
            species_code="NOCA",
            common_name="Northern Cardinal",
            scientific_name="Cardinalis cardinalis",
        )
        resp = await client.get("/api/v1/detections?species_code=AMRO")
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["species_code"] == "AMRO"

    async def test_filter_by_min_confidence(self, client):
        await _seed_listener(client)
        await _create_detection(client, confidence=0.5)
        await _create_detection(client, confidence=0.9)
        resp = await client.get("/api/v1/detections?min_confidence=0.8")
        data = resp.json()
        assert data["total"] == 1

    async def test_pagination(self, client):
        await _seed_listener(client)
        for _ in range(5):
            await _create_detection(client)
        resp = await client.get("/api/v1/detections?offset=2&limit=2")
        data = resp.json()
        assert data["total"] == 5
        assert len(data["items"]) == 2
        assert data["offset"] == 2
        assert data["limit"] == 2


# ---- GET /api/v1/detections/{id} -------------------------------------------


class TestGetDetection:
    async def test_get_existing(self, client):
        await _seed_listener(client)
        created = await _create_detection(client)
        resp = await client.get(f"/api/v1/detections/{created['id']}")
        assert resp.status_code == 200
        assert resp.json()["id"] == created["id"]

    async def test_get_not_found(self, client):
        resp = await client.get("/api/v1/detections/nonexistent")
        assert resp.status_code == 404


# ---- GET /api/v1/detections/{id}/audio --------------------------------------


class TestGetAudio:
    async def test_audio_no_clip_path(self, client):
        await _seed_listener(client)
        created = await _create_detection(client)
        resp = await client.get(f"/api/v1/detections/{created['id']}/audio")
        assert resp.status_code == 404

    async def test_audio_file_missing(self, client):
        await _seed_listener(client)
        created = await _create_detection(
            client, audio_clip_path="/nonexistent/path.wav"
        )
        resp = await client.get(f"/api/v1/detections/{created['id']}/audio")
        assert resp.status_code == 404

    async def test_audio_file_exists(self, client):
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(b"RIFF" + b"\x00" * 100)
            tmp_path = f.name
        await _seed_listener(client)
        created = await _create_detection(client, audio_clip_path=tmp_path)
        resp = await client.get(f"/api/v1/detections/{created['id']}/audio")
        assert resp.status_code == 200
        assert "audio" in resp.headers.get("content-type", "")


# ---- GET /api/v1/detections/{id}/spectrogram --------------------------------


class TestGetSpectrogram:
    async def test_spectrogram_no_path(self, client):
        await _seed_listener(client)
        created = await _create_detection(client)
        resp = await client.get(f"/api/v1/detections/{created['id']}/spectrogram")
        assert resp.status_code == 404

    async def test_spectrogram_file_missing(self, client):
        await _seed_listener(client)
        created = await _create_detection(
            client, spectrogram_path="/nonexistent/path.png"
        )
        resp = await client.get(f"/api/v1/detections/{created['id']}/spectrogram")
        assert resp.status_code == 404

    async def test_spectrogram_file_exists(self, client):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(b"\x89PNG" + b"\x00" * 100)
            tmp_path = f.name
        await _seed_listener(client)
        created = await _create_detection(client, spectrogram_path=tmp_path)
        resp = await client.get(f"/api/v1/detections/{created['id']}/spectrogram")
        assert resp.status_code == 200
        assert "image" in resp.headers.get("content-type", "")


# ---- DELETE /api/v1/detections/{id} -----------------------------------------


class TestDeleteDetection:
    async def test_delete_requires_auth(self, client):
        await _seed_listener(client)
        created = await _create_detection(client)
        resp = await client.delete(f"/api/v1/detections/{created['id']}")
        assert resp.status_code == 401

    async def test_delete_as_admin(self, client):
        await _seed_listener(client)
        token = await _seed_admin_user(client)
        created = await _create_detection(client)
        resp = await client.delete(
            f"/api/v1/detections/{created['id']}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 204
        # Verify it's gone
        resp2 = await client.get(f"/api/v1/detections/{created['id']}")
        assert resp2.status_code == 404

    async def test_delete_not_found(self, client):
        token = await _seed_admin_user(client)
        resp = await client.delete(
            "/api/v1/detections/nonexistent",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 404
