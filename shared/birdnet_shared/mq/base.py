"""Abstract base classes for message queue publishers and consumers.

Defines the contract that all message queue adapters must implement,
enabling the system to swap between Redis Streams, MQTT, or other
backends without changing application code.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable


class MessagePublisher(ABC):
    """Abstract interface for publishing messages to a queue or topic."""

    @abstractmethod
    def connect(self) -> None:
        """Establish a connection to the message broker.

        Raises:
            ConnectionError: If the broker is unreachable after retries.
        """

    @abstractmethod
    def disconnect(self) -> None:
        """Gracefully close the connection to the message broker."""

    @abstractmethod
    def publish(self, topic: str, data: dict[str, Any]) -> str:
        """Publish a JSON-serialisable message to *topic*.

        Args:
            topic: Stream name (Redis) or MQTT topic.
            data: Message payload – must be JSON-serialisable.

        Returns:
            A broker-assigned message identifier.

        Raises:
            ConnectionError: If not connected to the broker.
        """

    @property
    @abstractmethod
    def is_connected(self) -> bool:
        """Return ``True`` when the publisher has an active broker connection."""


class MessageConsumer(ABC):
    """Abstract interface for consuming messages from a queue or topic."""

    @abstractmethod
    def connect(self) -> None:
        """Establish a connection to the message broker.

        Raises:
            ConnectionError: If the broker is unreachable after retries.
        """

    @abstractmethod
    def disconnect(self) -> None:
        """Gracefully close the connection to the message broker."""

    @abstractmethod
    def consume(self, callback: Callable[[str, dict[str, Any]], None]) -> None:
        """Start consuming messages, invoking *callback* for each one.

        The callback receives ``(message_id, payload)`` where *payload*
        is the deserialised JSON dict.

        Args:
            callback: Function called for every incoming message.
        """

    @abstractmethod
    def acknowledge(self, message_id: str) -> None:
        """Acknowledge successful processing of a message.

        Args:
            message_id: Identifier returned by the broker for the message.
        """

    @property
    @abstractmethod
    def is_connected(self) -> bool:
        """Return ``True`` when the consumer has an active broker connection."""
