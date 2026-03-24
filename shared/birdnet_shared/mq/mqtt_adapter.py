"""Mosquitto MQTT adapter for the message queue abstraction layer.

Uses ``paho-mqtt`` to publish and consume messages over MQTT topics
with QoS 1 (at-least-once delivery) for reliability.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any, Callable

import paho.mqtt.client as mqtt

from birdnet_shared.logging import get_logger
from birdnet_shared.mq.base import MessageConsumer, MessagePublisher

logger = get_logger(__name__)

# Defaults for exponential-backoff retry
_DEFAULT_MAX_RETRIES = 5
_DEFAULT_BASE_DELAY = 1.0  # seconds
_DEFAULT_MAX_DELAY = 30.0  # seconds
_DEFAULT_QOS = 1  # at-least-once
_DEFAULT_KEEPALIVE = 60  # seconds


class MQTTPublisher(MessagePublisher):
    """Publish messages to an MQTT broker.

    Args:
        host: MQTT broker hostname.
        port: MQTT broker port.
        username: Optional authentication username.
        password: Optional authentication password.
        client_id: MQTT client identifier (auto-generated if ``None``).
        qos: MQTT QoS level (0, 1, or 2).
        keepalive: Keepalive interval in seconds.
        max_retries: Maximum connection retry attempts.
        base_delay: Initial backoff delay in seconds.
        max_delay: Maximum backoff delay in seconds.
    """

    def __init__(
        self,
        host: str = "localhost",
        port: int = 1883,
        *,
        username: str | None = None,
        password: str | None = None,
        client_id: str | None = None,
        qos: int = _DEFAULT_QOS,
        keepalive: int = _DEFAULT_KEEPALIVE,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        base_delay: float = _DEFAULT_BASE_DELAY,
        max_delay: float = _DEFAULT_MAX_DELAY,
    ) -> None:
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._qos = qos
        self._keepalive = keepalive
        self._max_retries = max_retries
        self._base_delay = base_delay
        self._max_delay = max_delay

        cid = client_id or f"birdnet-pub-{uuid.uuid4().hex[:8]}"
        self._client = mqtt.Client(
            client_id=cid,
            protocol=mqtt.MQTTv311,
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        )
        if self._username is not None:
            self._client.username_pw_set(self._username, self._password)

        self._connected = False
        self._connect_event = threading.Event()

        # Wire up callbacks
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect

    # -- callbacks -----------------------------------------------------------

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        rc = int(reason_code) if reason_code is not None else 0
        if rc == 0:
            self._connected = True
            self._connect_event.set()
            logger.info("MQTT publisher connected to %s:%d", self._host, self._port)
        else:
            logger.error("MQTT publisher connection failed with code %s", reason_code)

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any = None,
        reason_code: Any = None,
        properties: Any = None,
    ) -> None:
        self._connected = False
        self._connect_event.clear()
        logger.warning("MQTT publisher disconnected from %s:%d", self._host, self._port)

    # -- MessagePublisher interface ------------------------------------------

    def connect(self) -> None:
        for attempt in range(1, self._max_retries + 1):
            try:
                self._connect_event.clear()
                self._client.connect(self._host, self._port, self._keepalive)
                self._client.loop_start()
                # Wait for the on_connect callback
                if self._connect_event.wait(timeout=10.0):
                    return
                raise ConnectionError("MQTT on_connect callback not received")
            except (OSError, ConnectionError, mqtt.WebsocketConnectionError) as exc:
                self._client.loop_stop()
                if attempt == self._max_retries:
                    raise ConnectionError(
                        f"Failed to connect to MQTT broker after {self._max_retries} attempts: {exc}"
                    ) from exc
                delay = min(self._base_delay * (2 ** (attempt - 1)), self._max_delay)
                logger.warning(
                    "MQTT connection attempt %d/%d failed, retrying in %.1fs",
                    attempt,
                    self._max_retries,
                    delay,
                    extra={"context": {"error": str(exc)}},
                )
                time.sleep(delay)

    def disconnect(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()
        self._connected = False
        logger.info("MQTT publisher disconnected")

    def publish(self, topic: str, data: dict[str, Any]) -> str:
        if not self._connected:
            raise ConnectionError("MQTTPublisher is not connected")
        payload = json.dumps(data, default=str)
        msg_id = uuid.uuid4().hex
        info = self._client.publish(topic, payload, qos=self._qos)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionError(f"MQTT publish failed with rc={info.rc}")
        logger.debug("Published message %s to topic '%s'", msg_id, topic)
        return msg_id

    @property
    def is_connected(self) -> bool:
        return self._connected


class MQTTConsumer(MessageConsumer):
    """Consume messages from MQTT topics with QoS 1.

    Args:
        host: MQTT broker hostname.
        port: MQTT broker port.
        topics: List of MQTT topics to subscribe to.
        username: Optional authentication username.
        password: Optional authentication password.
        client_id: MQTT client identifier (auto-generated if ``None``).
        qos: MQTT QoS level (0, 1, or 2).
        keepalive: Keepalive interval in seconds.
        max_retries: Maximum connection retry attempts.
        base_delay: Initial backoff delay in seconds.
        max_delay: Maximum backoff delay in seconds.
    """

    def __init__(
        self,
        host: str = "localhost",
        port: int = 1883,
        *,
        topics: list[str] | None = None,
        username: str | None = None,
        password: str | None = None,
        client_id: str | None = None,
        qos: int = _DEFAULT_QOS,
        keepalive: int = _DEFAULT_KEEPALIVE,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        base_delay: float = _DEFAULT_BASE_DELAY,
        max_delay: float = _DEFAULT_MAX_DELAY,
    ) -> None:
        self._host = host
        self._port = port
        self._topics = topics or []
        self._username = username
        self._password = password
        self._qos = qos
        self._keepalive = keepalive
        self._max_retries = max_retries
        self._base_delay = base_delay
        self._max_delay = max_delay

        cid = client_id or f"birdnet-sub-{uuid.uuid4().hex[:8]}"
        self._client = mqtt.Client(
            client_id=cid,
            protocol=mqtt.MQTTv311,
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        )
        if self._username is not None:
            self._client.username_pw_set(self._username, self._password)

        self._connected = False
        self._connect_event = threading.Event()
        self._callback: Callable[[str, dict[str, Any]], None] | None = None

        # Wire up callbacks
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    # -- callbacks -----------------------------------------------------------

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        rc = int(reason_code) if reason_code is not None else 0
        if rc == 0:
            self._connected = True
            self._connect_event.set()
            # Subscribe to configured topics on (re)connect
            for topic in self._topics:
                client.subscribe(topic, qos=self._qos)
                logger.info("Subscribed to MQTT topic '%s' (QoS %d)", topic, self._qos)
            logger.info("MQTT consumer connected to %s:%d", self._host, self._port)
        else:
            logger.error("MQTT consumer connection failed with code %s", reason_code)

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any = None,
        reason_code: Any = None,
        properties: Any = None,
    ) -> None:
        self._connected = False
        self._connect_event.clear()
        logger.warning("MQTT consumer disconnected from %s:%d", self._host, self._port)

    def _on_message(
        self,
        client: mqtt.Client,
        userdata: Any,
        message: mqtt.MQTTMessage,
    ) -> None:
        if self._callback is None:
            return
        msg_id = uuid.uuid4().hex
        try:
            payload = json.loads(message.payload.decode())
        except (json.JSONDecodeError, UnicodeDecodeError):
            logger.error(
                "Invalid message payload on topic '%s', skipping", message.topic
            )
            return
        self._callback(msg_id, payload)

    # -- MessageConsumer interface -------------------------------------------

    def connect(self) -> None:
        for attempt in range(1, self._max_retries + 1):
            try:
                self._connect_event.clear()
                self._client.connect(self._host, self._port, self._keepalive)
                self._client.loop_start()
                if self._connect_event.wait(timeout=10.0):
                    return
                raise ConnectionError("MQTT on_connect callback not received")
            except (OSError, ConnectionError, mqtt.WebsocketConnectionError) as exc:
                self._client.loop_stop()
                if attempt == self._max_retries:
                    raise ConnectionError(
                        f"Failed to connect to MQTT broker after {self._max_retries} attempts: {exc}"
                    ) from exc
                delay = min(self._base_delay * (2 ** (attempt - 1)), self._max_delay)
                logger.warning(
                    "MQTT connection attempt %d/%d failed, retrying in %.1fs",
                    attempt,
                    self._max_retries,
                    delay,
                    extra={"context": {"error": str(exc)}},
                )
                time.sleep(delay)

    def disconnect(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()
        self._connected = False
        self._callback = None
        logger.info("MQTT consumer disconnected")

    def consume(self, callback: Callable[[str, dict[str, Any]], None]) -> None:
        if not self._connected:
            raise ConnectionError("MQTTConsumer is not connected")
        self._callback = callback
        logger.info("MQTT consumer started consuming messages")

    def acknowledge(self, message_id: str) -> None:
        # MQTT QoS 1 handles acknowledgment at the protocol level.
        # This is a no-op but satisfies the interface contract.
        logger.debug("Acknowledged MQTT message %s (no-op for QoS 1)", message_id)

    @property
    def is_connected(self) -> bool:
        return self._connected
