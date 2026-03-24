"""Property-based tests for authentication and authorization.

Feature: modular-birdnet
- Property 15: Authentication enforcement
- Property 19: Role-based access control
- Property 20: Authentication failure logging
- Property 21: Session expiration

Validates: Requirements 3.5, 22.2, 22.5, 22.6

Uses Hypothesis to generate random passwords, user IDs, roles, and expiry
durations, then verifies authentication enforcement, RBAC, failure logging,
and session expiration properties.
"""

from __future__ import annotations

import string
from datetime import timedelta
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from hypothesis import given, settings, assume
from hypothesis import strategies as st

from api.app import create_app
from api.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
    create_api_key,
    verify_api_key,
)
from api.errors import AuthenticationError

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# User IDs: non-empty printable strings (simulating UUIDs / identifiers)
user_id_st = st.text(
    alphabet=string.ascii_letters + string.digits + "-_",
    min_size=1,
    max_size=50,
).filter(lambda s: s.strip())

# Passwords: non-empty strings (bcrypt has a 72-byte limit, keep it safe)
password_st = st.text(
    alphabet=string.printable,
    min_size=1,
    max_size=60,
).filter(lambda s: s.strip() and "\x00" not in s)

# Roles used in the system
valid_role_st = st.sampled_from(["admin", "user", "readonly"])

# Arbitrary role strings for negative testing
arbitrary_role_st = st.text(
    alphabet=string.ascii_lowercase,
    min_size=1,
    max_size=20,
)

# Positive expiry durations (seconds) — tokens that should be valid
positive_expiry_st = st.integers(min_value=60, max_value=86400)

# Negative/zero expiry durations — tokens that should be expired
expired_expiry_st = st.integers(min_value=-3600, max_value=-1)

# Invalid token strings
invalid_token_st = st.text(
    alphabet=string.ascii_letters + string.digits + ".-_",
    min_size=1,
    max_size=200,
).filter(lambda s: "." not in s or len(s) < 10)  # unlikely to be valid JWT


def _make_client(app):
    """Create an async test client for the given app."""
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


# ---------------------------------------------------------------------------
# Property 15: Authentication enforcement
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(invalid_token=invalid_token_st)
@pytest.mark.asyncio
async def test_auth_enforcement_invalid_bearer_rejected(invalid_token):
    """Property 15: Authentication enforcement – invalid bearer tokens.

    For any protected endpoint, requests with an invalid bearer token
    should be rejected with 401 status code.

    **Validates: Requirements 3.5**
    """
    from fastapi import Depends
    from api.auth import get_current_user
    from api.models import UserModel

    app = create_app()

    @app.get("/test-prop15-bearer")
    async def _protected(user: UserModel = Depends(get_current_user)):
        return {"ok": True}

    async with app.router.lifespan_context(app):
        async with _make_client(app) as client:
            resp = await client.get(
                "/test-prop15-bearer",
                headers={"Authorization": f"Bearer {invalid_token}"},
            )
    assert resp.status_code == 401, (
        f"Expected 401 for invalid token, got {resp.status_code}"
    )


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    user_id=user_id_st,
    role=valid_role_st,
)
@pytest.mark.asyncio
async def test_auth_enforcement_no_credentials_rejected(user_id, role):
    """Property 15: Authentication enforcement – no credentials.

    For any protected endpoint, requests without any authentication
    credentials should be rejected with 401 status code.

    **Validates: Requirements 3.5**
    """
    from fastapi import Depends
    from api.auth import get_current_user
    from api.models import UserModel

    app = create_app()

    @app.get("/test-prop15-none")
    async def _protected(user: UserModel = Depends(get_current_user)):
        return {"ok": True}

    async with app.router.lifespan_context(app):
        async with _make_client(app) as client:
            resp = await client.get("/test-prop15-none")
    assert resp.status_code == 401, (
        f"Expected 401 for missing credentials, got {resp.status_code}"
    )


