"""Tests for the authentication and authorization module (auth.py).

Covers password hashing, JWT tokens, API key generation, role-based access
control, failed auth logging, and invalid token rejection.
"""

from __future__ import annotations

import logging
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from api.app import create_app
from api.auth import (
    create_access_token,
    create_api_key,
    decode_access_token,
    get_current_user,
    hash_password,
    require_role,
    verify_api_key,
    verify_password,
)
from api.errors import AuthenticationError
from api.models import ApiKeyModel, UserModel


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def app():
    """Create a test app with in-memory SQLite."""
    return create_app(database_url="sqlite+aiosqlite:///:memory:")


@pytest.fixture
async def started_app(app):
    """App with lifespan started (DB tables created, engine ready)."""
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def db_session(started_app) -> AsyncSession:
    """Yield a database session."""
    async with started_app.state.session_factory() as session:
        yield session


@pytest.fixture
async def sample_user(db_session: AsyncSession):
    """Insert a sample user and return it."""
    user = UserModel(
        id="user-1",
        username="alice",
        email="alice@example.com",
        password_hash=hash_password("correct-password"),
        role="admin",
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest.fixture
async def sample_api_key(db_session: AsyncSession, sample_user: UserModel):
    """Insert a sample API key and return (raw_key, model)."""
    raw_key, key_hash = create_api_key()
    ak = ApiKeyModel(
        id="key-1",
        user_id=sample_user.id,
        key_hash=key_hash,
        name="test-key",
    )
    db_session.add(ak)
    await db_session.commit()
    return raw_key, ak


def _make_client(app):
    """Create an async test client for the given app."""
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------


class TestPasswordHashing:
    def test_hash_password_returns_string(self):
        h = hash_password("my-secret")
        assert isinstance(h, str)
        assert h != "my-secret"

    def test_verify_correct_password(self):
        h = hash_password("my-secret")
        assert verify_password("my-secret", h) is True

    def test_verify_wrong_password(self):
        h = hash_password("my-secret")
        assert verify_password("wrong-password", h) is False

    def test_different_hashes_for_same_password(self):
        h1 = hash_password("same")
        h2 = hash_password("same")
        assert h1 != h2  # bcrypt salts differ


# ---------------------------------------------------------------------------
# JWT token creation and decoding
# ---------------------------------------------------------------------------


class TestJWTTokens:
    def test_create_and_decode_token(self):
        token = create_access_token("user-42", "admin")
        payload = decode_access_token(token)
        assert payload["sub"] == "user-42"
        assert payload["role"] == "admin"
        assert "iat" in payload
        assert "exp" in payload

    def test_custom_expiry(self):
        token = create_access_token("u1", "user", expires_delta=timedelta(minutes=5))
        payload = decode_access_token(token)
        assert payload["sub"] == "u1"

    def test_expired_token_raises(self):
        token = create_access_token("u1", "user", expires_delta=timedelta(seconds=-1))
        with pytest.raises(AuthenticationError) as exc_info:
            decode_access_token(token)
        assert exc_info.value.status_code == 401

    def test_invalid_token_raises(self):
        with pytest.raises(AuthenticationError):
            decode_access_token("not-a-valid-jwt")

    def test_tampered_token_raises(self):
        token = create_access_token("u1", "user")
        tampered = token[:-4] + "XXXX"
        with pytest.raises(AuthenticationError):
            decode_access_token(tampered)


# ---------------------------------------------------------------------------
# API key generation and verification
# ---------------------------------------------------------------------------


class TestApiKeys:
    def test_create_api_key_returns_tuple(self):
        raw, hashed = create_api_key()
        assert isinstance(raw, str)
        assert isinstance(hashed, str)
        assert raw != hashed

    def test_verify_correct_api_key(self):
        raw, hashed = create_api_key()
        assert verify_api_key(raw, hashed) is True

    def test_verify_wrong_api_key(self):
        _, hashed = create_api_key()
        assert verify_api_key("wrong-key", hashed) is False

    def test_different_keys_each_call(self):
        raw1, _ = create_api_key()
        raw2, _ = create_api_key()
        assert raw1 != raw2


# ---------------------------------------------------------------------------
# get_current_user dependency (integration via endpoint)
# ---------------------------------------------------------------------------


class TestGetCurrentUser:
    @pytest.mark.asyncio
    async def test_jwt_auth_success(self, started_app, sample_user):
        """Valid JWT bearer token returns the user."""
        from fastapi import Depends

        @started_app.get("/test-auth")
        async def _protected(user: UserModel = Depends(get_current_user)):
            return {"user_id": user.id, "role": user.role}

        token = create_access_token(sample_user.id, sample_user.role)
        async with _make_client(started_app) as ac:
            resp = await ac.get(
                "/test-auth", headers={"Authorization": f"Bearer {token}"}
            )
        assert resp.status_code == 200
        assert resp.json()["user_id"] == sample_user.id

    @pytest.mark.asyncio
    async def test_api_key_auth_success(self, started_app, sample_user, sample_api_key):
        """Valid X-API-Key header returns the user."""
        from fastapi import Depends

        raw_key, _ = sample_api_key

        @started_app.get("/test-apikey")
        async def _protected(user: UserModel = Depends(get_current_user)):
            return {"user_id": user.id}

        async with _make_client(started_app) as ac:
            resp = await ac.get(
                "/test-apikey", headers={"X-API-Key": raw_key}
            )
        assert resp.status_code == 200
        assert resp.json()["user_id"] == sample_user.id

    @pytest.mark.asyncio
    async def test_no_credentials_returns_401(self, started_app):
        from fastapi import Depends

        @started_app.get("/test-noauth")
        async def _protected(user: UserModel = Depends(get_current_user)):
            return {}

        async with _make_client(started_app) as ac:
            resp = await ac.get("/test-noauth")
        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_invalid_jwt_returns_401(self, started_app):
        from fastapi import Depends

        @started_app.get("/test-badjwt")
        async def _protected(user: UserModel = Depends(get_current_user)):
            return {}

        async with _make_client(started_app) as ac:
            resp = await ac.get(
                "/test-badjwt", headers={"Authorization": "Bearer bad-token"}
            )
        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_invalid_api_key_returns_401(self, started_app):
        from fastapi import Depends

        @started_app.get("/test-badkey")
        async def _protected(user: UserModel = Depends(get_current_user)):
            return {}

        async with _make_client(started_app) as ac:
            resp = await ac.get(
                "/test-badkey", headers={"X-API-Key": "wrong-key"}
            )
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Role-based access control
# ---------------------------------------------------------------------------


class TestRoleBasedAccess:
    @pytest.mark.asyncio
    async def test_allowed_role(self, started_app, sample_user):
        """Admin user can access admin-only endpoint."""
        from fastapi import Depends

        @started_app.get("/test-admin", dependencies=[Depends(require_role("admin"))])
        async def _admin_only():
            return {"ok": True}

        token = create_access_token(sample_user.id, sample_user.role)
        async with _make_client(started_app) as ac:
            resp = await ac.get(
                "/test-admin", headers={"Authorization": f"Bearer {token}"}
            )
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_denied_role(self, started_app, db_session):
        """User with 'readonly' role cannot access admin endpoint."""
        from fastapi import Depends

        ro_user = UserModel(
            id="user-ro",
            username="bob",
            email="bob@example.com",
            password_hash=hash_password("pass"),
            role="readonly",
        )
        db_session.add(ro_user)
        await db_session.commit()

        @started_app.get("/test-admin2", dependencies=[Depends(require_role("admin"))])
        async def _admin_only():
            return {"ok": True}

        token = create_access_token(ro_user.id, ro_user.role)
        async with _make_client(started_app) as ac:
            resp = await ac.get(
                "/test-admin2", headers={"Authorization": f"Bearer {token}"}
            )
        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_multiple_roles_allowed(self, started_app, sample_user):
        """Endpoint allowing multiple roles works for any of them."""
        from fastapi import Depends

        @started_app.get(
            "/test-multi-role",
            dependencies=[Depends(require_role("admin", "user"))],
        )
        async def _multi():
            return {"ok": True}

        token = create_access_token(sample_user.id, "admin")
        async with _make_client(started_app) as ac:
            resp = await ac.get(
                "/test-multi-role", headers={"Authorization": f"Bearer {token}"}
            )
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Failed auth logging
# ---------------------------------------------------------------------------


class TestFailedAuthLogging:
    @pytest.mark.asyncio
    async def test_failed_auth_is_logged(self, started_app, caplog):
        """Failed authentication attempts are logged with context."""
        from fastapi import Depends

        @started_app.get("/test-log-fail")
        async def _protected(user: UserModel = Depends(get_current_user)):
            return {}

        with caplog.at_level(logging.WARNING):
            async with _make_client(started_app) as ac:
                await ac.get("/test-log-fail")

        assert any("Authentication failed" in r.message for r in caplog.records)

    @pytest.mark.asyncio
    async def test_invalid_token_logged(self, started_app, caplog):
        from fastapi import Depends

        @started_app.get("/test-log-bad-token")
        async def _protected(user: UserModel = Depends(get_current_user)):
            return {}

        with caplog.at_level(logging.WARNING):
            async with _make_client(started_app) as ac:
                await ac.get(
                    "/test-log-bad-token",
                    headers={"Authorization": "Bearer invalid"},
                )

        assert any("Authentication failed" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# Token expiration (session management)
# ---------------------------------------------------------------------------


class TestSessionExpiration:
    def test_token_with_short_expiry_expires(self):
        """Token created with negative delta is immediately expired."""
        token = create_access_token("u1", "user", expires_delta=timedelta(seconds=-1))
        with pytest.raises(AuthenticationError):
            decode_access_token(token)

    def test_token_with_long_expiry_valid(self):
        """Token with future expiry is valid."""
        token = create_access_token("u1", "user", expires_delta=timedelta(hours=48))
        payload = decode_access_token(token)
        assert payload["sub"] == "u1"
