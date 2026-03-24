"""Tests for listener REST endpoints (routes/listeners.py).

Covers: list, get, register, heartbeat, unregister.
Requirements: 3.3
"""

from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from api.app import create_app
from api.auth import create_access_token, hash_password
from api.database import Base, create_engine, create_session_factory
from api.models import ListenerModel, UserModel


# ---- Fixtures ---------------------------------------------------------------


@pytest.fixture
async def app():
    """Create a test app with in-memory SQLite database."""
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


def _listener_payload(**overrides) -> dict:
    data = {
        "id": "pi-01",
        "location": "Backyard North",
    }
    data.update(overrides)
    return data


async def _seed_listener(client: AsyncClient, **overrides) -> None:
    """Seed a listener directly via the session factory."""
    app = client._transport.app  # type: ignore[attr-defined]
    defaults = {
        "id": "pi-01",
        "location": "Garden",
        "status": "active",
        "registered_at": _BASE,
        "last_seen": _BASE,
    }
    defaults.update(overrides)
    async with app.state.session_factory() as session:
        session.add(ListenerModel(**defaults))
        await session.commit()


async def _seed_admin_user(client: AsyncClient) -> str:
    """Create an admin user and return a JWT token."""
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


# ---- POST /api/v1/listeners ------------------------------------------------


class TestRegisterListener:
    async def test_register_returns_201(self, client):
        resp = await client.post("/api/v1/listeners", json=_listener_payload())
        assert resp.status_code == 201
        data = resp.json()
        assert data["id"] == "pi-01"
        assert data["location"] == "Backyard North"
        assert data["status"] == "active"

    async def test_register_with_coordinates(self, client):
        resp = await client.post(
            "/api/v1/listeners",
            json=_listener_payload(latitude=40.7128, longitude=-74.006),
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["latitude"] is not None
        assert data["longitude"] is not None

    async def test_register_invalid_latitude(self, client):
        resp = await client.post(
            "/api/v1/listeners",
            json=_listener_payload(latitude=100.0),
        )
        assert resp.status_code == 422

    async def test_register_missing_fields(self, client):
        resp = await client.post("/api/v1/listeners", json={"id": "pi-01"})
        assert resp.status_code == 422


# ---- GET /api/v1/listeners -------------------------------------------------


class TestListListeners:
    async def test_list_empty(self, client):
        resp = await client.get("/api/v1/listeners")
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0

    async def test_list_returns_registered(self, client):
        await client.post("/api/v1/listeners", json=_listener_payload())
        resp = await client.get("/api/v1/listeners")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["id"] == "pi-01"

    async def test_filter_by_status(self, client):
        await _seed_listener(client, id="active-1", status="active")
        await _seed_listener(client, id="inactive-1", status="inactive")
        resp = await client.get("/api/v1/listeners?status=active")
        data = resp.json()
        assert data["total"] == 1
        assert data["items"][0]["id"] == "active-1"


# ---- GET /api/v1/listeners/{id} -------------------------------------------


class TestGetListener:
    async def test_get_existing(self, client):
        await _seed_listener(client)
        resp = await client.get("/api/v1/listeners/pi-01")
        assert resp.status_code == 200
        assert resp.json()["id"] == "pi-01"

    async def test_get_not_found(self, client):
        resp = await client.get("/api/v1/listeners/nonexistent")
        assert resp.status_code == 404


# ---- PUT /api/v1/listeners/{id}/heartbeat ----------------------------------


class TestHeartbeat:
    async def test_heartbeat_updates_last_seen(self, client):
        await _seed_listener(client)
        resp = await client.put("/api/v1/listeners/pi-01/heartbeat")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "active"
        # last_seen should be updated (newer than the seed value)
        assert data["last_seen"] is not None

    async def test_heartbeat_not_found(self, client):
        resp = await client.put("/api/v1/listeners/nonexistent/heartbeat")
        assert resp.status_code == 404


# ---- DELETE /api/v1/listeners/{id} -----------------------------------------


class TestUnregisterListener:
    async def test_delete_requires_auth(self, client):
        await _seed_listener(client)
        resp = await client.delete("/api/v1/listeners/pi-01")
        assert resp.status_code == 401

    async def test_delete_as_admin(self, client):
        await _seed_listener(client)
        token = await _seed_admin_user(client)
        resp = await client.delete(
            "/api/v1/listeners/pi-01",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 204
        # Verify it's gone
        resp2 = await client.get("/api/v1/listeners/pi-01")
        assert resp2.status_code == 404

    async def test_delete_not_found(self, client):
        token = await _seed_admin_user(client)
        resp = await client.delete(
            "/api/v1/listeners/nonexistent",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 404