@pytest.mark.property_test
@settings(max_examples=20, deadline=None)
@given(
    password=password_st,
)
@pytest.mark.asyncio
async def test_auth_enforcement_invalid_api_key_rejected(password):
    """Property 15: Authentication enforcement – invalid API key.

    For any protected endpoint, requests with an invalid X-API-Key
    should be rejected with 401 status code.

    **Validates: Requirements 3.5**
    """
    from fastapi import Depends
    from api.auth import get_current_user
    from api.models import UserModel

    app = create_app()

    @app.get("/test-prop15-apikey")
    async def _protected(user: UserModel = Depends(get_current_user)):
        return {"ok": True}

    async with app.router.lifespan_context(app):
        async with _make_client(app) as client:
            resp = await client.get(
                "/test-prop15-apikey",
                headers={"X-API-Key": password},
            )
    assert resp.status_code == 401, (
        f"Expected 401 for invalid API key, got {resp.status_code}"
    )


# ---------------------------------------------------------------------------
# Property 19: Role-based access control
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    user_id=user_id_st,
    user_role=valid_role_st,
    allowed_roles=st.lists(valid_role_st, min_size=1, max_size=3, unique=True),
)
@pytest.mark.asyncio
async def test_rbac_grants_access_when_role_matches(user_id, user_role, allowed_roles):
    """Property 19: Role-based access control – access granted.

    For any user whose role is in the allowed roles list, access should
    be granted (200) to the protected endpoint.

    **Validates: Requirements 22.2**
    """
    assume(user_role in allowed_roles)

    from fastapi import Depends
    from api.auth import get_current_user, require_role
    from api.models import UserModel

    app = create_app()

    @app.get(
        "/test-prop19-grant",
        dependencies=[Depends(require_role(*allowed_roles))],
    )
    async def _protected():
        return {"ok": True}

    # Create a user in the DB and get a valid token
    async with app.router.lifespan_context(app):
        async with app.state.session_factory() as session:
            user = UserModel(
                id=user_id,
                username=f"u-{user_id[:20]}",
                email=f"{user_id[:20]}@test.com",
                password_hash=hash_password("pass"),
                role=user_role,
            )
            session.add(user)
            await session.commit()

        token = create_access_token(user_id, user_role)
        async with _make_client(app) as client:
            resp = await client.get(
                "/test-prop19-grant",
                headers={"Authorization": f"Bearer {token}"},
            )
    assert resp.status_code == 200, (
        f"Expected 200 for role '{user_role}' in {allowed_roles}, got {resp.status_code}"
    )


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    user_id=user_id_st,
    user_role=valid_role_st,
    allowed_roles=st.lists(valid_role_st, min_size=1, max_size=2, unique=True),
)
@pytest.mark.asyncio
async def test_rbac_denies_access_when_role_mismatches(user_id, user_role, allowed_roles):
    """Property 19: Role-based access control – access denied.

    For any user whose role is NOT in the allowed roles list, access
    should be denied (403) to the protected endpoint.

    **Validates: Requirements 22.2**
    """
    assume(user_role not in allowed_roles)

    from fastapi import Depends
    from api.auth import get_current_user, require_role
    from api.models import UserModel

    app = create_app()

    @app.get(
        "/test-prop19-deny",
        dependencies=[Depends(require_role(*allowed_roles))],
    )
    async def _protected():
        return {"ok": True}

    async with app.router.lifespan_context(app):
        async with app.state.session_factory() as session:
            user = UserModel(
                id=user_id,
                username=f"u-{user_id[:20]}",
                email=f"{user_id[:20]}@test.com",
                password_hash=hash_password("pass"),
                role=user_role,
            )
            session.add(user)
            await session.commit()

        token = create_access_token(user_id, user_role)
        async with _make_client(app) as client:
            resp = await client.get(
                "/test-prop19-deny",
                headers={"Authorization": f"Bearer {token}"},
            )
    assert resp.status_code == 403, (
        f"Expected 403 for role '{user_role}' not in {allowed_roles}, got {resp.status_code}"
    )


# ---------------------------------------------------------------------------
# Property 20: Authentication failure logging
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=20, deadline=None)
@given(invalid_token=invalid_token_st)
@pytest.mark.asyncio
async def test_failed_auth_logged_with_context(invalid_token):
    """Property 20: Authentication failure logging.

    For any failed authentication attempt, the system should log the
    attempt with timestamp, username, and IP address.

    **Validates: Requirements 22.5**
    """
    from fastapi import Depends
    from api.auth import get_current_user
    from api.models import UserModel

    app = create_app()

    @app.get("/test-prop20-log")
    async def _protected(user: UserModel = Depends(get_current_user)):
        return {"ok": True}

    with patch("api.auth._log_failed_auth") as mock_log:
        async with app.router.lifespan_context(app):
            async with _make_client(app) as client:
                await client.get(
                    "/test-prop20-log",
                    headers={"Authorization": f"Bearer {invalid_token}"},
                )

    assert mock_log.called, "Expected _log_failed_auth to be called for invalid token"
    # Verify the call included required context fields
    call_kwargs = mock_log.call_args
    assert "username" in call_kwargs.kwargs or (
        call_kwargs.args and len(call_kwargs.args) >= 1
    )
    assert "ip" in call_kwargs.kwargs
    assert "reason" in call_kwargs.kwargs


