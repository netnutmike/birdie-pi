"""Audio segment publishing to the message queue.

Formats audio segments as JSON messages with base64-encoded audio data
and publishes them via the shared MessagePublisher interface. Includes
local file-based buffering for network failure resilience.

Requirements:
    1.4 - Transmit completed audio segments to the message queue
    1.5 - Include device identifier and timestamp metadata
    1.6 - Buffer locally when network connectivity is lost
"""

from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path
from typing import Any

from birdnet_shared.logging import get_logger
from birdnet_shared.models import AudioSegment
from birdnet_shared.mq.base import MessagePublisher

logger = get_logger(__name__)


class AudioSegmentPublisher:
    """Publish audio segments to a message queue with local buffering on failure.

    Args:
        publisher: A connected ``MessagePublisher`` instance.
        topic: The queue/stream topic name to publish to.
        buffer_path: Directory for buffering messages when publishing fails.
        max_buffer_size_mb: Maximum size of the local buffer directory in MB.
    """

    def __init__(
        self,
        publisher: MessagePublisher,
        topic: str,
        buffer_path: str = "/data/buffer",
        max_buffer_size_mb: int = 1000,
    ) -> None:
        self._publisher = publisher
        self._topic = topic
        self._buffer_path = Path(buffer_path)
        self._max_buffer_size_bytes = max_buffer_size_mb * 1024 * 1024

    def format_message(self, segment: AudioSegment) -> dict[str, Any]:
        """Convert an ``AudioSegment`` to a message dict with base64-encoded audio.

        The returned dict matches the message format defined in the design doc.
        """
        return {
            "listener_id": segment.listener_id,
            "timestamp": segment.timestamp.isoformat(),
            "audio_data": base64.b64encode(segment.data).decode("ascii"),
            "sample_rate": segment.sample_rate,
            "channels": segment.channels,
            "format": segment.format,
            "duration_seconds": segment.duration_seconds,
        }

    def publish(self, segment: AudioSegment) -> bool:
        """Format and publish an audio segment to the message queue.

        On ``ConnectionError`` the message is saved to the local buffer
        directory so it can be retried later via :meth:`flush_buffer`.

        Returns:
            ``True`` if the message was published successfully, ``False``
            if it was buffered locally due to a connection failure.
        """
        message = self.format_message(segment)

        try:
            self._publisher.publish(self._topic, message)
            logger.debug(
                "Published audio segment",
                extra={
                    "context": {
                        "listener_id": segment.listener_id,
                        "topic": self._topic,
                    }
                },
            )
            return True
        except ConnectionError:
            logger.warning(
                "Publish failed, buffering locally",
                extra={
                    "context": {
                        "listener_id": segment.listener_id,
                        "topic": self._topic,
                    }
                },
            )
            self._save_to_buffer(message)
            return False

    def flush_buffer(self) -> int:
        """Publish any locally buffered messages in chronological order.

        Returns:
            The number of buffered messages successfully published.
        """
        if not self._buffer_path.exists():
            return 0

        files = sorted(self._buffer_path.glob("*.json"))
        if not files:
            return 0

        published = 0
        for filepath in files:
            try:
                data = json.loads(filepath.read_text(encoding="utf-8"))
                self._publisher.publish(self._topic, data)
                filepath.unlink()
                published += 1
            except ConnectionError:
                logger.warning(
                    "Flush interrupted – connection lost again",
                    extra={"context": {"remaining": len(files) - published}},
                )
                break
            except Exception as exc:
                logger.error(
                    "Failed to flush buffered message",
                    extra={"context": {"file": str(filepath), "error": str(exc)}},
                )
                # Skip corrupt files
                filepath.unlink(missing_ok=True)

        if published:
            logger.info(
                "Flushed buffered messages",
                extra={"context": {"count": published}},
            )
        return published

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _save_to_buffer(self, message: dict[str, Any]) -> None:
        """Persist a message as a JSON file in the buffer directory."""
        self._buffer_path.mkdir(parents=True, exist_ok=True)

        # Enforce max buffer size – drop oldest files if over limit
        self._enforce_buffer_limit()

        filename = f"{time.time_ns()}.json"
        filepath = self._buffer_path / filename
        filepath.write_text(json.dumps(message), encoding="utf-8")

        logger.debug(
            "Buffered message to disk",
            extra={"context": {"path": str(filepath)}},
        )

    def _enforce_buffer_limit(self) -> None:
        """Remove oldest buffered files if total size exceeds the limit."""
        if not self._buffer_path.exists():
            return

        files = sorted(self._buffer_path.glob("*.json"))
        total_size = sum(f.stat().st_size for f in files)

        while total_size > self._max_buffer_size_bytes and files:
            oldest = files.pop(0)
            total_size -= oldest.stat().st_size
            oldest.unlink(missing_ok=True)
            logger.debug(
                "Removed oldest buffered file to stay within limit",
                extra={"context": {"removed": str(oldest)}},
            )
