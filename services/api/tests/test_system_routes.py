"""Tests for system REST endpoints (routes/system.py).

Covers: health check, config retrieval, config update (admin only).
Requirements: 3.4, 19.1
"""

from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from api.app import create_app
from api.auth import create_access_token, hash_password
from api.database import Base, create_engine, create_session_factory
from api.models import SystemConfigModel, UserModel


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


async def _create_admin(app) -> str:
    """Create an admin user and return a JWT token."""
    async with app.state.session_factory() as session:
        user = UserModel(
            id="admin-001",
            username="admin",
            email="admin@test.com",
            password_hash=hash_password("password"),
            role="admin",
        )
        session.add(user)
        await session.commit()
    return create_access_token(user_id="admin-001", role="admin")


async def _create_regular_user(app) -> str:
    """Create a regular user and return a JWT token."""
    async with app.state.session_factory() as session:
        user = UserModel(
            id="user-001",
            username="regular",
            email="user@test.com",
            password_hash=hash_password("password"),
            role="user",
        )
        session.add(user)
        await session.commit()
    return create_access_token(user_id="user-001", role="user")


async def _seed_config(app, key="site_name", value={"name": "My BirdNET"}):
    async with app.state.session_factory() as session:
        session.add(SystemConfigModel(
            key=key,
            value=value,
            updated_at=datetime(2024, 6, 15, 10, 0, 0, tzinfo=timezone.utc),
        ))
        await session.commit()


# ---- GET /api/v1/system/health ---------------------------------------------


class TestHealthCheck:
    async def test_health_returns_healthy(self, client):
        resp = await client.get("/api/v1/system/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "healthy"
        assert data["database"] == "healthy"
        assert "timestamp" in data

    async def test_health_is_public(self, client):
        """Health endpoint should not require authentication."""
        resp = await client.get("/api/v1/system/health")
        assert resp.status_code == 200


# ---- GET /api/v1/system/config ---------------------------------------------


class TestGetConfig:
    async def test_empty_config(self, client):
        resp = await client.get("/api/v1/system/config")
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0

    async def test_config_with_entries(self, client, app):
        await _seed_config(app, "site_name", {"name": "My BirdNET"})
        await _seed_config(app, "theme", {"mode": "dark"})
        resp = await client.get("/api/v1/system/config")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        keys = {item["key"] for item in data["items"]}
        assert keys == {"site_name", "theme"}

    async def test_config_is_public(self, client):
        """Config GET endpoint should not require authentication."""
        resp = await client.get("/api/v1/system/config")
        assert resp.status_code == 200


# ---- PUT /api/v1/system/config ---------------------------------------------


class TestUpdateConfig:
    async def test_create_new_config_entry(self, client, app):
        token = await _create_admin(app)
        resp = await client.put(
            "/api/v1/system/config",
            json={"key": "site_name", "value": {"name": "BirdNET Station"}},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["key"] == "site_name"
        assert data["value"] == {"name": "BirdNET Station"}
        assert data["updated_at"] is not None

    async def test_update_existing_config_entry(self, client, app):
        await _seed_config(app, "site_name", {"name": "Old Name"})
        token = await _create_admin(app)
        resp = await client.put(
            "/api/v1/system/config",
            json={"key": "site_name", "value": {"name": "New Name"}},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.json()["value"] == {"name": "New Name"}

        # Verify it was actually updated
        resp2 = await client.get("/api/v1/system/config")
        items = resp2.json()["items"]
        assert len(items) == 1
        assert items[0]["value"] == {"name": "New Name"}

    async def test_update_requires_auth(self, client):
        resp = await client.put(
            "/api/v1/system/config",
            json={"key": "site_name", "value": "test"},
        )
        assert resp.status_code == 401

    async def test_update_requires_admin_role(self, client, app):
        token = await _create_regular_user(app)
        resp = await client.put(
            "/api/v1/system/config",
            json={"key": "site_name", "value": "test"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403
