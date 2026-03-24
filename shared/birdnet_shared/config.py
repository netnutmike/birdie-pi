"""Configuration management for the BirdNET system.

YAML configuration parser with Pydantic validation and environment variable substitution.
"""

import os
import re
from pathlib import Path
from typing import Optional, TypeVar

import yaml
from pydantic import BaseModel, Field, field_validator


class ConfigError(Exception):
    """Raised when configuration loading or validation fails.

    Provides clear error messages indicating the specific problem:
    malformed YAML, missing required fields, or invalid values.
    """


T = TypeVar("T", bound=BaseModel)

# Pattern to match ${VAR_NAME} or ${VAR_NAME:-default}
_ENV_VAR_PATTERN = re.compile(r"\$\{([^}:]+)(?::-(.*?))?\}")


def substitute_env_vars(value: str) -> str:
    """Replace ${VAR_NAME} placeholders with environment variable values.

    Supports default values with ${VAR_NAME:-default} syntax.
    Unresolved variables without defaults are left as-is.

    Args:
        value: String potentially containing ${VAR_NAME} placeholders.

    Returns:
        String with environment variables substituted.
    """

    def _replace(match: re.Match) -> str:
        var_name = match.group(1)
        default = match.group(2)
        env_value = os.environ.get(var_name)
        if env_value is not None:
            return env_value
        if default is not None:
            return default
        return match.group(0)

    return _ENV_VAR_PATTERN.sub(_replace, value)


def _substitute_recursive(data: object) -> object:
    """Recursively substitute environment variables in a parsed YAML structure."""
    if isinstance(data, str):
        return substitute_env_vars(data)
    if isinstance(data, dict):
        return {k: _substitute_recursive(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_substitute_recursive(item) for item in data]
    return data


def load_config(path: str, config_class: type[T]) -> T:
    """Load and validate a YAML configuration file.

    Reads the YAML file, substitutes environment variables, and validates
    the result against the given Pydantic model class.

    Args:
        path: Path to the YAML configuration file.
        config_class: Pydantic model class to validate against.

    Returns:
        Validated configuration instance.

    Raises:
        ConfigError: If the file cannot be read, YAML is malformed,
            or validation fails.
    """
    file_path = Path(path)

    # Read file
    try:
        raw = file_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"Configuration file not found: {path}")
    except OSError as exc:
        raise ConfigError(f"Cannot read configuration file '{path}': {exc}")

    # Parse YAML
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Malformed YAML in '{path}': {exc}")

    if data is None:
        raise ConfigError(f"Configuration file is empty: {path}")
    if not isinstance(data, dict):
        raise ConfigError(f"Configuration file must contain a YAML mapping, got {type(data).__name__}: {path}")

    # Substitute environment variables
    data = _substitute_recursive(data)

    # Validate with Pydantic
    try:
        return config_class.model_validate(data)
    except Exception as exc:
        raise ConfigError(f"Invalid configuration in '{path}': {exc}")


# ---------------------------------------------------------------------------
# Pydantic configuration models
# ---------------------------------------------------------------------------


# -- Listener Config --


class AudioSettings(BaseModel):
    """Audio capture settings for the listener."""

    device_index: int = Field(0, ge=0, description="Audio device index")
    sample_rate: int = Field(48000, gt=0, description="Sample rate in Hz")
    channels: int = Field(1, description="Number of audio channels")
    chunk_duration_seconds: float = Field(3.0, gt=0, description="Duration of each audio chunk")
    format: str = Field("int16", min_length=1, description="Audio sample format")

    @field_validator("channels")
    @classmethod
    def channels_must_be_valid(cls, v: int) -> int:
        if v not in (1, 2):
            raise ValueError("channels must be 1 (mono) or 2 (stereo)")
        return v


class ListenerMessageQueueSettings(BaseModel):
    """Message queue settings for the listener."""

    type: str = Field("redis", description="Queue type: redis or mqtt")
    host: str = Field("localhost", min_length=1, description="Queue host")
    port: int = Field(6379, gt=0, le=65535, description="Queue port")
    queue_name: str = Field("audio_segments", min_length=1, description="Queue/topic name")
    username: Optional[str] = Field(None, description="Queue username (MQTT)")
    password: Optional[str] = Field(None, description="Queue password (MQTT)")


