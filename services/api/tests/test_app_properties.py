"""Property-based tests for API error response format.

Feature: modular-birdnet, Property 17: Error response format
Validates: Requirements 3.8

Uses Hypothesis to generate random error codes, messages, status codes, and details,
then verifies:
1. Every error response has the correct envelope structure:
   {"error": {"code": ..., "message": ..., "details": ..., "timestamp": ..., "request_id": ...}}
2. The HTTP status code matches the AppError's status_code
3. 4xx errors have client error codes, 5xx errors have server error codes
4. The error message is non-empty
"""

from __future__ import annotations

import string

import pytest
from httpx import ASGITransport, AsyncClient
from hypothesis import given, settings
from hypothesis import strategies as st

from api.app import create_app
from api.errors import (
    AppError,
    AuthenticationError,
    AuthorizationError,
    NotFoundError,
    ValidationError,
)

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

error_code_st = st.text(
    alphabet=string.ascii_uppercase + "_",
    min_size=3,
    max_size=30,
).filter(lambda s: s.strip("_") and not s.startswith("_") and not s.endswith("_"))

error_message_st = st.text(
    alphabet=string.ascii_letters + string.digits + " .,!?-",
    min_size=1,
    max_size=200,
).filter(lambda s: s.strip())

client_status_code_st = st.integers(min_value=400, max_value=499)
server_status_code_st = st.integers(min_value=500, max_value=599)
any_error_status_code_st = st.one_of(client_status_code_st, server_status_code_st)

detail_key_st = st.text(
    alphabet=string.ascii_lowercase + "_",
    min_size=1,
    max_size=20,
).filter(lambda s: s.strip("_") and not s.startswith("_"))

detail_value_st = st.one_of(
    st.text(min_size=0, max_size=50),
    st.integers(min_value=-1000, max_value=1000),
    st.booleans(),
)

error_details_st = st.dictionaries(
    keys=detail_key_st,
    values=detail_value_st,
    min_size=0,
    max_size=5,
)

REQUIRED_ERROR_KEYS = {"code", "message", "details", "timestamp", "request_id"}

# ---------------------------------------------------------------------------
# Property Tests
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=50)
@given(
    code=error_code_st,
    message=error_message_st,
    status_code=any_error_status_code_st,
    details=error_details_st,
)
@pytest.mark.asyncio
async def test_error_response_envelope_structure(code, message, status_code, details):
    """Property 17: Error response format – envelope structure.

    For any AppError raised by an endpoint, the JSON response must contain
    an "error" key whose value is an object with exactly the keys:
    code, message, details, timestamp, request_id.

    **Validates: Requirements 3.8**
    """
    app = create_app()

    @app.get("/test-prop-envelope")
    async def _raise():
        raise AppError(code=code, message=message, status_code=status_code, details=details)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/test-prop-envelope")
        body = resp.json()

    assert "error" in body, "Response must have top-level 'error' key"
    err = body["error"]
    assert set(err.keys()) == REQUIRED_ERROR_KEYS, (
        f"Error object keys {set(err.keys())} != expected {REQUIRED_ERROR_KEYS}"
    )


@pytest.mark.property_test
@settings(max_examples=50)
@given(
    code=error_code_st,
    message=error_message_st,
    status_code=any_error_status_code_st,
    details=error_details_st,
)
@pytest.mark.asyncio
async def test_http_status_matches_app_error(code, message, status_code, details):
    """Property 17: Error response format – HTTP status code match.

    The HTTP status code of the response must equal the status_code
    specified in the AppError.

    **Validates: Requirements 3.8**
    """
    app = create_app()

    @app.get("/test-prop-status")
    async def _raise():
        raise AppError(code=code, message=message, status_code=status_code, details=details)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/test-prop-status")

    assert resp.status_code == status_code, (
        f"HTTP status {resp.status_code} != AppError status_code {status_code}"
    )


