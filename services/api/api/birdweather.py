"""BirdWeather integration client for uploading detections.

Implements:
- Detection upload with required metadata (location, timestamp, confidence)
- Retry with exponential backoff on failures
- Rate limiting to respect BirdWeather API limits

Validates: Requirements 8.1, 8.3, 8.4, 8.5
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger(__name__)


@dataclass
class BirdWeatherConfig:
    """Configuration for BirdWeather integration."""

    api_key: str
    station_id: str
    base_url: str = "https://app.birdweather.com/api/v1"
    enabled: bool = True
    max_retries: int = 4
    base_delay: float = 1.0
    max_delay: float = 60.0
    rate_limit_per_minute: int = 10
    timeout: float = 30.0


class RateLimiter:
    """Token-bucket style rate limiter for API calls.

    Tracks timestamps of recent calls and enforces a maximum number
    of calls per 60-second sliding window.
    """

    def __init__(self, max_per_minute: int) -> None:
        self._max_per_minute = max_per_minute
        self._timestamps: list[float] = []

    def _prune(self, now: float) -> None:
        """Remove timestamps older than 60 seconds."""
        cutoff = now - 60.0
        self._timestamps = [t for t in self._timestamps if t > cutoff]

    async def acquire(self) -> None:
        """Wait until a request slot is available."""
        while True:
            now = time.monotonic()
            self._prune(now)
            if len(self._timestamps) < self._max_per_minute:
                self._timestamps.append(now)
                return
            # Wait until the oldest timestamp expires from the window
            wait_time = 60.0 - (now - self._timestamps[0])
            if wait_time > 0:
                await asyncio.sleep(wait_time)

    @property
    def current_count(self) -> int:
        """Number of calls in the current 60-second window."""
        self._prune(time.monotonic())
        return len(self._timestamps)


@dataclass
class UploadResult:
    """Result of a BirdWeather upload attempt."""

    success: bool
    status_code: Optional[int] = None
    response_data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    attempts: int = 0


class BirdWeatherClient:
    """Client for uploading detections to the BirdWeather API.

    Handles retry with exponential backoff and rate limiting.
    """

    def __init__(
        self,
        config: BirdWeatherConfig,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self._config = config
        self._rate_limiter = RateLimiter(config.rate_limit_per_minute)
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=config.timeout)

    @property
    def config(self) -> BirdWeatherConfig:
        return self._config

    @property
    def rate_limiter(self) -> RateLimiter:
        return self._rate_limiter

    async def close(self) -> None:
        """Close the underlying HTTP client if we own it."""
        if self._owns_client:
            await self._client.aclose()

    async def validate_credentials(self) -> bool:
        """Validate the API key and station ID by hitting the station endpoint.

        Returns:
            True if credentials are valid, False otherwise.
        """
        try:
            await self._rate_limiter.acquire()
            url = f"{self._config.base_url}/stations/{self._config.station_id}"
            response = await self._client.get(
                url,
                headers=self._auth_headers(),
            )
            return response.status_code == 200
        except httpx.HTTPError as exc:
            logger.warning("BirdWeather credential validation failed: %s", exc)
            return False

    async def upload_detection(
        self,
        detection_data: Dict[str, Any],
    ) -> UploadResult:
        """Upload a detection to BirdWeather with retry and rate limiting.

        Args:
            detection_data: Detection metadata. Expected keys:
                - species_common_name (str)
                - species_scientific_name (str)
                - confidence (float, 0-1)
                - detected_at (str, ISO-8601 timestamp)
                - latitude (float)
                - longitude (float)
                - listener_id (str, optional)

        Returns:
            UploadResult with success status and details.
        """
        if not self._config.enabled:
            return UploadResult(success=False, error="BirdWeather integration is disabled")

        payload = self._build_payload(detection_data)
        url = f"{self._config.base_url}/stations/{self._config.station_id}/detections"

        last_error: Optional[str] = None
        for attempt in range(1, self._config.max_retries + 1):
            try:
                await self._rate_limiter.acquire()
                response = await self._client.post(
                    url,
                    json=payload,
                    headers=self._auth_headers(),
                )

                if response.status_code in (200, 201):
                    logger.info(
                        "BirdWeather upload succeeded on attempt %d for %s",
                        attempt,
                        detection_data.get("species_common_name", "unknown"),
                    )
                    return UploadResult(
                        success=True,
                        status_code=response.status_code,
                        response_data=response.json() if response.content else None,
                        attempts=attempt,
                    )

                # Non-retryable client errors (4xx except 429)
                if 400 <= response.status_code < 500 and response.status_code != 429:
                    error_msg = f"Client error {response.status_code}: {response.text}"
                    logger.error("BirdWeather upload failed (non-retryable): %s", error_msg)
                    return UploadResult(
                        success=False,
                        status_code=response.status_code,
                        error=error_msg,
                        attempts=attempt,
                    )

                # Retryable: 429 (rate limited) or 5xx server errors
                last_error = f"HTTP {response.status_code}: {response.text}"
                logger.warning(
                    "BirdWeather upload attempt %d/%d failed: %s",
                    attempt,
                    self._config.max_retries,
                    last_error,
                )

            except httpx.HTTPError as exc:
                last_error = f"Network error: {exc}"
                logger.warning(
                    "BirdWeather upload attempt %d/%d failed: %s",
                    attempt,
                    self._config.max_retries,
                    last_error,
                )

            # Exponential backoff before next retry (skip after last attempt)
            if attempt < self._config.max_retries:
                delay = min(
                    self._config.base_delay * (2 ** (attempt - 1)),
                    self._config.max_delay,
                )
                await asyncio.sleep(delay)

        return UploadResult(
            success=False,
            error=f"All {self._config.max_retries} attempts failed. Last error: {last_error}",
            attempts=self._config.max_retries,
        )

    def _auth_headers(self) -> Dict[str, str]:
        """Build authorization headers."""
        return {
            "Authorization": f"Bearer {self._config.api_key}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def _build_payload(detection_data: Dict[str, Any]) -> Dict[str, Any]:
        """Build the BirdWeather API payload from detection data.

        Includes required metadata: location, timestamp, confidence.
        """
        return {
            "species": {
                "commonName": detection_data.get("species_common_name", ""),
                "scientificName": detection_data.get("species_scientific_name", ""),
            },
            "confidence": detection_data.get("confidence", 0.0),
            "timestamp": detection_data.get("detected_at", ""),
            "location": {
                "latitude": detection_data.get("latitude", 0.0),
                "longitude": detection_data.get("longitude", 0.0),
            },
            "listenerId": detection_data.get("listener_id"),
        }
