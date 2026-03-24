"""Authentication and authorization module for the BirdNET API.

Provides JWT token management, password hashing (bcrypt), API key support,
role-based access control, and session management with expiration.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from birdnet_shared.logging import get_logger

from api.errors import AuthenticationError, AuthorizationError
from api.models import ApiKeyModel, UserModel

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Configuration defaults
# ---------------------------------------------------------------------------

JWT_SECRET_KEY = "birdnet-dev-secret-change-in-production"
JWT_ALGORITHM = "HS256"
JWT_EXPIRY_HOURS = 24

# ---------------------------------------------------------------------------
# Password hashing (bcrypt)
# ---------------------------------------------------------------------------


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a bcrypt hash."""
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


# ---------------------------------------------------------------------------
# JWT tokens
# ---------------------------------------------------------------------------


def create_access_token(
    user_id: str,
    role: str,
    expires_delta: Optional[timedelta] = None,
) -> str:
    """Create a signed JWT access token.

    Args:
        user_id: Subject claim (user identifier).
        role: User role embedded in the token payload.
        expires_delta: Custom expiry duration. Defaults to ``JWT_EXPIRY_HOURS``.

    Returns:
        Encoded JWT string.
    """
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(hours=JWT_EXPIRY_HOURS))
    payload = {
        "sub": user_id,
        "role": role,
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Decode and validate a JWT access token.

    Raises:
        AuthenticationError: If the token is invalid, expired, or malformed.
    """
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
    except JWTError as exc:
        raise AuthenticationError(
            message=f"Invalid or expired token: {exc}",
            code="INVALID_TOKEN",
        )
    if "sub" not in payload:
        raise AuthenticationError(
            message="Token missing subject claim",
            code="INVALID_TOKEN",
        )
    return payload


# ---------------------------------------------------------------------------
# API key helpers
# ---------------------------------------------------------------------------


def create_api_key() -> tuple[str, str]:
    """Generate a new API key pair.

    Returns:
        Tuple of ``(raw_key, key_hash)`` where *raw_key* is shown to the user
        once and *key_hash* is stored in the database.
    """
    raw_key = secrets.token_urlsafe(32)
    key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    return raw_key, key_hash


def verify_api_key(raw_key: str, key_hash: str) -> bool:
    """Verify a raw API key against its stored SHA-256 hash."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest() == key_hash


# ---------------------------------------------------------------------------
# FastAPI dependencies
# ---------------------------------------------------------------------------

_bearer_scheme = HTTPBearer(auto_error=False)


async def _get_db_session(request: Request) -> AsyncSession:
    """Retrieve a database session from the app state session factory."""
    async with request.app.state.session_factory() as session:
        yield session


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    session: AsyncSession = Depends(_get_db_session),
) -> UserModel:
    """FastAPI dependency that extracts the current user.

    Supports two authentication methods:
    1. **Bearer JWT** – ``Authorization: Bearer <token>``
    2. **API key** – ``X-API-Key: <raw_key>`` header

    Raises:
        AuthenticationError: If no valid credentials are provided.
    """
    client_ip = request.client.host if request.client else "unknown"

    # --- Try JWT Bearer token first ---
    if credentials and credentials.credentials:
        try:
            payload = decode_access_token(credentials.credentials)
        except AuthenticationError:
            _log_failed_auth(
                username="unknown", ip=client_ip, reason="invalid bearer token"
            )
            raise
        user_id = payload["sub"]
        result = await session.execute(
            select(UserModel).where(UserModel.id == user_id)
        )
        user = result.scalar_one_or_none()
        if user is None:
            _log_failed_auth(username=user_id, ip=client_ip, reason="user not found")
            raise AuthenticationError(message="User not found", code="USER_NOT_FOUND")
        # Update last_login
        await session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(last_login=datetime.now(timezone.utc))
        )
        await session.commit()
        return user

    # --- Try X-API-Key header ---
    api_key_header = request.headers.get("X-API-Key")
    if api_key_header:
        result = await session.execute(select(ApiKeyModel))
        all_keys = result.scalars().all()
        for ak in all_keys:
            # Skip expired keys
            if ak.expires_at and ak.expires_at < datetime.now(timezone.utc):
                continue
            if verify_api_key(api_key_header, ak.key_hash):
                # Update last_used
                await session.execute(
                    update(ApiKeyModel)
                    .where(ApiKeyModel.id == ak.id)
                    .values(last_used=datetime.now(timezone.utc))
                )
                # Fetch the owning user
                user_result = await session.execute(
                    select(UserModel).where(UserModel.id == ak.user_id)
                )
                user = user_result.scalar_one_or_none()
                if user is None:
                    _log_failed_auth(
                        username=ak.user_id, ip=client_ip, reason="api key owner not found"
                    )
                    raise AuthenticationError(
                        message="API key owner not found", code="USER_NOT_FOUND"
                    )
                await session.commit()
                return user
        _log_failed_auth(username="unknown", ip=client_ip, reason="invalid api key")
        raise AuthenticationError(message="Invalid API key", code="INVALID_API_KEY")

    # --- No credentials provided ---
    _log_failed_auth(username="unknown", ip=client_ip, reason="no credentials")
    raise AuthenticationError(message="Authentication required", code="AUTHENTICATION_REQUIRED")


def require_role(*roles: str):
    """FastAPI dependency factory for role-based access control.

    Usage::

        @app.get("/admin", dependencies=[Depends(require_role("admin"))])
        async def admin_only(): ...
    """

    async def _check_role(
        current_user: UserModel = Depends(get_current_user),
    ) -> UserModel:
        if current_user.role not in roles:
            logger.warning(
                "Authorization denied",
                extra={
                    "context": {
                        "user_id": current_user.id,
                        "user_role": current_user.role,
                        "required_roles": list(roles),
                    }
                },
            )
            raise AuthorizationError(
                message=f"Role '{current_user.role}' is not authorized. Required: {', '.join(roles)}",
                code="INSUFFICIENT_ROLE",
            )
        return current_user

    return _check_role


# ---------------------------------------------------------------------------
# Logging helpers
# ---------------------------------------------------------------------------


def _log_failed_auth(*, username: str, ip: str, reason: str) -> None:
    """Log a failed authentication attempt with timestamp, username, and IP."""
    logger.warning(
        "Authentication failed",
        extra={
            "context": {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "username": username,
                "ip": ip,
                "reason": reason,
            }
        },
    )
