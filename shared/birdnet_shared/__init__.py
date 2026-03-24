"""Shared utilities and data models for Modular BirdNET System."""

__version__ = "0.1.0"

from birdnet_shared.config import (
    ApiConfig,
    ConfigError,
    DecoderConfig,
    ListenerConfig,
    load_config,
    substitute_env_vars,
)
from birdnet_shared.logging import (
    JSONFormatter,
    correlation_id_var,
    get_logger,
    request_trace,
    setup_logging,
)
from birdnet_shared.models import AudioSegment, BirdImage, Detection, Listener, Species
from birdnet_shared.mq import (
    MessageConsumer,
    MessagePublisher,
    MQTTConsumer,
    MQTTPublisher,
    RedisConsumer,
    RedisPublisher,
)

__all__ = [
    "ApiConfig",
    "AudioSegment",
    "BirdImage",
    "ConfigError",
    "DecoderConfig",
    "Detection",
    "JSONFormatter",
    "Listener",
    "ListenerConfig",
    "MQTTConsumer",
    "MQTTPublisher",
    "MessageConsumer",
    "MessagePublisher",
    "RedisConsumer",
    "RedisPublisher",
    "Species",
    "correlation_id_var",
    "get_logger",
    "load_config",
    "request_trace",
    "setup_logging",
    "substitute_env_vars",
]
