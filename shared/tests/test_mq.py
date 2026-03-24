"""Unit tests for the message queue abstraction layer.

Tests cover:
- Abstract interface contracts (MessagePublisher, MessageConsumer)
- RedisPublisher / RedisConsumer with mocked redis-py
- MQTTPublisher / MQTTConsumer with mocked paho-mqtt
- Connection management and retry logic
- Publish / consume / acknowledge flows
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from birdnet_shared.mq.base import MessageConsumer, MessagePublisher
from birdnet_shared.mq.redis_adapter import RedisConsumer, RedisPublisher, _retry_connect
from birdnet_shared.mq.mqtt_adapter import MQTTConsumer, MQTTPublisher


# ---------------------------------------------------------------------------
# Abstract interface tests
# ---------------------------------------------------------------------------


class TestAbstractInterfaces:
    """Verify that the ABCs cannot be instantiated directly."""

    def test_cannot_instantiate_publisher(self):
        with pytest.raises(TypeError):
            MessagePublisher()  # type: ignore[abstract]

    def test_cannot_instantiate_consumer(self):
        with pytest.raises(TypeError):
            MessageConsumer()  # type: ignore[abstract]

    def test_publisher_is_subclass(self):
        assert issubclass(RedisPublisher, MessagePublisher)
        assert issubclass(MQTTPublisher, MessagePublisher)

    def test_consumer_is_subclass(self):
        assert issubclass(RedisConsumer, MessageConsumer)
        assert issubclass(MQTTConsumer, MessageConsumer)


# ---------------------------------------------------------------------------
# _retry_connect helper
# ---------------------------------------------------------------------------


class TestRetryConnect:
    def test_succeeds_on_first_attempt(self):
        fn = MagicMock()
        _retry_connect(fn, max_retries=3, base_delay=0.0)
        fn.assert_called_once()

    def test_retries_on_failure_then_succeeds(self):
        import redis as _redis

        fn = MagicMock(side_effect=[_redis.ConnectionError("fail"), None])
        _retry_connect(fn, max_retries=3, base_delay=0.0)
        assert fn.call_count == 2

    def test_raises_after_max_retries(self):
        import redis as _redis

        fn = MagicMock(side_effect=_redis.ConnectionError("fail"))
        with pytest.raises(ConnectionError, match="Failed to connect to Redis after 2 attempts"):
            _retry_connect(fn, max_retries=2, base_delay=0.0)
        assert fn.call_count == 2


# ---------------------------------------------------------------------------
# RedisPublisher
# ---------------------------------------------------------------------------


class TestRedisPublisher:
    def _make_publisher(self, **kwargs) -> RedisPublisher:
        return RedisPublisher(
            host="localhost", port=6379, db=0, max_retries=1, base_delay=0.0, **kwargs
        )

    @patch("birdnet_shared.mq.redis_adapter.redis.Redis")
    def test_connect_success(self, mock_redis_cls):
        mock_client = MagicMock()
        mock_redis_cls.return_value = mock_client
        pub = self._make_publisher()
        pub.connect()
        mock_client.ping.assert_called_once()
        assert pub.is_connected

    @patch("birdnet_shared.mq.redis_adapter.redis.Redis")
    def test_connect_failure_raises(self, mock_redis_cls):
        import redis as _redis

        mock_client = MagicMock()
        mock_client.ping.side_effect = _redis.ConnectionError("down")
        mock_redis_cls.return_value = mock_client
        pub = self._make_publisher()
        with pytest.raises(ConnectionError):
            pub.connect()

    @patch("birdnet_shared.mq.redis_adapter.redis.Redis")
    def test_publish_returns_message_id(self, mock_redis_cls):
        mock_client = MagicMock()
        mock_client.xadd.return_value = b"1234567890-0"
        mock_redis_cls.return_value = mock_client
        pub = self._make_publisher()
        pub.connect()
        msg_id = pub.publish("test-stream", {"key": "value"})
        assert msg_id == "1234567890-0"
        mock_client.xadd.assert_called_once()

    def test_publish_without_connect_raises(self):
        pub = self._make_publisher()
        with pytest.raises(ConnectionError, match="not connected"):
            pub.publish("stream", {"a": 1})

    @patch("birdnet_shared.mq.redis_adapter.redis.Redis")
    def test_disconnect(self, mock_redis_cls):
        mock_client = MagicMock()
        mock_redis_cls.return_value = mock_client
        pub = self._make_publisher()
        pub.connect()
        pub.disconnect()
        mock_client.close.assert_called_once()
        assert not pub.is_connected

    @patch("birdnet_shared.mq.redis_adapter.redis.Redis")
    def test_is_connected_false_after_ping_fails(self, mock_redis_cls):
        import redis as _redis

        mock_client = MagicMock()
        mock_client.ping.side_effect = [True, _redis.ConnectionError("gone")]
        mock_redis_cls.return_value = mock_client
        pub = self._make_publisher()
        pub.connect()
        assert not pub.is_connected

    @patch("birdnet_shared.mq.redis_adapter.redis.Redis")
    def test_publish_serialises_data_as_json(self, mock_redis_cls):
        mock_client = MagicMock()
        mock_client.xadd.return_value = b"1-0"
        mock_redis_cls.return_value = mock_client
        pub = self._make_publisher()
        pub.connect()
        data = {"listener_id": "l1", "sample_rate": 48000}
        pub.publish("stream", data)
        call_args = mock_client.xadd.call_args
        payload = call_args[0][1]["payload"]
        assert json.loads(payload) == data


# ---------------------------------------------------------------------------
# RedisConsumer
# ---------------------------------------------------------------------------


class TestRedisConsumer:
    def _make_consumer(self, **kwargs) -> RedisConsumer:
        return RedisConsumer(
            host="localhost",
            port=6379,
            db=0,
            group="test-group",
            consumer_name="test-consumer",
            max_retries=1,
            base_delay=0.0,
            **kwargs,
        )

    @patch("birdnet_shared.mq.redis_adapter.redis.Redis")
    def test_connect_success(self, mock_redis_cls):
        mock_client = MagicMock()
        mock_redis_cls.return_value = mock_client
        consumer = self._make_consumer()
        consumer.connect()
        assert consumer.is_connected

    @patch("birdnet_shared.mq.redis_adapter.redis.Redis")
    def test_ensure_group_creates_group(self, mock_redis_cls):
        mock_client = MagicMock()
        mock_redis_cls.return_value = mock_client
        consumer = self._make_consumer()
        consumer.connect()
        consumer.ensure_group("my-stream")
        mock_client.xgroup_create.assert_called_once_with(
            "my-stream", "test-group", id="0", mkstream=True
        )

    @patch("birdnet_shared.mq.redis_adapter.redis.Redis")
    def test_ensure_group_ignores_busygroup(self, mock_redis_cls):
        import redis as _redis

        mock_client = MagicMock()
        mock_client.xgroup_create.side_effect = _redis.ResponseError("BUSYGROUP already exists")
        mock_redis_cls.return_value = mock_client
        consumer = self._make_consumer()
        consumer.connect()
        # Should not raise
        consumer.ensure_group("my-stream")

    @patch("birdnet_shared.mq.redis_adapter.redis.Redis")
    def test_acknowledge_stream(self, mock_redis_cls):
        mock_client = MagicMock()
        mock_redis_cls.return_value = mock_client
        consumer = self._make_consumer()
        consumer.connect()
        consumer.acknowledge_stream("my-stream", "1234-0")
        mock_client.xack.assert_called_once_with("my-stream", "test-group", "1234-0")

    def test_acknowledge_without_connect_raises(self):
        consumer = self._make_consumer()
        with pytest.raises(ConnectionError):
            consumer.acknowledge_stream("s", "1")

    @patch("birdnet_shared.mq.redis_adapter.redis.Redis")
    def test_disconnect(self, mock_redis_cls):
        mock_client = MagicMock()
        mock_redis_cls.return_value = mock_client
        consumer = self._make_consumer()
        consumer.connect()
        consumer.disconnect()
        mock_client.close.assert_called_once()
        assert not consumer.is_connected

    def test_consume_without_connect_raises(self):
        consumer = self._make_consumer()
        with pytest.raises(ConnectionError):
            consumer.consume(lambda mid, data: None)


# ---------------------------------------------------------------------------
# MQTTPublisher
# ---------------------------------------------------------------------------


class TestMQTTPublisher:
    def _make_publisher(self, **kwargs) -> MQTTPublisher:
        return MQTTPublisher(
            host="localhost",
            port=1883,
            max_retries=1,
            base_delay=0.0,
            **kwargs,
        )

    def test_publish_without_connect_raises(self):
        pub = self._make_publisher()
        with pytest.raises(ConnectionError, match="not connected"):
            pub.publish("topic", {"a": 1})

    def test_is_connected_initially_false(self):
        pub = self._make_publisher()
        assert not pub.is_connected

    def test_disconnect_sets_connected_false(self):
        pub = self._make_publisher()
        # Simulate connected state
        pub._connected = True
        pub.disconnect()
        assert not pub.is_connected

    def test_publish_when_connected(self):
        pub = self._make_publisher()
        pub._connected = True
        mock_info = MagicMock()
        mock_info.rc = 0  # MQTT_ERR_SUCCESS
        pub._client.publish = MagicMock(return_value=mock_info)
        msg_id = pub.publish("test/topic", {"key": "val"})
        assert isinstance(msg_id, str)
        assert len(msg_id) > 0
        pub._client.publish.assert_called_once()

    def test_publish_failure_raises(self):
        pub = self._make_publisher()
        pub._connected = True
        mock_info = MagicMock()
        mock_info.rc = 1  # failure
        pub._client.publish = MagicMock(return_value=mock_info)
        with pytest.raises(ConnectionError, match="MQTT publish failed"):
            pub.publish("test/topic", {"key": "val"})

    def test_on_connect_success(self):
        pub = self._make_publisher()
        pub._on_connect(pub._client, None, None, 0)
        assert pub.is_connected

    def test_on_connect_failure(self):
        pub = self._make_publisher()
        pub._on_connect(pub._client, None, None, 5)
        assert not pub.is_connected

    def test_on_disconnect(self):
        pub = self._make_publisher()
        pub._connected = True
        pub._on_disconnect(pub._client, None)
        assert not pub.is_connected

    def test_username_password_set(self):
        pub = self._make_publisher(username="user", password="pass")
        # Just verify construction doesn't raise
        assert not pub.is_connected


# ---------------------------------------------------------------------------
# MQTTConsumer
# ---------------------------------------------------------------------------


class TestMQTTConsumer:
    def _make_consumer(self, **kwargs) -> MQTTConsumer:
        return MQTTConsumer(
            host="localhost",
            port=1883,
            topics=["birdnet/audio/segments"],
            max_retries=1,
            base_delay=0.0,
            **kwargs,
        )

    def test_consume_without_connect_raises(self):
        consumer = self._make_consumer()
        with pytest.raises(ConnectionError, match="not connected"):
            consumer.consume(lambda mid, data: None)

    def test_is_connected_initially_false(self):
        consumer = self._make_consumer()
        assert not consumer.is_connected

    def test_on_connect_subscribes_to_topics(self):
        consumer = self._make_consumer()
        consumer._client.subscribe = MagicMock()
        consumer._on_connect(consumer._client, None, None, 0)
        assert consumer.is_connected
        consumer._client.subscribe.assert_called_once_with("birdnet/audio/segments", qos=1)

    def test_on_message_invokes_callback(self):
        consumer = self._make_consumer()
        consumer._connected = True
        received = []
        consumer.consume(lambda mid, data: received.append(data))

        # Simulate an incoming message
        msg = MagicMock()
        msg.topic = "birdnet/audio/segments"
        msg.payload = json.dumps({"listener_id": "l1"}).encode()
        consumer._on_message(consumer._client, None, msg)

        assert len(received) == 1
        assert received[0]["listener_id"] == "l1"

    def test_on_message_skips_invalid_json(self):
        consumer = self._make_consumer()
        consumer._connected = True
        received = []
        consumer.consume(lambda mid, data: received.append(data))

        msg = MagicMock()
        msg.topic = "birdnet/audio/segments"
        msg.payload = b"not-json"
        consumer._on_message(consumer._client, None, msg)

        assert len(received) == 0

    def test_on_message_no_callback_is_noop(self):
        consumer = self._make_consumer()
        msg = MagicMock()
        msg.topic = "t"
        msg.payload = b'{"a":1}'
        # Should not raise even without a callback
        consumer._on_message(consumer._client, None, msg)

    def test_acknowledge_is_noop(self):
        consumer = self._make_consumer()
        consumer._connected = True
        # Should not raise
        consumer.acknowledge("some-id")

    def test_disconnect(self):
        consumer = self._make_consumer()
        consumer._connected = True
        consumer.disconnect()
        assert not consumer.is_connected

    def test_on_disconnect(self):
        consumer = self._make_consumer()
        consumer._connected = True
        consumer._on_disconnect(consumer._client, None)
        assert not consumer.is_connected

    def test_username_password_set(self):
        consumer = self._make_consumer(username="user", password="pass")
        assert not consumer.is_connected
