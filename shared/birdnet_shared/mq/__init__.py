"""Message queue abstraction layer for the Modular BirdNET System.

Provides abstract interfaces and concrete implementations for:
- Redis Streams (built-in persistence, consumer groups)
- Mosquitto MQTT (lightweight, QoS levels, IoT/edge friendly)
"""

from birdnet_shared.mq.base import MessageConsumer, MessagePublisher
from birdnet_shared.mq.factory import create_consumer, create_publisher
from birdnet_shared.mq.mqtt_adapter import MQTTConsumer, MQTTPublisher
from birdnet_shared.mq.redis_adapter import RedisConsumer, RedisPublisher
from birdnet_shared.mq.retry import RetryHandler

__all__ = [
    "MessageConsumer",
    "MessagePublisher",
    "MQTTConsumer",
    "MQTTPublisher",
    "RedisConsumer",
    "RedisPublisher",
    "RetryHandler",
    "create_consumer",
    "create_publisher",
]