@pytest.mark.property_test
@settings(max_examples=20, deadline=None)
@given(fake_key=password_st)
@pytest.mark.asyncio
async def test_failed_api_key_auth_logged(fake_key):
    """Property 20: Authentication failure logging – API key failures.

    For any failed API key authentication attempt, the system should
    log the failure with username and IP.

    **Validates: Requirements 22.5**
    """
    from fastapi import Depends
    from api.auth import get_current_user
    from api.models import UserModel

    app = create_app()

    @app.get("/test-prop20-apikey-log")
    async def _protected(user: UserModel = Depends(get_current_user)):
        return {"ok": True}

    with patch("api.auth._log_failed_auth") as mock_log:
        async with app.router.lifespan_context(app):
            async with _make_client(app) as client:
                await client.get(
                    "/test-prop20-apikey-log",
                    headers={"X-API-Key": fake_key},
                )

    assert mock_log.called, "Expected _log_failed_auth to be called for invalid API key"
    call_kwargs = mock_log.call_args
    assert "username" in call_kwargs.kwargs
    assert "ip" in call_kwargs.kwargs
    assert "reason" in call_kwargs.kwargs


@pytest.mark.property_test
@settings(max_examples=20, deadline=None)
@given(data=st.data())
@pytest.mark.asyncio
async def test_no_credentials_auth_logged(data):
    """Property 20: Authentication failure logging – no credentials.

    For any request without credentials to a protected endpoint,
    the system should log the authentication failure with username and IP.

    **Validates: Requirements 22.5**
    """
    from fastapi import Depends
    from api.auth import get_current_user
    from api.models import UserModel

    app = create_app()

    @app.get("/test-prop20-nocred-log")
    async def _protected(user: UserModel = Depends(get_current_user)):
        return {"ok": True}

    with patch("api.auth._log_failed_auth") as mock_log:
        async with app.router.lifespan_context(app):
            async with _make_client(app) as client:
                await client.get("/test-prop20-nocred-log")

    assert mock_log.called, "Expected _log_failed_auth to be called for missing credentials"
    call_kwargs = mock_log.call_args
    assert "username" in call_kwargs.kwargs
    assert "ip" in call_kwargs.kwargs
    assert "reason" in call_kwargs.kwargs


# ---------------------------------------------------------------------------
# Property 21: Session expiration
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=30)
@given(
    user_id=user_id_st,
    role=valid_role_st,
    expiry_seconds=expired_expiry_st,
)
def test_expired_token_is_rejected(user_id, role, expiry_seconds):
    """Property 21: Session expiration – expired tokens rejected.

    For any user session with a negative/past expiry, the token should
    be rejected when decoded.

    **Validates: Requirements 22.6**
    """
    token = create_access_token(
        user_id, role, expires_delta=timedelta(seconds=expiry_seconds)
    )
    with pytest.raises(AuthenticationError):
        decode_access_token(token)


@pytest.mark.property_test
@settings(max_examples=30)
@given(
    user_id=user_id_st,
    role=valid_role_st,
    expiry_seconds=positive_expiry_st,
)
def test_valid_token_contains_correct_claims(user_id, role, expiry_seconds):
    """Property 21: Session expiration – valid tokens decode correctly.

    For any user session with a positive expiry, the token should decode
    successfully and contain the correct user_id and role claims.

    **Validates: Requirements 22.6**
    """
    token = create_access_token(
        user_id, role, expires_delta=timedelta(seconds=expiry_seconds)
    )
    payload = decode_access_token(token)
    assert payload["sub"] == user_id
    assert payload["role"] == role
    assert "exp" in payload
    assert "iat" in payload
    # exp must be in the future relative to iat
    assert payload["exp"] > payload["iat"]
