"""Tests for the WebSocket real-time detections endpoint.

Covers ConnectionManager behaviour, authentication via query params,
broadcast to connected clients, and graceful disconnection handling.

Validates: Requirements 3.6
"""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from api.app import create_app
from api.auth import create_access_token, create_api_key, hash_password
from api.models import ApiKeyModel, UserModel
from api.websocket import ConnectionManager


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def app():
    """Create a test app with in-memory SQLite."""
    return create_app(database_url="sqlite+aiosqlite:///:memory:")


@pytest.fixture
def sync_client(app):
    """Starlette TestClient (sync) – supports WebSocket testing."""
    return TestClient(app)


@pytest.fixture
async def started_app(app):
    """App with lifespan started (DB tables created, engine ready)."""
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def sample_user(started_app):
    """Insert a sample user and return it."""
    async with started_app.state.session_factory() as session:
        user = UserModel(
            id="ws-user-1",
            username="wsuser",
            email="ws@example.com",
            password_hash=hash_password("password"),
            role="user",
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user


@pytest.fixture
async def sample_api_key(started_app, sample_user):
    """Insert a sample API key and return the raw key."""
    raw_key, key_hash = create_api_key()
    async with started_app.state.session_factory() as session:
        ak = ApiKeyModel(
            id="ws-key-1",
            user_id=sample_user.id,
            key_hash=key_hash,
            name="ws-test-key",
        )
        session.add(ak)
        await session.commit()
    return raw_key


# ---------------------------------------------------------------------------
# ConnectionManager unit tests
# ---------------------------------------------------------------------------


class TestConnectionManager:
    def test_initial_state(self):
        mgr = ConnectionManager()
        assert mgr.active_connections == []

    @pytest.mark.asyncio
    async def test_broadcast_to_empty_is_noop(self):
        mgr = ConnectionManager()
        # Should not raise
        await mgr.broadcast({"type": "detection", "data": {}})


# ---------------------------------------------------------------------------
# WebSocket authentication tests
# ---------------------------------------------------------------------------


class TestWebSocketAuth:
    def test_no_credentials_rejected(self, sync_client):
        """Connection without token or api_key is closed with 1008."""
        with pytest.raises(Exception):
            with sync_client.websocket_connect("/api/v1/ws/detections"):
                pass  # Should not reach here

    def test_invalid_token_rejected(self, sync_client):
        """Connection with an invalid JWT is closed."""
        with pytest.raises(Exception):
            with sync_client.websocket_connect(
                "/api/v1/ws/detections?token=bad-jwt"
            ):
                pass

    def test_valid_jwt_connects(self, sync_client, sample_user):
        """Connection with a valid JWT succeeds."""
        token = create_access_token(sample_user.id, sample_user.role)
        with sync_client.websocket_connect(
            f"/api/v1/ws/detections?token={token}"
        ) as ws:
            # Connection established – just verify we can close cleanly
            ws.close()

    def test_valid_api_key_connects(self, sync_client, sample_api_key):
        """Connection with a valid API key succeeds."""
        with sync_client.websocket_connect(
            f"/api/v1/ws/detections?api_key={sample_api_key}"
        ) as ws:
            ws.close()


# ---------------------------------------------------------------------------
# Broadcast tests
# ---------------------------------------------------------------------------


class TestWebSocketBroadcast:
    def test_broadcast_reaches_client(self, sync_client, sample_user):
        """A connected client receives broadcast messages."""
        token = create_access_token(sample_user.id, sample_user.role)
        with sync_client.websocket_connect(
            f"/api/v1/ws/detections?token={token}"
        ) as ws:
            # Access the manager and broadcast
            manager: ConnectionManager = sync_client.app.state.ws_manager
            import asyncio

            asyncio.get_event_loop().run_until_complete(
                manager.broadcast({"type": "new_detection", "id": "det-1"})
            )
            data = ws.receive_json()
            assert data["type"] == "new_detection"
            assert data["id"] == "det-1"

    def test_manager_tracks_connections(self, sync_client, sample_user):
        """Manager tracks connected clients."""
        token = create_access_token(sample_user.id, sample_user.role)
        manager: ConnectionManager = sync_client.app.state.ws_manager
        initial = len(manager.active_connections)
        with sync_client.websocket_connect(
            f"/api/v1/ws/detections?token={token}"
        ) as ws:
            assert len(manager.active_connections) == initial + 1
            ws.close()
        # After close, the connection should be removed
        assert len(manager.active_connections) == initial


# ---------------------------------------------------------------------------
# Graceful disconnection
# ---------------------------------------------------------------------------


class TestGracefulDisconnection:
    def test_disconnect_removes_connection(self, sync_client, sample_user):
        """Closing a WebSocket removes it from the manager."""
        token = create_access_token(sample_user.id, sample_user.role)
        manager: ConnectionManager = sync_client.app.state.ws_manager
        before = len(manager.active_connections)
        with sync_client.websocket_connect(
            f"/api/v1/ws/detections?token={token}"
        ) as ws:
            ws.close()
        assert len(manager.active_connections) == before
