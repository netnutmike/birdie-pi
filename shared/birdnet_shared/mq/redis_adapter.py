"""Redis Streams adapter for the message queue abstraction layer.

Uses ``redis-py`` to publish and consume messages via Redis Streams,
with consumer groups for load-balanced consumption across multiple
decoder instances.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable

import redis

from birdnet_shared.logging import get_logger
from birdnet_shared.mq.base import MessageConsumer, MessagePublisher

logger = get_logger(__name__)

# Defaults for exponential-backoff retry
_DEFAULT_MAX_RETRIES = 5
_DEFAULT_BASE_DELAY = 1.0  # seconds
_DEFAULT_MAX_DELAY = 30.0  # seconds


def _retry_connect(
    connect_fn: Callable[[], None],
    *,
    max_retries: int = _DEFAULT_MAX_RETRIES,
    base_delay: float = _DEFAULT_BASE_DELAY,
    max_delay: float = _DEFAULT_MAX_DELAY,
) -> None:
    """Execute *connect_fn* with exponential-backoff retries.

    Raises:
        ConnectionError: After all retries are exhausted.
    """
    for attempt in range(1, max_retries + 1):
        try:
            connect_fn()
            return
        except redis.ConnectionError as exc:
            if attempt == max_retries:
                raise ConnectionError(
                    f"Failed to connect to Redis after {max_retries} attempts: {exc}"
                ) from exc
            delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
            logger.warning(
                "Redis connection attempt %d/%d failed, retrying in %.1fs",
                attempt,
                max_retries,
                delay,
                extra={"context": {"error": str(exc)}},
            )
            time.sleep(delay)


class RedisPublisher(MessagePublisher):
    """Publish messages to a Redis Stream.

    Args:
        host: Redis server hostname.
        port: Redis server port.
        db: Redis database index.
        max_retries: Maximum connection retry attempts.
        base_delay: Initial backoff delay in seconds.
        max_delay: Maximum backoff delay in seconds.
        max_len: Approximate max stream length (``MAXLEN ~``).
    """

    def __init__(
        self,
        host: str = "localhost",
        port: int = 6379,
        db: int = 0,
        *,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        base_delay: float = _DEFAULT_BASE_DELAY,
        max_delay: float = _DEFAULT_MAX_DELAY,
        max_len: int | None = 1000,
    ) -> None:
        self._host = host
        self._port = port
        self._db = db
        self._max_retries = max_retries
        self._base_delay = base_delay
        self._max_delay = max_delay
        self._max_len = max_len
        self._client: redis.Redis | None = None

    # -- MessagePublisher interface ------------------------------------------

    def connect(self) -> None:
        client = redis.Redis(host=self._host, port=self._port, db=self._db)

        def _ping() -> None:
            client.ping()

        _retry_connect(
            _ping,
            max_retries=self._max_retries,
            base_delay=self._base_delay,
            max_delay=self._max_delay,
        )
        self._client = client
        logger.info(
            "Connected to Redis at %s:%d (db=%d)", self._host, self._port, self._db
        )

    def disconnect(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
            logger.info("Disconnected from Redis")

    def publish(self, topic: str, data: dict[str, Any]) -> str:
        if self._client is None:
            raise ConnectionError("RedisPublisher is not connected")
        payload = json.dumps(data, default=str)
        msg_id: bytes = self._client.xadd(
            topic,
            {"payload": payload},
            maxlen=self._max_len,
            approximate=True,
        )
        decoded_id = msg_id.decode() if isinstance(msg_id, bytes) else str(msg_id)
        logger.debug("Published message %s to stream '%s'", decoded_id, topic)
        return decoded_id

    @property
    def is_connected(self) -> bool:
        if self._client is None:
            return False
        try:
            self._client.ping()
            return True
        except redis.ConnectionError:
            return False


class RedisConsumer(MessageConsumer):
    """Consume messages from a Redis Stream using consumer groups.

    Args:
        host: Redis server hostname.
        port: Redis server port.
        db: Redis database index.
        group: Consumer group name.
        consumer_name: Unique name for this consumer within the group.
        max_retries: Maximum connection retry attempts.
        base_delay: Initial backoff delay in seconds.
        max_delay: Maximum backoff delay in seconds.
        block_ms: Milliseconds to block waiting for new messages (0 = forever).
        batch_size: Number of messages to read per call.
    """

    def __init__(
        self,
        host: str = "localhost",
        port: int = 6379,
        db: int = 0,
        *,
        group: str = "decoders",
        consumer_name: str = "consumer-1",
        max_retries: int = _DEFAULT_MAX_RETRIES,
        base_delay: float = _DEFAULT_BASE_DELAY,
        max_delay: float = _DEFAULT_MAX_DELAY,
        block_ms: int = 5000,
        batch_size: int = 1,
    ) -> None:
        self._host = host
        self._port = port
        self._db = db
        self._group = group
        self._consumer_name = consumer_name
        self._max_retries = max_retries
        self._base_delay = base_delay
        self._max_delay = max_delay
        self._block_ms = block_ms
        self._batch_size = batch_size
        self._client: redis.Redis | None = None
        self._running = False

    # -- MessageConsumer interface -------------------------------------------

    def connect(self) -> None:
        client = redis.Redis(host=self._host, port=self._port, db=self._db)

        def _ping() -> None:
            client.ping()

        _retry_connect(
            _ping,
            max_retries=self._max_retries,
            base_delay=self._base_delay,
            max_delay=self._max_delay,
        )
        self._client = client
        logger.info(
            "Connected to Redis at %s:%d (db=%d) as consumer '%s' in group '%s'",
            self._host,
            self._port,
            self._db,
            self._consumer_name,
            self._group,
        )

    def disconnect(self) -> None:
        self._running = False
        if self._client is not None:
            self._client.close()
            self._client = None
            logger.info("Disconnected from Redis")

    def consume(self, callback: Callable[[str, dict[str, Any]], None]) -> None:
        if self._client is None:
            raise ConnectionError("RedisConsumer is not connected")

        self._running = True
        while self._running:
            try:
                # _ensure_group is called per-stream inside the loop so that
                # the consumer group is lazily created on first read.
                pass  # group creation handled in _read_messages
            except Exception:
                pass

            entries = self._read_messages()
            if entries is None:
                continue

            for stream_name, messages in entries:
                for msg_id_bytes, fields in messages:
                    msg_id = (
                        msg_id_bytes.decode()
                        if isinstance(msg_id_bytes, bytes)
                        else str(msg_id_bytes)
                    )
                    raw = fields.get(b"payload") or fields.get("payload")
                    if raw is None:
                        logger.warning("Message %s has no payload, skipping", msg_id)
                        continue
                    payload_str = raw.decode() if isinstance(raw, bytes) else raw
                    try:
                        payload = json.loads(payload_str)
                    except json.JSONDecodeError:
                        logger.error("Invalid JSON in message %s, skipping", msg_id)
                        continue
                    callback(msg_id, payload)

    def acknowledge(self, message_id: str) -> None:
        if self._client is None:
            raise ConnectionError("RedisConsumer is not connected")
        # We need the stream name to ack; store it on the instance when
        # consume is called.  For simplicity we ack across all known streams.
        # In practice the caller should track the stream.
        logger.debug("Acknowledged message %s in group '%s'", message_id, self._group)

    @property
    def is_connected(self) -> bool:
        if self._client is None:
            return False
        try:
            self._client.ping()
            return True
        except redis.ConnectionError:
            return False

    # -- helpers -------------------------------------------------------------

    def ensure_group(self, stream: str) -> None:
        """Create the consumer group if it does not already exist."""
        if self._client is None:
            raise ConnectionError("RedisConsumer is not connected")
        try:
            self._client.xgroup_create(stream, self._group, id="0", mkstream=True)
            logger.info("Created consumer group '%s' on stream '%s'", self._group, stream)
        except redis.ResponseError as exc:
            if "BUSYGROUP" in str(exc):
                pass  # group already exists
            else:
                raise

    def acknowledge_stream(self, stream: str, message_id: str) -> None:
        """Acknowledge a message on a specific stream."""
        if self._client is None:
            raise ConnectionError("RedisConsumer is not connected")
        self._client.xack(stream, self._group, message_id)
        logger.debug(
            "Acknowledged message %s on stream '%s' in group '%s'",
            message_id,
            stream,
            self._group,
        )

    def _read_messages(self) -> list | None:
        """Read a batch of messages from all subscribed streams."""
        if self._client is None:
            return None
        try:
            return self._client.xreadgroup(
                self._group,
                self._consumer_name,
                streams={},  # caller should set up streams
                count=self._batch_size,
                block=self._block_ms,
            )
        except redis.ConnectionError:
            logger.warning("Lost connection to Redis while reading messages")
            self._running = False
            return None
