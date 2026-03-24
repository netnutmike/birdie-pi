"""Property-based tests for BirdWeather integration.

Feature: modular-birdnet
- Property 31: BirdWeather upload when enabled
- Property 32: BirdWeather retry with exponential backoff
- Property 33: BirdWeather rate limiting

Validates: Requirements 8.1, 8.3, 8.4, 8.5

Uses Hypothesis to generate random detection data, retry counts, and rate
limit parameters, then verifies upload behaviour, backoff delays, and rate
limiting invariants.
"""

from __future__ import annotations

import asyncio
import time
from unittest.mock import patch

import httpx
import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st

from api.birdweather import (
    BirdWeatherClient,
    BirdWeatherConfig,
    RateLimiter,
)

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Confidence values in valid range [0, 1]
confidence_st = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

# Latitude / longitude
latitude_st = st.floats(min_value=-90.0, max_value=90.0, allow_nan=False)
longitude_st = st.floats(min_value=-180.0, max_value=180.0, allow_nan=False)

# Species names: non-empty printable strings
species_name_st = st.text(min_size=1, max_size=60).filter(lambda s: s.strip())

# Listener IDs
listener_id_st = st.text(min_size=1, max_size=30).filter(lambda s: s.strip())

# ISO-8601 timestamps (simplified)
timestamp_st = st.from_regex(
    r"20[0-9]{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]Z",
    fullmatch=True,
)

# API keys / station IDs (ASCII-safe for HTTP headers and URLs)
_ascii_safe = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
api_key_st = st.text(alphabet=_ascii_safe, min_size=1, max_size=40)
station_id_st = st.text(alphabet=_ascii_safe, min_size=1, max_size=30)

# Retry counts (1–8 to keep tests fast)
retry_count_st = st.integers(min_value=1, max_value=8)

# Base delay and max delay for backoff
base_delay_st = st.floats(min_value=0.001, max_value=5.0, allow_nan=False, allow_infinity=False)
max_delay_st = st.floats(min_value=0.01, max_value=120.0, allow_nan=False, allow_infinity=False)

# Rate limit per minute
rate_limit_st = st.integers(min_value=1, max_value=200)


def _detection_data(
    common_name: str = "American Robin",
    scientific_name: str = "Turdus migratorius",
    confidence: float = 0.9,
    detected_at: str = "2024-06-15T10:30:00Z",
    latitude: float = 40.7128,
    longitude: float = -74.006,
    listener_id: str = "pi-01",
) -> dict:
    return dict(
        species_common_name=common_name,
        species_scientific_name=scientific_name,
        confidence=confidence,
        detected_at=detected_at,
        latitude=latitude,
        longitude=longitude,
        listener_id=listener_id,
    )


def _config(**overrides) -> BirdWeatherConfig:
    defaults = dict(
        api_key="test-key",
        station_id="test-station",
        base_url="https://app.birdweather.com/api/v1",
        enabled=True,
        max_retries=3,
        base_delay=0.001,
        max_delay=0.1,
        rate_limit_per_minute=200,
        timeout=5.0,
    )
    defaults.update(overrides)
    return BirdWeatherConfig(**defaults)


class _MockTransport(httpx.AsyncBaseTransport):
    """Returns a fixed status code for every request."""

    def __init__(self, status: int = 201, json_body: dict | None = None):
        self._status = status
        self._json = json_body or {}
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self._status, json=self._json)