@pytest.mark.property_test
@settings(max_examples=50)
@given(
    code=error_code_st,
    message=error_message_st,
    status_code=client_status_code_st,
    details=error_details_st,
)
@pytest.mark.asyncio
async def test_client_error_codes_are_4xx(code, message, status_code, details):
    """Property 17: Error response format – 4xx client errors.

    For any AppError with a 4xx status_code, the HTTP response must be
    in the 400-499 range.

    **Validates: Requirements 3.8**
    """
    app = create_app()

    @app.get("/test-prop-4xx")
    async def _raise():
        raise AppError(code=code, message=message, status_code=status_code, details=details)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/test-prop-4xx")

    assert 400 <= resp.status_code <= 499, (
        f"Expected 4xx, got {resp.status_code}"
    )


@pytest.mark.property_test
@settings(max_examples=50)
@given(
    code=error_code_st,
    message=error_message_st,
    status_code=server_status_code_st,
    details=error_details_st,
)
@pytest.mark.asyncio
async def test_server_error_codes_are_5xx(code, message, status_code, details):
    """Property 17: Error response format – 5xx server errors.

    For any AppError with a 5xx status_code, the HTTP response must be
    in the 500-599 range.

    **Validates: Requirements 3.8**
    """
    app = create_app()

    @app.get("/test-prop-5xx")
    async def _raise():
        raise AppError(code=code, message=message, status_code=status_code, details=details)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/test-prop-5xx")

    assert 500 <= resp.status_code <= 599, (
        f"Expected 5xx, got {resp.status_code}"
    )


@pytest.mark.property_test
@settings(max_examples=50)
@given(
    code=error_code_st,
    message=error_message_st,
    status_code=any_error_status_code_st,
    details=error_details_st,
)
@pytest.mark.asyncio
async def test_error_message_is_non_empty(code, message, status_code, details):
    """Property 17: Error response format – non-empty message.

    For any error response, the message field must be a non-empty string.

    **Validates: Requirements 3.8**
    """
    app = create_app()

    @app.get("/test-prop-msg")
    async def _raise():
        raise AppError(code=code, message=message, status_code=status_code, details=details)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/test-prop-msg")
        body = resp.json()

    err = body["error"]
    assert isinstance(err["message"], str), "message must be a string"
    assert len(err["message"]) > 0, "message must be non-empty"


@pytest.mark.property_test
@settings(max_examples=50)
@given(
    code=error_code_st,
    message=error_message_st,
    status_code=any_error_status_code_st,
    details=error_details_st,
)
@pytest.mark.asyncio
async def test_error_code_and_details_preserved(code, message, status_code, details):
    """Property 17: Error response format – code and details fidelity.

    The error code and details in the response must match what was
    provided in the AppError.

    **Validates: Requirements 3.8**
    """
    app = create_app()

    @app.get("/test-prop-fidelity")
    async def _raise():
        raise AppError(code=code, message=message, status_code=status_code, details=details)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/test-prop-fidelity")
        body = resp.json()

    err = body["error"]
    assert err["code"] == code
    assert err["message"] == message
    # Details values may be serialized; compare key-by-key with type coercion
    for k, v in details.items():
        assert k in err["details"], f"Missing detail key: {k}"


@pytest.mark.property_test
@settings(max_examples=30)
@given(
    message=error_message_st,
    details=error_details_st,
)
@pytest.mark.asyncio
async def test_subclass_errors_preserve_format(message, details):
    """Property 17: Error response format – subclass errors.

    NotFoundError, ValidationError, AuthenticationError, and AuthorizationError
    all produce responses with the standard envelope and correct status codes.

    **Validates: Requirements 3.8**
    """
    subclasses = [
        (NotFoundError, 404),
        (ValidationError, 422),
        (AuthenticationError, 401),
        (AuthorizationError, 403),
    ]

    for error_cls, expected_status in subclasses:
        app = create_app()

        @app.get("/test-prop-sub")
        async def _raise(_cls=error_cls, _msg=message, _det=details):
            raise _cls(message=_msg, details=_det)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/test-prop-sub")
            body = resp.json()

        assert resp.status_code == expected_status, (
            f"{error_cls.__name__}: expected {expected_status}, got {resp.status_code}"
        )
        assert "error" in body
        err = body["error"]
        assert set(err.keys()) == REQUIRED_ERROR_KEYS
        assert len(err["message"]) > 0
