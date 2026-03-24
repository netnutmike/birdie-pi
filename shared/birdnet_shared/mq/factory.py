"""Factory functions for creating message queue publishers and consumers.

Instantiates the correct adapter (Redis or MQTT) based on configuration,
with validation of required fields for each adapter type.
"""

from __future__ import annotations

from typing import Any, Union

from birdnet_shared.config import (
    ConfigError,
    DecoderMessageQueueSettings,
    ListenerMessageQueueSettings,
)
from birdnet_shared.mq.base import MessageConsumer, MessagePublisher
from birdnet_shared.mq.mqtt_adapter import MQTTConsumer, MQTTPublisher
from birdnet_shared.mq.redis_adapter import RedisConsumer, RedisPublisher

# Type alias for accepted config inputs
MQConfig = Union[ListenerMessageQueueSettings, DecoderMessageQueueSettings, dict[str, Any]]

_SUPPORTED_TYPES = ("redis", "mqtt")


def _extract_config(config: MQConfig) -> dict[str, Any]:
    """Normalise *config* to a plain dict."""
    if isinstance(config, (ListenerMessageQueueSettings, DecoderMessageQueueSettings)):
        return config.model_dump()
    if isinstance(config, dict):
        return dict(config)
    raise ConfigError(
        f"Unsupported config type: {type(config).__name__}. "
        "Expected ListenerMessageQueueSettings, DecoderMessageQueueSettings, or dict."
    )


def _validate_type(cfg: dict[str, Any]) -> str:
    """Return the queue type after validation."""
    queue_type = cfg.get("type")
    if queue_type is None:
        raise ConfigError(
            "Message queue configuration must include a 'type' field ('redis' or 'mqtt')."
        )
    queue_type = str(queue_type).lower()
    if queue_type not in _SUPPORTED_TYPES:
        raise ConfigError(
            f"Unknown message queue type '{queue_type}'. Supported types: {', '.join(_SUPPORTED_TYPES)}."
        )
    return queue_type


def _validate_redis(cfg: dict[str, Any]) -> None:
    """Validate required fields for a Redis adapter."""
    missing = []
    for field in ("host", "port"):
        if not cfg.get(field):
            missing.append(field)
    if missing:
        raise ConfigError(
            f"Redis message queue configuration is missing required fields: {', '.join(missing)}."
        )


def _validate_mqtt(cfg: dict[str, Any]) -> None:
    """Validate required fields for an MQTT adapter."""
    missing = []
    for field in ("host", "port"):
        if not cfg.get(field):
            missing.append(field)
    if missing:
        raise ConfigError(
            f"MQTT message queue configuration is missing required fields: {', '.join(missing)}."
        )


# ---------------------------------------------------------------------------
# Public factory functions
# ---------------------------------------------------------------------------


def create_publisher(config: MQConfig) -> MessagePublisher:
    """Create a :class:`MessagePublisher` from *config*.

    Args:
        config: A ``ListenerMessageQueueSettings``, ``DecoderMessageQueueSettings``,
            or a plain ``dict`` with at minimum a ``type`` key (``"redis"`` or ``"mqtt"``).

    Returns:
        A concrete :class:`MessagePublisher` instance (not yet connected).

    Raises:
        ConfigError: If the configuration is invalid or the queue type is unknown.
    """
    cfg = _extract_config(config)
    queue_type = _validate_type(cfg)

    if queue_type == "redis":
        _validate_redis(cfg)
        return RedisPublisher(
            host=cfg["host"],
            port=cfg["port"],
            db=cfg.get("db", 0),
        )

    # mqtt
    _validate_mqtt(cfg)
    return MQTTPublisher(
        host=cfg["host"],
        port=cfg["port"],
        username=cfg.get("username"),
        password=cfg.get("password"),
    )


def create_consumer(config: MQConfig) -> MessageConsumer:
    """Create a :class:`MessageConsumer` from *config*.

    Args:
        config: A ``ListenerMessageQueueSettings``, ``DecoderMessageQueueSettings``,
            or a plain ``dict`` with at minimum a ``type`` key (``"redis"`` or ``"mqtt"``).

    Returns:
        A concrete :class:`MessageConsumer` instance (not yet connected).

    Raises:
        ConfigError: If the configuration is invalid or the queue type is unknown.
    """
    cfg = _extract_config(config)
    queue_type = _validate_type(cfg)

    if queue_type == "redis":
        _validate_redis(cfg)
        return RedisConsumer(
            host=cfg["host"],
            port=cfg["port"],
            db=cfg.get("db", 0),
            group=cfg.get("consumer_group", "decoders"),
            consumer_name=cfg.get("consumer_name", "consumer-1"),
        )

    # mqtt
    _validate_mqtt(cfg)
    topics = []
    if cfg.get("queue_name"):
        topics.append(cfg["queue_name"])
    return MQTTConsumer(
        host=cfg["host"],
        port=cfg["port"],
        topics=topics,
        username=cfg.get("username"),
        password=cfg.get("password"),
    )
