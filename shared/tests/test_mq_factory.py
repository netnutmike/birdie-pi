"""Unit tests for the message queue factory module.

Tests cover:
- create_publisher / create_consumer with Redis and MQTT configs
- Pydantic model configs (ListenerMessageQueueSettings, DecoderMessageQueueSettings)
- Plain dict configs
- Validation: missing type, unknown type, missing required fields per adapter
"""

from __future__ import annotations

import pytest

from birdnet_shared.config import (
    ConfigError,
    DecoderMessageQueueSettings,
    ListenerMessageQueueSettings,
)
from birdnet_shared.mq.factory import create_consumer, create_publisher
from birdnet_shared.mq.mqtt_adapter import MQTTConsumer, MQTTPublisher
from birdnet_shared.mq.redis_adapter import RedisConsumer, RedisPublisher


# ---------------------------------------------------------------------------
# create_publisher
# ---------------------------------------------------------------------------


class TestCreatePublisher:
    """Tests for create_publisher factory function."""

    def test_redis_from_dict(self):
        pub = create_publisher({"type": "redis", "host": "myhost", "port": 6379})
        assert isinstance(pub, RedisPublisher)

    def test_mqtt_from_dict(self):
        pub = create_publisher({"type": "mqtt", "host": "broker", "port": 1883})
        assert isinstance(pub, MQTTPublisher)

    def test_redis_from_listener_settings(self):
        settings = ListenerMessageQueueSettings(type="redis", host="rh", port=6379)
        pub = create_publisher(settings)
        assert isinstance(pub, RedisPublisher)

    def test_mqtt_from_listener_settings(self):
        settings = ListenerMessageQueueSettings(
            type="mqtt", host="mh", port=1883, username="u", password="p"
        )
        pub = create_publisher(settings)
        assert isinstance(pub, MQTTPublisher)

    def test_unknown_type_raises(self):
        with pytest.raises(ConfigError, match="Unknown message queue type 'kafka'"):
            create_publisher({"type": "kafka", "host": "h", "port": 9092})

    def test_missing_type_raises(self):
        with pytest.raises(ConfigError, match="must include a 'type' field"):
            create_publisher({"host": "h", "port": 6379})

    def test_redis_missing_host_raises(self):
        with pytest.raises(ConfigError, match="missing required fields.*host"):
            create_publisher({"type": "redis", "port": 6379})

    def test_redis_missing_port_raises(self):
        with pytest.raises(ConfigError, match="missing required fields.*port"):
            create_publisher({"type": "redis", "host": "h"})

    def test_mqtt_missing_host_raises(self):
        with pytest.raises(ConfigError, match="missing required fields.*host"):
            create_publisher({"type": "mqtt", "port": 1883})

    def test_mqtt_missing_port_raises(self):
        with pytest.raises(ConfigError, match="missing required fields.*port"):
            create_publisher({"type": "mqtt", "host": "h"})

    def test_type_is_case_insensitive(self):
        pub = create_publisher({"type": "REDIS", "host": "h", "port": 6379})
        assert isinstance(pub, RedisPublisher)

    def test_unsupported_config_type_raises(self):
        with pytest.raises(ConfigError, match="Unsupported config type"):
            create_publisher("not-a-config")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# create_consumer
# ---------------------------------------------------------------------------


class TestCreateConsumer:
    """Tests for create_consumer factory function."""

    def test_redis_from_dict(self):
        consumer = create_consumer({"type": "redis", "host": "rh", "port": 6379})
        assert isinstance(consumer, RedisConsumer)

    def test_mqtt_from_dict(self):
        consumer = create_consumer({"type": "mqtt", "host": "mh", "port": 1883})
        assert isinstance(consumer, MQTTConsumer)

    def test_redis_from_decoder_settings(self):
        settings = DecoderMessageQueueSettings(
            type="redis", host="rh", port=6379, consumer_group="my-group"
        )
        consumer = create_consumer(settings)
        assert isinstance(consumer, RedisConsumer)

    def test_mqtt_from_decoder_settings(self):
        settings = DecoderMessageQueueSettings(type="mqtt", host="mh", port=1883)
        consumer = create_consumer(settings)
        assert isinstance(consumer, MQTTConsumer)

    def test_unknown_type_raises(self):
        with pytest.raises(ConfigError, match="Unknown message queue type"):
            create_consumer({"type": "rabbitmq", "host": "h", "port": 5672})

    def test_missing_type_raises(self):
        with pytest.raises(ConfigError, match="must include a 'type' field"):
            create_consumer({"host": "h", "port": 6379})

    def test_redis_missing_host_raises(self):
        with pytest.raises(ConfigError, match="missing required fields.*host"):
            create_consumer({"type": "redis", "port": 6379})

    def test_mqtt_missing_port_raises(self):
        with pytest.raises(ConfigError, match="missing required fields.*port"):
            create_consumer({"type": "mqtt", "host": "h"})

    def test_mqtt_consumer_gets_topic_from_queue_name(self):
        consumer = create_consumer(
            {"type": "mqtt", "host": "h", "port": 1883, "queue_name": "my/topic"}
        )
        assert isinstance(consumer, MQTTConsumer)
        assert "my/topic" in consumer._topics

    def test_redis_consumer_uses_consumer_group(self):
        consumer = create_consumer(
            {"type": "redis", "host": "h", "port": 6379, "consumer_group": "decoders-v2"}
        )
        assert isinstance(consumer, RedisConsumer)
        assert consumer._group == "decoders-v2"

    def test_unsupported_config_type_raises(self):
        with pytest.raises(ConfigError, match="Unsupported config type"):
            create_consumer(42)  # type: ignore[arg-type]
