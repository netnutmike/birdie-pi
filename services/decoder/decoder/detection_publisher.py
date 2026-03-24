"""Publish bird detections to the API backend.

Sends detection metadata via HTTP POST and uploads audio clips as
multipart file uploads. Implements retry with exponential backoff
for transient failures (5xx, connection errors).

Requirements: 2.4 (store detection results with confidence scores,
timestamps, and source listener identifiers)
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

import httpx

from birdnet_shared.logging import get_logger
from birdnet_shared.models import Detection

logger = get_logger(__name__)

# Retry defaults
_DEFAULT_MAX_RETRIES = 3
_DEFAULT_BASE_DELAY = 1.0  # seconds
_DEFAULT_MAX_DELAY = 30.0  # seconds
_DEFAULT_HTTP_TIMEOUT = 30.0  # seconds

# HTTP status codes considered transient (retryable)
_TRANSIENT_STATUS_CODES = {500, 502, 503, 504}


class DetectionPublisher:
    """Send detections and audio clips to the API backend.

    Parameters
    ----------
    backend_url:
        Base URL of the API backend (e.g. ``http://api.local:8000``).
    max_retries:
        Maximum number of retry attempts for transient failures.
    base_delay:
        Initial delay in seconds for exponential backoff.
    max_delay:
        Maximum delay in seconds for exponential backoff.
    http_client:
        Optional ``httpx.Client`` instance (for testing / DI).
    """

    def __init__(
        self,
        backend_url: str,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        base_delay: float = _DEFAULT_BASE_DELAY,
        max_delay: float = _DEFAULT_MAX_DELAY,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self._backend_url = backend_url.rstrip("/")
        self._max_retries = max_retries
        self._base_delay = base_delay
        self._max_delay = max_delay

        self._client = http_client or httpx.Client(timeout=_DEFAULT_HTTP_TIMEOUT)
        self._owns_client = http_client is None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def publish_detection(
        self,
        detection: Detection,
        clip_path: str,
        listener_id: str,
    ) -> bool:
        """Send a detection to the API backend.

        Uploads the audio clip as a multipart file and includes all
        required metadata. Retries on transient failures (5xx,
        connection errors) with exponential backoff. Client errors
        (4xx) are *not* retried.

        Parameters
        ----------
        detection:
            The detection to publish.
        clip_path:
            Path to the audio clip file on disk.
        listener_id:
            Identifier of the source listener.

        Returns
        -------
        ``True`` if the detection was published successfully, ``False``
        otherwise.
        """
        url = f"{self._backend_url}/api/v1/detections"
        metadata = self._build_metadata(detection, listener_id)

        for attempt in range(1, self._max_retries + 1):
            try:
                response = self._send_request(url, metadata, clip_path)

                if response.status_code in (200, 201):
                    logger.info(
                        "detection_published",
                        extra={
                            "context": {
                                "detection_id": detection.id,
                                "listener_id": listener_id,
                                "attempt": attempt,
                            }
                        },
                    )
                    return True

                # Client error — do not retry
                if 400 <= response.status_code < 500:
                    logger.error(
                        "detection_publish_client_error",
                        extra={
                            "context": {
                                "detection_id": detection.id,
                                "status_code": response.status_code,
                            }
                        },
                    )
                    return False

                # Transient server error — retry
                logger.warning(
                    "detection_publish_server_error",
                    extra={
                        "context": {
                            "detection_id": detection.id,
                            "status_code": response.status_code,
                            "attempt": attempt,
                        }
                    },
                )

            except httpx.HTTPError as exc:
                logger.warning(
                    "detection_publish_request_failed",
                    extra={
                        "context": {
                            "detection_id": detection.id,
                            "error": str(exc),
                            "attempt": attempt,
                        }
                    },
                )

            if attempt < self._max_retries:
                delay = min(self._base_delay * (2 ** (attempt - 1)), self._max_delay)
                time.sleep(delay)

        logger.error(
            "detection_publish_failed_all_retries",
            extra={
                "context": {
                    "detection_id": detection.id,
                    "max_retries": self._max_retries,
                }
            },
        )
        return False

    def close(self) -> None:
        """Close the HTTP client if we own it."""
        if self._owns_client:
            self._client.close()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_metadata(detection: Detection, listener_id: str) -> dict:
        """Build the metadata dict sent alongside the audio clip."""
        return {
            "species_code": detection.species_code,
            "common_name": detection.common_name,
            "scientific_name": detection.scientific_name,
            "confidence": detection.confidence,
            "detected_at": detection.detected_at.isoformat(),
            "start_time": detection.start_time,
            "end_time": detection.end_time,
            "listener_id": listener_id,
            "audio_clip_path": detection.audio_clip_path or "",
        }

    def _send_request(
        self,
        url: str,
        metadata: dict,
        clip_path: str,
    ) -> httpx.Response:
        """Send the multipart POST request.

        The audio clip is uploaded as a file part named ``audio_clip``.
        Metadata fields are sent as regular form data.
        """
        clip = Path(clip_path)
        if clip.exists():
            with open(clip, "rb") as f:
                files = {"audio_clip": (clip.name, f, "audio/wav")}
                return self._client.post(url, data=metadata, files=files)
        else:
            # No clip file — send metadata only
            return self._client.post(url, data=metadata)