# ---------------------------------------------------------------------------
# Property 31: BirdWeather upload when enabled
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    common_name=species_name_st,
    scientific_name=species_name_st,
    confidence=confidence_st,
    detected_at=timestamp_st,
    latitude=latitude_st,
    longitude=longitude_st,
    listener_id=listener_id_st,
    api_key=api_key_st,
    station_id=station_id_st,
)
@pytest.mark.asyncio
async def test_upload_succeeds_with_valid_data_when_enabled(
    common_name,
    scientific_name,
    confidence,
    detected_at,
    latitude,
    longitude,
    listener_id,
    api_key,
    station_id,
):
    """Property 31: BirdWeather upload when enabled – success path.

    For any valid detection data with BirdWeather enabled, upload should
    succeed (2xx) and the payload should contain all required metadata
    (species, confidence, timestamp, location).

    **Validates: Requirements 8.1, 8.3**
    """
    transport = _MockTransport(status=201, json_body={"id": "det-1"})
    async with httpx.AsyncClient(transport=transport) as client:
        bw = BirdWeatherClient(
            _config(api_key=api_key, station_id=station_id),
            http_client=client,
        )
        result = await bw.upload_detection(
            _detection_data(
                common_name=common_name,
                scientific_name=scientific_name,
                confidence=confidence,
                detected_at=detected_at,
                latitude=latitude,
                longitude=longitude,
                listener_id=listener_id,
            )
        )

    assert result.success is True, f"Upload should succeed, got error: {result.error}"
    assert result.status_code == 201

    # Verify the request was sent with required metadata
    import json

    assert len(transport.requests) == 1
    body = json.loads(transport.requests[0].content)
    assert body["species"]["commonName"] == common_name
    assert body["species"]["scientificName"] == scientific_name
    assert body["confidence"] == confidence
    assert body["timestamp"] == detected_at
    assert body["location"]["latitude"] == latitude
    assert body["location"]["longitude"] == longitude


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    status_code=st.sampled_from([400, 401, 403, 404]),
    common_name=species_name_st,
    confidence=confidence_st,
)
@pytest.mark.asyncio
async def test_upload_fails_clearly_on_client_error(
    status_code,
    common_name,
    confidence,
):
    """Property 31: BirdWeather upload when enabled – clear failure.

    For any valid detection data, when the server returns a non-retryable
    client error (4xx except 429), the result should indicate failure with
    a clear error message.

    **Validates: Requirements 8.1, 8.3**
    """
    transport = _MockTransport(status=status_code)
    async with httpx.AsyncClient(transport=transport) as client:
        bw = BirdWeatherClient(_config(), http_client=client)
        result = await bw.upload_detection(
            _detection_data(common_name=common_name, confidence=confidence)
        )

    assert result.success is False
    assert result.error is not None and len(result.error) > 0
    assert result.status_code == status_code


# ---------------------------------------------------------------------------
# Property 32: BirdWeather retry with exponential backoff
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    max_retries=retry_count_st,
    base_delay=base_delay_st,
    max_delay=max_delay_st,
)
@pytest.mark.asyncio
async def test_backoff_delays_increase_exponentially_and_cap(
    max_retries,
    base_delay,
    max_delay,
):
    """Property 32: BirdWeather retry with exponential backoff.

    For any number of retries, delays should increase exponentially
    (base_delay * 2^i) and be capped at max_delay.

    **Validates: Requirements 8.4**
    """
    assume(max_delay >= base_delay)

    # All attempts fail with 500 so we exercise every retry
    responses = [httpx.Response(500, text="Error")] * max_retries
    call_count = 0

    class _FailTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            nonlocal call_count
            call_count += 1
            idx = min(call_count - 1, len(responses) - 1)
            return responses[idx]

    sleep_calls: list[float] = []

    async def mock_sleep(delay):
        sleep_calls.append(delay)

    async with httpx.AsyncClient(transport=_FailTransport()) as client:
        bw = BirdWeatherClient(
            _config(
                max_retries=max_retries,
                base_delay=base_delay,
                max_delay=max_delay,
            ),
            http_client=client,
        )
        with patch("api.birdweather.asyncio.sleep", side_effect=mock_sleep):
            result = await bw.upload_detection(_detection_data())

    # Number of sleeps = max_retries - 1 (no sleep after last attempt)
    expected_sleeps = max(0, max_retries - 1)
    assert len(sleep_calls) == expected_sleeps, (
        f"Expected {expected_sleeps} sleeps for {max_retries} retries, got {len(sleep_calls)}"
    )

    # Each delay should be min(base_delay * 2^i, max_delay)
    for i, actual_delay in enumerate(sleep_calls):
        expected = min(base_delay * (2 ** i), max_delay)
        assert actual_delay == pytest.approx(expected, rel=1e-6), (
            f"Sleep {i}: expected {expected}, got {actual_delay}"
        )

    # All retries exhausted → failure
    assert result.success is False
    assert result.attempts == max_retries


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    fail_count=st.integers(min_value=1, max_value=5),
)
@pytest.mark.asyncio
async def test_retry_eventually_succeeds(fail_count):
    """Property 32: BirdWeather retry with exponential backoff – recovery.

    For any number of transient failures followed by a success, the client
    should retry and eventually return a successful result.

    **Validates: Requirements 8.4**
    """
    max_retries = fail_count + 1  # enough room to succeed
    call_count = 0

    class _RecoverTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            nonlocal call_count
            call_count += 1
            if call_count <= fail_count:
                return httpx.Response(500, text="Error")
            return httpx.Response(201, json={"id": "ok"})

    async def mock_sleep(delay):
        pass  # skip actual sleeping

    async with httpx.AsyncClient(transport=_RecoverTransport()) as client:
        bw = BirdWeatherClient(
            _config(max_retries=max_retries, base_delay=0.001, max_delay=0.01),
            http_client=client,
        )
        with patch("api.birdweather.asyncio.sleep", side_effect=mock_sleep):
            result = await bw.upload_detection(_detection_data())

    assert result.success is True
    assert result.attempts == fail_count + 1


