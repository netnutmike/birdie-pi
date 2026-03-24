"""Tests for BirdWeather integration client.

Covers:
- Detection upload with required metadata
- Retry with exponential backoff
- Rate limiting
- Credential validation
- Error handling

All HTTP calls are mocked using httpx transport mocking.
"""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from api.birdweather import (
    BirdWeatherClient,
    BirdWeatherConfig,
    RateLimiter,
    UploadResult,
)


# ---- Helpers ----------------------------------------------------------------

def _config(**overrides) -> BirdWeatherConfig:
    defaults = dict(
        api_key="test-api-key",
        station_id="test-station-123",
        base_url="https://app.birdweather.com/api/v1",
        enabled=True,
        max_retries=3,
        base_delay=0.01,  # tiny delays for fast tests
        max_delay=0.1,
        rate_limit_per_minute=60,  # generous for tests
        timeout=5.0,
    )
    defaults.update(overrides)
    return BirdWeatherConfig(**defaults)


def _detection_data(**overrides) -> dict:
    defaults = dict(
        species_common_name="American Robin",
        species_scientific_name="Turdus migratorius",
        confidence=0.92,
        detected_at="2024-06-15T10:30:00Z",
        latitude=40.7128,
        longitude=-74.0060,
        listener_id="pi-01",
    )
    defaults.update(overrides)
    return defaults


class MockTransport(httpx.AsyncBaseTransport):
    """Mock transport that returns pre-configured responses."""

    def __init__(self, responses: list[httpx.Response] | None = None):
        self._responses = list(responses or [])
        self._call_count = 0
        self.requests: list[httpx.Request] = []

    def add_response(self, response: httpx.Response) -> None:
        self._responses.append(response)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self._call_count < len(self._responses):
            resp = self._responses[self._call_count]
        else:
            resp = self._responses[-1] if self._responses else httpx.Response(500)
        self._call_count += 1
        return resp

    @property
    def call_count(self) -> int:
        return self._call_count


class ErrorTransport(httpx.AsyncBaseTransport):
    """Mock transport that raises network errors."""

    def __init__(self, error: Exception | None = None):
        self._error = error or httpx.ConnectError("Connection refused")
        self._call_count = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self._call_count += 1
        raise self._error

    @property
    def call_count(self) -> int:
        return self._call_count


# ---- Upload Detection Tests -------------------------------------------------

class TestUploadDetection:
    async def test_successful_upload(self):
        transport = MockTransport([
            httpx.Response(201, json={"id": "det-1", "status": "created"}),
        ])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(), http_client=client)
            result = await bw.upload_detection(_detection_data())

        assert result.success is True
        assert result.status_code == 201
        assert result.attempts == 1
        assert result.response_data == {"id": "det-1", "status": "created"}

    async def test_upload_includes_required_metadata(self):
        transport = MockTransport([httpx.Response(201, json={})])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(), http_client=client)
            await bw.upload_detection(_detection_data())

        assert len(transport.requests) == 1
        import json
        body = json.loads(transport.requests[0].content)
        assert body["confidence"] == 0.92
        assert body["timestamp"] == "2024-06-15T10:30:00Z"
        assert body["location"]["latitude"] == 40.7128
        assert body["location"]["longitude"] == -74.0060
        assert body["species"]["commonName"] == "American Robin"
        assert body["species"]["scientificName"] == "Turdus migratorius"

    async def test_upload_sends_auth_header(self):
        transport = MockTransport([httpx.Response(201, json={})])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(api_key="my-secret-key"), http_client=client)
            await bw.upload_detection(_detection_data())

        assert transport.requests[0].headers["authorization"] == "Bearer my-secret-key"

    async def test_upload_uses_correct_url(self):
        transport = MockTransport([httpx.Response(201, json={})])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(
                _config(station_id="station-42", base_url="https://api.example.com"),
                http_client=client,
            )
            await bw.upload_detection(_detection_data())

        assert str(transport.requests[0].url) == (
            "https://api.example.com/stations/station-42/detections"
        )

    async def test_upload_disabled_returns_failure(self):
        transport = MockTransport()
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(enabled=False), http_client=client)
            result = await bw.upload_detection(_detection_data())

        assert result.success is False
        assert "disabled" in result.error
        assert transport.call_count == 0


# ---- Retry with Exponential Backoff Tests -----------------------------------