class ListenerStorageSettings(BaseModel):
    """Local storage settings for the listener."""

    buffer_path: str = Field("/data/buffer", min_length=1, description="Local buffer path")
    max_buffer_size_mb: int = Field(1000, gt=0, description="Max buffer size in MB")


class ListenerApiSettings(BaseModel):
    """API connection settings for the listener."""

    backend_url: str = Field("http://localhost:8000", min_length=1, description="API backend URL")
    registration_interval_seconds: int = Field(60, gt=0, description="Registration heartbeat interval")


class StreamingSettings(BaseModel):
    """Live audio streaming settings."""

    enabled: bool = Field(True, description="Enable live streaming")
    port: int = Field(8001, gt=0, le=65535, description="Streaming port")
    format: str = Field("opus", min_length=1, description="Streaming audio format")


class ListenerSettings(BaseModel):
    """Top-level listener identification settings."""

    id: str = Field(..., min_length=1, description="Unique listener identifier")
    location: str = Field(..., min_length=1, description="Human-readable location name")
    audio: AudioSettings = Field(default_factory=AudioSettings)


class ListenerConfig(BaseModel):
    """Complete listener service configuration."""

    listener: ListenerSettings
    message_queue: ListenerMessageQueueSettings = Field(default_factory=ListenerMessageQueueSettings)
    storage: ListenerStorageSettings = Field(default_factory=ListenerStorageSettings)
    api: ListenerApiSettings = Field(default_factory=ListenerApiSettings)
    streaming: StreamingSettings = Field(default_factory=StreamingSettings)


# -- Decoder Config --


class ModelSettings(BaseModel):
    """BirdNET model settings."""

    path: str = Field(..., min_length=1, description="Path to TFLite model file")
    labels_path: str = Field(..., min_length=1, description="Path to labels file")


class DetectionSettings(BaseModel):
    """Detection filtering settings."""

    confidence_threshold: float = Field(0.7, ge=0.0, le=1.0, description="Minimum confidence")
    overlap_seconds: float = Field(0.0, ge=0.0, description="Overlap between analysis windows")
    sensitivity: float = Field(1.0, gt=0.0, description="Model sensitivity")
    species_list_path: Optional[str] = Field(None, description="Path to species list file")

    @field_validator("species_list_path", mode="before")
    @classmethod
    def empty_string_to_none(cls, v: object) -> object:
        if isinstance(v, str) and v.strip() == "":
            return None
        return v


class DecoderSettings(BaseModel):
    """Top-level decoder identification and model settings."""

    id: str = Field(..., min_length=1, description="Unique decoder identifier")
    model: ModelSettings
    detection: DetectionSettings = Field(default_factory=DetectionSettings)


class DecoderMessageQueueSettings(BaseModel):
    """Message queue settings for the decoder."""

    type: str = Field("redis", description="Queue type: redis or mqtt")
    host: str = Field("localhost", min_length=1, description="Queue host")
    port: int = Field(6379, gt=0, le=65535, description="Queue port")
    queue_name: str = Field("audio_segments", min_length=1, description="Queue/topic name")
    consumer_group: str = Field("decoders", min_length=1, description="Consumer group name")
    prefetch_count: int = Field(1, gt=0, description="Prefetch count")


class DecoderApiSettings(BaseModel):
    """API connection settings for the decoder."""

    backend_url: str = Field("http://localhost:8000", min_length=1, description="API backend URL")


class DecoderStorageSettings(BaseModel):
    """Storage settings for extracted audio clips."""

    clips_path: str = Field("/data/clips", min_length=1, description="Path to store clips")
    clip_padding_seconds: float = Field(2.0, ge=0.0, description="Padding around detections")
    clip_format: str = Field("wav", min_length=1, description="Audio clip format")


class ProcessingSettings(BaseModel):
    """Decoder processing settings."""

    max_workers: int = Field(2, gt=0, description="Max worker threads")
    batch_size: int = Field(1, gt=0, description="Processing batch size")