# ---------------------------------------------------------------------------
# Property 33: BirdWeather rate limiting
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    max_per_minute=st.integers(min_value=1, max_value=50),
    num_acquires=st.integers(min_value=1, max_value=50),
)
@pytest.mark.asyncio
async def test_rate_limiter_never_exceeds_max(max_per_minute, num_acquires):
    """Property 33: BirdWeather rate limiting.

    Rate limiter should never allow more than max_per_minute calls in
    any 60-second window.

    **Validates: Requirements 8.5**
    """
    limiter = RateLimiter(max_per_minute=max_per_minute)
    acquired = 0

    for _ in range(min(num_acquires, max_per_minute)):
        await limiter.acquire()
        acquired += 1

    # current_count must never exceed max_per_minute
    assert limiter.current_count <= max_per_minute, (
        f"Rate limiter allowed {limiter.current_count} calls, "
        f"max is {max_per_minute}"
    )
    assert limiter.current_count == acquired


@pytest.mark.property_test
@settings(max_examples=30, deadline=None)
@given(
    max_per_minute=st.integers(min_value=2, max_value=30),
)
@pytest.mark.asyncio
async def test_rate_limiter_expired_slots_freed(max_per_minute):
    """Property 33: BirdWeather rate limiting – slot expiry.

    After timestamps expire from the 60-second window, those slots
    should be freed and new acquires should succeed.

    **Validates: Requirements 8.5**
    """
    limiter = RateLimiter(max_per_minute=max_per_minute)

    # Fill all slots
    for _ in range(max_per_minute):
        await limiter.acquire()

    assert limiter.current_count == max_per_minute

    # Expire all timestamps by backdating them
    old_time = time.monotonic() - 120.0
    limiter._timestamps = [old_time] * max_per_minute

    # After expiry, current_count should be 0
    assert limiter.current_count == 0

    # Should be able to acquire again
    await limiter.acquire()
    assert limiter.current_count == 1


@pytest.mark.property_test
@settings(max_examples=20, deadline=None)
@given(
    rate_limit=st.integers(min_value=5, max_value=100),
    num_uploads=st.integers(min_value=1, max_value=20),
)
@pytest.mark.asyncio
async def test_uploads_consume_rate_limit_slots(rate_limit, num_uploads):
    """Property 33: BirdWeather rate limiting – integration with uploads.

    Each upload attempt (including retries) should consume a rate limit
    slot, and the total consumed should never exceed the limit.

    **Validates: Requirements 8.5**
    """
    assume(num_uploads <= rate_limit)

    transport = _MockTransport(status=201, json_body={"id": "ok"})
    async with httpx.AsyncClient(transport=transport) as client:
        bw = BirdWeatherClient(
            _config(rate_limit_per_minute=rate_limit),
            http_client=client,
        )
        for _ in range(num_uploads):
            await bw.upload_detection(_detection_data())

    assert bw.rate_limiter.current_count == num_uploads
    assert bw.rate_limiter.current_count <= rate_limit