class TestRetryWithBackoff:
    async def test_retries_on_server_error(self):
        transport = MockTransport([
            httpx.Response(500, text="Internal Server Error"),
            httpx.Response(500, text="Internal Server Error"),
            httpx.Response(201, json={"id": "det-1"}),
        ])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(max_retries=3), http_client=client)
            result = await bw.upload_detection(_detection_data())

        assert result.success is True
        assert result.attempts == 3
        assert transport.call_count == 3

    async def test_retries_on_429_rate_limit(self):
        transport = MockTransport([
            httpx.Response(429, text="Too Many Requests"),
            httpx.Response(201, json={}),
        ])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(max_retries=3), http_client=client)
            result = await bw.upload_detection(_detection_data())

        assert result.success is True
        assert result.attempts == 2

    async def test_retries_on_network_error(self):
        """Network errors should trigger retries."""
        call_count = 0

        class MixedTransport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                nonlocal call_count
                call_count += 1
                if call_count <= 2:
                    raise httpx.ConnectError("Connection refused")
                return httpx.Response(201, json={})

        async with httpx.AsyncClient(transport=MixedTransport()) as client:
            bw = BirdWeatherClient(_config(max_retries=3), http_client=client)
            result = await bw.upload_detection(_detection_data())

        assert result.success is True
        assert result.attempts == 3

    async def test_no_retry_on_client_error(self):
        """4xx errors (except 429) should not be retried."""
        transport = MockTransport([
            httpx.Response(400, text="Bad Request"),
        ])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(max_retries=3), http_client=client)
            result = await bw.upload_detection(_detection_data())

        assert result.success is False
        assert result.status_code == 400
        assert result.attempts == 1
        assert transport.call_count == 1

    async def test_no_retry_on_403(self):
        transport = MockTransport([
            httpx.Response(403, text="Forbidden"),
        ])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(max_retries=3), http_client=client)
            result = await bw.upload_detection(_detection_data())

        assert result.success is False
        assert result.attempts == 1

    async def test_all_retries_exhausted(self):
        transport = MockTransport([
            httpx.Response(500, text="Error"),
            httpx.Response(500, text="Error"),
            httpx.Response(500, text="Error"),
        ])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(max_retries=3), http_client=client)
            result = await bw.upload_detection(_detection_data())

        assert result.success is False
        assert result.attempts == 3
        assert "All 3 attempts failed" in result.error

    async def test_exponential_backoff_delays(self):
        """Verify that delays increase exponentially between retries."""
        transport = MockTransport([
            httpx.Response(500, text="Error"),
            httpx.Response(500, text="Error"),
            httpx.Response(500, text="Error"),
        ])
        sleep_calls: list[float] = []
        original_sleep = asyncio.sleep

        async def mock_sleep(delay):
            sleep_calls.append(delay)
            # Don't actually sleep in tests

        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(
                _config(max_retries=3, base_delay=1.0, max_delay=60.0),
                http_client=client,
            )
            with patch("api.birdweather.asyncio.sleep", side_effect=mock_sleep):
                await bw.upload_detection(_detection_data())

        # 2 sleeps for 3 attempts (no sleep after last attempt)
        assert len(sleep_calls) == 2
        # First delay: base_delay * 2^0 = 1.0
        assert sleep_calls[0] == pytest.approx(1.0)
        # Second delay: base_delay * 2^1 = 2.0
        assert sleep_calls[1] == pytest.approx(2.0)

    async def test_backoff_respects_max_delay(self):
        """Delays should be capped at max_delay."""
        transport = MockTransport([
            httpx.Response(500, text="Error"),
            httpx.Response(500, text="Error"),
            httpx.Response(500, text="Error"),
            httpx.Response(500, text="Error"),
        ])
        sleep_calls: list[float] = []

        async def mock_sleep(delay):
            sleep_calls.append(delay)

        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(
                _config(max_retries=4, base_delay=1.0, max_delay=3.0),
                http_client=client,
            )
            with patch("api.birdweather.asyncio.sleep", side_effect=mock_sleep):
                await bw.upload_detection(_detection_data())

        # Delays: 1.0, 2.0, 3.0 (capped from 4.0)
        assert len(sleep_calls) == 3
        assert sleep_calls[0] == pytest.approx(1.0)
        assert sleep_calls[1] == pytest.approx(2.0)
        assert sleep_calls[2] == pytest.approx(3.0)  # capped


# ---- Rate Limiting Tests ----------------------------------------------------

