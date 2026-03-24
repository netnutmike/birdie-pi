"""Listener registration with the API backend.

Handles registration on startup, periodic heartbeats, and graceful
unregistration on shutdown. Uses exponential backoff for retry on failures.

Requirements: 1.2 (register listener with API_Backend on startup)
"""

from __future__ import annotations

import threading
import time
from typing import Optional

import httpx

from birdnet_shared.logging import get_logger

logger = get_logger(__name__)

# Retry defaults
_DEFAULT_MAX_RETRIES = 5
_DEFAULT_BASE_DELAY = 1.0  # seconds
_DEFAULT_MAX_DELAY = 60.0  # seconds
_DEFAULT_HTTP_TIMEOUT = 10.0  # seconds


class ListenerRegistration:
    """Manages listener registration, heartbeat, and unregistration with the API backend.

    Args:
        backend_url: Base URL of the API backend (e.g. ``http://api.local:8000``).
        listener_id: Unique identifier for this listener.
        location: Human-readable location name.
        latitude: Optional latitude coordinate.
        longitude: Optional longitude coordinate.
        registration_interval_seconds: Seconds between heartbeat pings.
        max_retries: Maximum number of retry attempts for registration.
        base_delay: Initial delay in seconds for exponential backoff.
        max_delay: Maximum delay in seconds for exponential backoff.
        http_client: Optional ``httpx.Client`` instance (for testing / DI).
    """

    def __init__(
        self,
        backend_url: str,
        listener_id: str,
        location: str,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        registration_interval_seconds: int = 60,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        base_delay: float = _DEFAULT_BASE_DELAY,
        max_delay: float = _DEFAULT_MAX_DELAY,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self._backend_url = backend_url.rstrip("/")
        self._listener_id = listener_id
        self._location = location
        self._latitude = latitude
        self._longitude = longitude
        self._registration_interval = registration_interval_seconds
        self._max_retries = max_retries
        self._base_delay = base_delay
        self._max_delay = max_delay

        self._client = http_client or httpx.Client(timeout=_DEFAULT_HTTP_TIMEOUT)
        self._owns_client = http_client is None

        self._heartbeat_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._registered = False

    @property
    def is_registered(self) -> bool:
        """Whether the listener is currently registered with the backend."""
        return self._registered

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def register(self) -> bool:
        """Register this listener with the API backend.

        Retries with exponential backoff on failure.

        Returns:
            ``True`` if registration succeeded, ``False`` otherwise.
        """
        url = f"{self._backend_url}/api/v1/listeners"
        payload = {
            "id": self._listener_id,
            "location": self._location,
            "latitude": self._latitude,
            "longitude": self._longitude,
        }

        for attempt in range(1, self._max_retries + 1):
            try:
                response = self._client.post(url, json=payload)
                if response.status_code in (200, 201):
                    self._registered = True
                    logger.info(
                        "Listener registered with API backend",
                        extra={"context": {"listener_id": self._listener_id, "attempt": attempt}},
                    )
                    return True

                logger.warning(
                    "Registration returned unexpected status",
                    extra={
                        "context": {
                            "status_code": response.status_code,
                            "attempt": attempt,
                            "listener_id": self._listener_id,
                        }
                    },
                )
            except httpx.HTTPError as exc:
                logger.warning(
                    "Registration request failed",
                    extra={
                        "context": {
                            "error": str(exc),
                            "attempt": attempt,
                            "listener_id": self._listener_id,
                        }
                    },
                )

            if attempt < self._max_retries:
                delay = min(self._base_delay * (2 ** (attempt - 1)), self._max_delay)
                logger.info(
                    "Retrying registration",
                    extra={"context": {"delay_seconds": delay, "attempt": attempt}},
                )
                time.sleep(delay)

        logger.error(
            "Failed to register listener after all retries",
            extra={
                "context": {
                    "listener_id": self._listener_id,
                    "max_retries": self._max_retries,
                }
            },
        )
        return False

    def heartbeat(self) -> bool:
        """Send a heartbeat to the API backend.

        Returns:
            ``True`` if the heartbeat was acknowledged, ``False`` otherwise.
        """
        url = f"{self._backend_url}/api/v1/listeners/{self._listener_id}/heartbeat"

        try:
            response = self._client.put(url)
            if response.status_code in (200, 204):
                logger.debug(
                    "Heartbeat sent",
                    extra={"context": {"listener_id": self._listener_id}},
                )
                return True

            logger.warning(
                "Heartbeat returned unexpected status",
                extra={
                    "context": {
                        "status_code": response.status_code,
                        "listener_id": self._listener_id,
                    }
                },
            )
        except httpx.HTTPError as exc:
            logger.warning(
                "Heartbeat request failed",
                extra={
                    "context": {
                        "error": str(exc),
                        "listener_id": self._listener_id,
                    }
                },
            )
        return False

    def unregister(self) -> None:
        """Unregister this listener from the API backend."""
        url = f"{self._backend_url}/api/v1/listeners/{self._listener_id}"

        try:
            response = self._client.delete(url)
            if response.status_code in (200, 204):
                logger.info(
                    "Listener unregistered",
                    extra={"context": {"listener_id": self._listener_id}},
                )
            else:
                logger.warning(
                    "Unregister returned unexpected status",
                    extra={
                        "context": {
                            "status_code": response.status_code,
                            "listener_id": self._listener_id,
                        }
                    },
                )
        except httpx.HTTPError as exc:
            logger.warning(
                "Unregister request failed",
                extra={"context": {"error": str(exc), "listener_id": self._listener_id}},
            )
        finally:
            self._registered = False

    def start_heartbeat(self) -> None:
        """Start periodic heartbeat in a background thread."""
        if self._heartbeat_thread is not None and self._heartbeat_thread.is_alive():
            logger.warning("Heartbeat thread is already running")
            return

        self._stop_event.clear()
        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop, daemon=True, name="listener-heartbeat"
        )
        self._heartbeat_thread.start()
        logger.info(
            "Heartbeat thread started",
            extra={"context": {"interval_seconds": self._registration_interval}},
        )

    def stop_heartbeat(self) -> None:
        """Stop the heartbeat background thread."""
        self._stop_event.set()
        if self._heartbeat_thread is not None:
            self._heartbeat_thread.join(timeout=5.0)
            self._heartbeat_thread = None
        logger.info("Heartbeat thread stopped")

    def close(self) -> None:
        """Stop heartbeat and close the HTTP client if we own it."""
        self.stop_heartbeat()
        if self._owns_client:
            self._client.close()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _heartbeat_loop(self) -> None:
        """Background loop that sends periodic heartbeats."""
        while not self._stop_event.is_set():
            if self._stop_event.wait(timeout=self._registration_interval):
                break
            self.heartbeat()