class DecoderConfig(BaseModel):
    """Complete decoder service configuration."""

    decoder: DecoderSettings
    message_queue: DecoderMessageQueueSettings = Field(default_factory=DecoderMessageQueueSettings)
    api: DecoderApiSettings = Field(default_factory=DecoderApiSettings)
    storage: DecoderStorageSettings = Field(default_factory=DecoderStorageSettings)
    processing: ProcessingSettings = Field(default_factory=ProcessingSettings)


# -- API Config --


class ApiServerSettings(BaseModel):
    """API server settings."""

    host: str = Field("0.0.0.0", min_length=1, description="Bind host")
    port: int = Field(8000, gt=0, le=65535, description="Bind port")
    cors_origins: list[str] = Field(default_factory=list, description="Allowed CORS origins")


class DatabaseSettings(BaseModel):
    """Database connection settings."""

    type: str = Field("postgresql", description="Database type: postgresql or sqlite")
    host: Optional[str] = Field(None, description="Database host")
    port: Optional[int] = Field(None, gt=0, le=65535, description="Database port")
    database: Optional[str] = Field(None, description="Database name")
    username: Optional[str] = Field(None, description="Database username")
    password: Optional[str] = Field(None, description="Database password")
    path: Optional[str] = Field(None, description="SQLite database path")


class ApiStorageSettings(BaseModel):
    """File storage settings for the API."""

    clips_path: str = Field("/data/clips", min_length=1, description="Audio clips path")
    spectrograms_path: str = Field("/data/spectrograms", min_length=1, description="Spectrograms path")
    max_clip_age_days: int = Field(30, gt=0, description="Max clip age in days")


class AuthenticationSettings(BaseModel):
    """Authentication settings."""

    jwt_secret: str = Field(..., min_length=1, description="JWT signing secret")
    jwt_expiry_hours: int = Field(24, gt=0, description="JWT token expiry in hours")
    enable_api_keys: bool = Field(True, description="Enable API key authentication")


class BirdweatherSettings(BaseModel):
    """BirdWeather integration settings."""

    enabled: bool = Field(False, description="Enable BirdWeather integration")
    api_key: Optional[str] = Field(None, description="BirdWeather API key")
    station_id: Optional[str] = Field(None, description="BirdWeather station ID")


class BirdImageSettings(BaseModel):
    """Bird image provider settings."""

    provider: str = Field("ebird", description="Image provider: ebird or macaulay")
    api_key: Optional[str] = Field(None, description="Provider API key")
    cache_ttl_hours: int = Field(168, gt=0, description="Image cache TTL in hours")


class NotificationIntegrationSettings(BaseModel):
    """Notification integration settings."""

    apprise_urls: list[str] = Field(default_factory=list, description="Apprise notification URLs")


class IntegrationSettings(BaseModel):
    """External integration settings."""

    birdweather: BirdweatherSettings = Field(default_factory=BirdweatherSettings)
    bird_images: BirdImageSettings = Field(default_factory=BirdImageSettings)
    notifications: NotificationIntegrationSettings = Field(
        default_factory=NotificationIntegrationSettings
    )


class NotificationRule(BaseModel):
    """A single notification rule."""

    species: list[str] = Field(default_factory=list, description="Species codes to match")
    min_confidence: float = Field(0.8, ge=0.0, le=1.0, description="Minimum confidence")
    cooldown_minutes: int = Field(30, gt=0, description="Cooldown between notifications")


class NotificationsConfig(BaseModel):
    """Notification rules configuration."""

    rules: list[NotificationRule] = Field(default_factory=list, description="Notification rules")


class ApiConfig(BaseModel):
    """Complete API backend configuration."""

    api: ApiServerSettings = Field(default_factory=ApiServerSettings)
    database: DatabaseSettings = Field(default_factory=lambda: DatabaseSettings(type="postgresql"))
    storage: ApiStorageSettings = Field(default_factory=ApiStorageSettings)
    authentication: AuthenticationSettings
    integrations: IntegrationSettings = Field(default_factory=IntegrationSettings)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)