class TestRateLimiter:
    async def test_allows_requests_under_limit(self):
        limiter = RateLimiter(max_per_minute=5)
        for _ in range(5):
            await limiter.acquire()
        assert limiter.current_count == 5

    async def test_blocks_when_limit_reached(self):
        """When limit is reached, acquire should wait until a slot opens."""
        limiter = RateLimiter(max_per_minute=2)

        # Fill up the window
        await limiter.acquire()
        await limiter.acquire()

        # Manually expire the oldest timestamp
        limiter._timestamps[0] = time.monotonic() - 61.0

        # Should succeed now since oldest expired
        await limiter.acquire()
        assert limiter.current_count == 2  # 1 expired + 1 new = 2 in window

    async def test_prune_removes_old_timestamps(self):
        limiter = RateLimiter(max_per_minute=10)
        # Add some old timestamps
        old_time = time.monotonic() - 120.0
        limiter._timestamps = [old_time, old_time + 1, time.monotonic()]
        limiter._prune(time.monotonic())
        assert len(limiter._timestamps) == 1

    async def test_current_count_reflects_window(self):
        limiter = RateLimiter(max_per_minute=10)
        await limiter.acquire()
        await limiter.acquire()
        assert limiter.current_count == 2

        # Expire all
        limiter._timestamps = [time.monotonic() - 120.0 for _ in limiter._timestamps]
        assert limiter.current_count == 0


class TestRateLimitingIntegration:
    async def test_rate_limiter_used_during_upload(self):
        """Each upload attempt should go through the rate limiter."""
        transport = MockTransport([httpx.Response(201, json={})])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(rate_limit_per_minute=60), http_client=client)
            await bw.upload_detection(_detection_data())

        assert bw.rate_limiter.current_count == 1

    async def test_retries_also_rate_limited(self):
        """Each retry attempt should also consume a rate limit slot."""
        transport = MockTransport([
            httpx.Response(500, text="Error"),
            httpx.Response(201, json={}),
        ])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(max_retries=3), http_client=client)
            await bw.upload_detection(_detection_data())

        # 2 attempts = 2 rate limit slots consumed
        assert bw.rate_limiter.current_count == 2


# ---- Credential Validation Tests --------------------------------------------

class TestValidateCredentials:
    async def test_valid_credentials(self):
        transport = MockTransport([httpx.Response(200, json={"station": "ok"})])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(), http_client=client)
            result = await bw.validate_credentials()

        assert result is True

    async def test_invalid_credentials(self):
        transport = MockTransport([httpx.Response(401, text="Unauthorized")])
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(), http_client=client)
            result = await bw.validate_credentials()

        assert result is False

    async def test_network_error_returns_false(self):
        transport = ErrorTransport()
        async with httpx.AsyncClient(transport=transport) as client:
            bw = BirdWeatherClient(_config(), http_client=client)
            result = await bw.validate_credentials()

        assert result is False


# ---- Payload Building Tests -------------------------------------------------

class TestBuildPayload:
    def test_payload_structure(self):
        data = _detection_data()
        payload = BirdWeatherClient._build_payload(data)

        assert payload["species"]["commonName"] == "American Robin"
        assert payload["species"]["scientificName"] == "Turdus migratorius"
        assert payload["confidence"] == 0.92
        assert payload["timestamp"] == "2024-06-15T10:30:00Z"
        assert payload["location"]["latitude"] == 40.7128
        assert payload["location"]["longitude"] == -74.0060
        assert payload["listenerId"] == "pi-01"

    def test_payload_with_missing_optional_fields(self):
        data = {"confidence": 0.5, "detected_at": "2024-01-01T00:00:00Z"}
        payload = BirdWeatherClient._build_payload(data)

        assert payload["species"]["commonName"] == ""
        assert payload["species"]["scientificName"] == ""
        assert payload["location"]["latitude"] == 0.0
        assert payload["location"]["longitude"] == 0.0
        assert payload["listenerId"] is None


# ---- Client Lifecycle Tests -------------------------------------------------

class TestClientLifecycle:
    async def test_close_owned_client(self):
        """Client created internally should be closed on close()."""
        bw = BirdWeatherClient(_config())
        await bw.close()
        # No error means success; the internal client was closed

    async def test_close_external_client_not_closed(self):
        """Externally provided client should NOT be closed by BirdWeatherClient."""
        transport = MockTransport()
        client = httpx.AsyncClient(transport=transport)
        bw = BirdWeatherClient(_config(), http_client=client)
        await bw.close()
        # External client should still be usable
        assert not client.is_closed
        await client.aclose()
