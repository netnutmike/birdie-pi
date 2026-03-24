"""Tests for the FastAPI application factory (app.py).

Covers: app creation, CORS headers, error handler responses, request logging,
the health check endpoint, and Swagger UI / OpenAPI configuration.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from api.app import create_app
from api.database import Base, create_engine, create_session_factory
from api.errors import AppError, NotFoundError, ValidationError


@pytest.fixture
async def app():
    """Create a test app with in-memory SQLite and initialised DB state."""
    application = create_app(
        database_url="sqlite+aiosqlite:///:memory:",
        cors_origins=["http://localhost:3000"],
    )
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


# ---- App creation ----


def test_app_creation(app):
    assert app.title == "BirdNET API"
    assert app.version == "0.1.0"


# ---- Health check ----


@pytest.mark.asyncio
async def test_health_check(client):
    resp = await client.get("/api/v1/system/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"


# ---- CORS headers ----


@pytest.mark.asyncio
async def test_cors_allowed_origin(client):
    resp = await client.options(
        "/api/v1/system/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:3000"


@pytest.mark.asyncio
async def test_cors_disallowed_origin(client):
    resp = await client.options(
        "/api/v1/system/health",
        headers={
            "Origin": "http://evil.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    # When origin is not in the allow list, the header should be absent
    assert resp.headers.get("access-control-allow-origin") != "http://evil.example.com"


# ---- Error handler: AppError ----


@pytest.mark.asyncio
async def test_app_error_handler(app, client):
    @app.get("/test-app-error")
    async def _raise_app_error():
        raise AppError(
            code="TEST_ERROR",
            message="Something went wrong",
            status_code=418,
            details={"hint": "test"},
        )

    resp = await client.get("/test-app-error")
    assert resp.status_code == 418
    body = resp.json()
    assert "error" in body
    err = body["error"]
    assert err["code"] == "TEST_ERROR"
    assert err["message"] == "Something went wrong"
    assert err["details"] == {"hint": "test"}
    assert "timestamp" in err
    assert "request_id" in err


# ---- Error handler: NotFoundError ----


@pytest.mark.asyncio
async def test_not_found_error_handler(app, client):
    @app.get("/test-not-found")
    async def _raise_not_found():
        raise NotFoundError(message="Detection xyz not found")

    resp = await client.get("/test-not-found")
    assert resp.status_code == 404
    err = resp.json()["error"]
    assert err["code"] == "NOT_FOUND"
    assert "xyz" in err["message"]


# ---- Error handler: ValidationError (custom) ----


@pytest.mark.asyncio
async def test_custom_validation_error_handler(app, client):
    @app.get("/test-validation")
    async def _raise_validation():
        raise ValidationError(
            message="Invalid field",
            details={"field": "confidence"},
        )

    resp = await client.get("/test-validation")
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["field"] == "confidence"


# ---- Error handler: 404 for unknown paths ----


@pytest.mark.asyncio
async def test_unknown_path_returns_404(client):
    resp = await client.get("/no/such/route")
    assert resp.status_code == 404
    err = resp.json()["error"]
    assert err["code"] == "NOT_FOUND"
    assert "/no/such/route" in err["message"]


# ---- Request logging middleware ----


@pytest.mark.asyncio
async def test_request_id_header_returned(client):
    resp = await client.get("/api/v1/system/health")
    assert "x-request-id" in resp.headers


@pytest.mark.asyncio
async def test_custom_request_id_echoed(client):
    resp = await client.get(
        "/api/v1/system/health",
        headers={"X-Request-ID": "my-custom-id"},
    )
    assert resp.headers["x-request-id"] == "my-custom-id"


# ---- Error response envelope structure ----


@pytest.mark.asyncio
async def test_error_response_has_required_fields(app, client):
    """Every error response must contain code, message, details, timestamp, request_id."""
    @app.get("/test-envelope")
    async def _raise():
        raise AppError(code="CHECK", message="envelope test")

    resp = await client.get("/test-envelope")
    err = resp.json()["error"]
    for key in ("code", "message", "details", "timestamp", "request_id"):
        assert key in err, f"Missing key: {key}"


# ---- Swagger UI and OpenAPI ----


@pytest.mark.asyncio
async def test_swagger_ui_available(client):
    """Swagger UI should be served at /docs (Requirement 25.1)."""
    resp = await client.get("/docs")
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")


@pytest.mark.asyncio
async def test_openapi_json_available(client):
    """OpenAPI JSON spec should be served at /openapi.json (Requirement 25.1)."""
    resp = await client.get("/openapi.json")
    assert resp.status_code == 200
    data = resp.json()
    assert "openapi" in data
    assert "paths" in data
    assert "info" in data
    assert data["info"]["title"] == "BirdNET API"


@pytest.mark.asyncio
async def test_openapi_includes_bearer_security_scheme(client):
    """OpenAPI spec should document the HTTPBearer security scheme (Requirement 25.9)."""
    resp = await client.get("/openapi.json")
    data = resp.json()
    components = data.get("components", {})
    security_schemes = components.get("securitySchemes", {})
    assert "HTTPBearer" in security_schemes, (
        f"Expected 'HTTPBearer' in securitySchemes, got: {list(security_schemes.keys())}"
    )
    bearer = security_schemes["HTTPBearer"]
    assert bearer["type"] == "http"
    assert bearer["scheme"] == "bearer"
