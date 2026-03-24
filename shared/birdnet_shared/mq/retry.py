"""Retry and dead letter queue handling for failed messages.

Provides a simple in-memory retry tracker that determines whether a
failed message should be retried or moved to a dead letter queue based
on a configurable maximum retry count.
"""

from __future__ import annotations


class RetryHandler:
    """Track per-message retry counts and manage dead-lettering.

    Args:
        max_retries: Maximum number of processing attempts before a
            message is considered dead-lettered.  Defaults to ``3``.
    """

    def __init__(self, max_retries: int = 3) -> None:
        self._max_retries = max_retries
        self._retry_counts: dict[str, int] = {}

    @property
    def max_retries(self) -> int:
        """Return the configured maximum retry count."""
        return self._max_retries

    def should_retry(self, message_id: str) -> bool:
        """Return ``True`` if *message_id* has retries remaining."""
        return self._retry_counts.get(message_id, 0) < self._max_retries

    def record_failure(self, message_id: str) -> None:
        """Increment the failure count for *message_id*."""
        self._retry_counts[message_id] = self._retry_counts.get(message_id, 0) + 1

    def is_dead_letter(self, message_id: str) -> bool:
        """Return ``True`` if *message_id* has exceeded max retries."""
        return self._retry_counts.get(message_id, 0) >= self._max_retries

    def get_dead_letters(self) -> list[str]:
        """Return all message IDs that have been dead-lettered."""
        return [
            mid
            for mid, count in self._retry_counts.items()
            if count >= self._max_retries
        ]
