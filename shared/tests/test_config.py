"""Tests for configuration management module."""

import os
import textwrap
from pathlib import Path

import pytest

from birdnet_shared.config import (
    ApiConfig,
    ConfigError,
    DecoderConfig,
    ListenerConfig,
    load_config,
    substitute_env_vars,
)


# ---------------------------------------------------------------------------
# substitute_env_vars tests
# ---------------------------------------------------------------------------


class TestSubstituteEnvVars:
    """Tests for environment variable substitution."""

    def test_simple_substitution(self, monkeypatch):
        monkeypatch.setenv("MY_HOST", "db.example.com")
        assert substitute_env_vars("${MY_HOST}") == "db.example.com"

    def test_substitution_in_context(self, monkeypatch):
        monkeypatch.setenv("DB_USER", "admin")
        result = substitute_env_vars("postgres://${DB_USER}@localhost")
        assert result == "postgres://admin@localhost"

    def test_multiple_vars(self, monkeypatch):
        monkeypatch.setenv("HOST", "localhost")
        monkeypatch.setenv("PORT", "5432")
        result = substitute_env_vars("${HOST}:${PORT}")
        assert result == "localhost:5432"

    def test_default_value_used_when_unset(self):
        # Ensure the var is not set
        os.environ.pop("UNSET_VAR_XYZ", None)
        assert substitute_env_vars("${UNSET_VAR_XYZ:-fallback}") == "fallback"

    def test_default_value_ignored_when_set(self, monkeypatch):
        monkeypatch.setenv("SET_VAR", "real")
        assert substitute_env_vars("${SET_VAR:-fallback}") == "real"

    def test_unresolved_var_left_as_is(self):
        os.environ.pop("TOTALLY_MISSING_VAR", None)
        assert substitute_env_vars("${TOTALLY_MISSING_VAR}") == "${TOTALLY_MISSING_VAR}"

    def test_no_vars_returns_unchanged(self):
        assert substitute_env_vars("plain text") == "plain text"

    def test_empty_string(self):
        assert substitute_env_vars("") == ""

    def test_empty_default(self):
        os.environ.pop("EMPTY_DEFAULT_VAR", None)
        assert substitute_env_vars("${EMPTY_DEFAULT_VAR:-}") == ""


# ---------------------------------------------------------------------------
# load_config tests
# ---------------------------------------------------------------------------


class TestLoadConfig:
    """Tests for YAML config loading and validation."""

    def test_load_listener_config(self, tmp_path):
        cfg_file = tmp_path / "listener.yaml"
        cfg_file.write_text(textwrap.dedent("""\
            listener:
              id: "listener-01"
              location: "backyard"
              audio:
                device_index: 0
                sample_rate: 48000
                channels: 1
                chunk_duration_seconds: 3.0
                format: "int16"
            message_queue:
              type: "redis"
              host: "localhost"
              port: 6379
              queue_name: "audio_segments"
            storage:
              buffer_path: "/data/buffer"
              max_buffer_size_mb: 1000
            api:
              backend_url: "http://localhost:8000"
              registration_interval_seconds: 60
            streaming:
              enabled: true
              port: 8001
              format: "opus"
        """))

        config = load_config(str(cfg_file), ListenerConfig)
        assert config.listener.id == "listener-01"
        assert config.listener.location == "backyard"
        assert config.listener.audio.sample_rate == 48000
        assert config.message_queue.type == "redis"
        assert config.streaming.enabled is True

    def test_load_decoder_config(self, tmp_path):
        cfg_file = tmp_path / "decoder.yaml"
        cfg_file.write_text(textwrap.dedent("""\
            decoder:
              id: "decoder-01"
              model:
                path: "/models/model.tflite"
                labels_path: "/models/labels.txt"
              detection:
                confidence_threshold: 0.7
                overlap_seconds: 0.0
                sensitivity: 1.0
                species_list_path: ""
            message_queue:
              type: "redis"
              host: "localhost"
              port: 6379
              queue_name: "audio_segments"
              consumer_group: "decoders"
              prefetch_count: 1
            api:
              backend_url: "http://localhost:8000"
            storage:
              clips_path: "/data/clips"
              clip_padding_seconds: 2.0
              clip_format: "wav"
            processing:
              max_workers: 2
              batch_size: 1
        """))

        config = load_config(str(cfg_file), DecoderConfig)
        assert config.decoder.id == "decoder-01"
        assert config.decoder.model.path == "/models/model.tflite"
        assert config.decoder.detection.confidence_threshold == 0.7
        assert config.decoder.detection.species_list_path is None  # empty string -> None

    def test_load_api_config(self, tmp_path, monkeypatch):
        monkeypatch.setenv("JWT_SECRET", "super-secret-key")
        cfg_file = tmp_path / "api.yaml"
        cfg_file.write_text(textwrap.dedent("""\
            api:
              host: "0.0.0.0"
              port: 8000
              cors_origins:
                - "http://localhost:3000"
            database:
              type: "postgresql"
              host: "localhost"
              port: 5432
              database: "birdnet"
              username: "user"
              password: "pass"
            storage:
              clips_path: "/data/clips"
              spectrograms_path: "/data/spectrograms"
              max_clip_age_days: 30
            authentication:
              jwt_secret: "${JWT_SECRET}"
              jwt_expiry_hours: 24
              enable_api_keys: true
            integrations:
              birdweather:
                enabled: false
              bird_images:
                provider: "ebird"
                cache_ttl_hours: 168
              notifications:
                apprise_urls: []
            notifications:
              rules: []
        """))

        config = load_config(str(cfg_file), ApiConfig)
        assert config.api.host == "0.0.0.0"
        assert config.authentication.jwt_secret == "super-secret-key"
        assert config.integrations.birdweather.enabled is False

    def test_env_var_substitution_in_config(self, tmp_path, monkeypatch):
        monkeypatch.setenv("LISTENER_ID", "env-listener")
        monkeypatch.setenv("JWT_SECRET", "s3cret")
        cfg_file = tmp_path / "listener.yaml"
        cfg_file.write_text(textwrap.dedent("""\
            listener:
              id: "${LISTENER_ID}"
              location: "garden"
        """))

        config = load_config(str(cfg_file), ListenerConfig)
        assert config.listener.id == "env-listener"

    def test_file_not_found(self):
        with pytest.raises(ConfigError, match="not found"):
            load_config("/nonexistent/path.yaml", ListenerConfig)

    def test_malformed_yaml(self, tmp_path):
        cfg_file = tmp_path / "bad.yaml"
        cfg_file.write_text("listener:\n  id: [unterminated")
        with pytest.raises(ConfigError, match="Malformed YAML"):
            load_config(str(cfg_file), ListenerConfig)

    def test_empty_file(self, tmp_path):
        cfg_file = tmp_path / "empty.yaml"
        cfg_file.write_text("")
        with pytest.raises(ConfigError, match="empty"):
            load_config(str(cfg_file), ListenerConfig)

    def test_non_mapping_yaml(self, tmp_path):
        cfg_file = tmp_path / "list.yaml"
        cfg_file.write_text("- item1\n- item2\n")
        with pytest.raises(ConfigError, match="mapping"):
            load_config(str(cfg_file), ListenerConfig)

    def test_missing_required_field(self, tmp_path):
        cfg_file = tmp_path / "incomplete.yaml"
        cfg_file.write_text(textwrap.dedent("""\
            listener:
              location: "garden"
        """))
        with pytest.raises(ConfigError, match="Invalid configuration"):
            load_config(str(cfg_file), ListenerConfig)

    def test_invalid_value_type(self, tmp_path):
        cfg_file = tmp_path / "bad_type.yaml"
        cfg_file.write_text(textwrap.dedent("""\
            listener:
              id: "l1"
              location: "garden"
              audio:
                sample_rate: "not_a_number"
        """))
        with pytest.raises(ConfigError, match="Invalid configuration"):
            load_config(str(cfg_file), ListenerConfig)

    def test_invalid_channels_value(self, tmp_path):
        cfg_file = tmp_path / "bad_channels.yaml"
        cfg_file.write_text(textwrap.dedent("""\
            listener:
              id: "l1"
              location: "garden"
              audio:
                channels: 5
        """))
        with pytest.raises(ConfigError, match="Invalid configuration"):
            load_config(str(cfg_file), ListenerConfig)

    def test_confidence_threshold_out_of_range(self, tmp_path):
        cfg_file = tmp_path / "bad_conf.yaml"
        cfg_file.write_text(textwrap.dedent("""\
            decoder:
              id: "d1"
              model:
                path: "/m.tflite"
                labels_path: "/l.txt"
              detection:
                confidence_threshold: 1.5
        """))
        with pytest.raises(ConfigError, match="Invalid configuration"):
            load_config(str(cfg_file), DecoderConfig)

    def test_port_out_of_range(self, tmp_path):
        cfg_file = tmp_path / "bad_port.yaml"
        cfg_file.write_text(textwrap.dedent("""\
            listener:
              id: "l1"
              location: "garden"
            message_queue:
              port: 99999
        """))
        with pytest.raises(ConfigError, match="Invalid configuration"):
            load_config(str(cfg_file), ListenerConfig)


# ---------------------------------------------------------------------------
# Config model defaults tests
# ---------------------------------------------------------------------------


class TestConfigDefaults:
    """Tests that config models provide sensible defaults."""

    def test_listener_defaults(self, tmp_path):
        cfg_file = tmp_path / "minimal.yaml"
        cfg_file.write_text(textwrap.dedent("""\
            listener:
              id: "l1"
              location: "yard"
        """))
        config = load_config(str(cfg_file), ListenerConfig)
        assert config.listener.audio.sample_rate == 48000
        assert config.listener.audio.channels == 1
        assert config.message_queue.type == "redis"
        assert config.streaming.enabled is True

    def test_decoder_defaults(self, tmp_path):
        cfg_file = tmp_path / "minimal.yaml"
        cfg_file.write_text(textwrap.dedent("""\
            decoder:
              id: "d1"
              model:
                path: "/m.tflite"
                labels_path: "/l.txt"
        """))
        config = load_config(str(cfg_file), DecoderConfig)
        assert config.decoder.detection.confidence_threshold == 0.7
        assert config.processing.max_workers == 2
        assert config.storage.clip_format == "wav"


# ---------------------------------------------------------------------------
# Example config file compatibility tests
# ---------------------------------------------------------------------------


class TestExampleConfigs:
    """Tests that the example config files in config/ parse correctly."""

    def test_listener_example_config(self):
        path = Path("config/listener-config.example.yaml")
        if not path.exists():
            pytest.skip("Example listener config not found")
        config = load_config(str(path), ListenerConfig)
        assert config.listener.id == "listener-01"

    def test_decoder_example_config(self):
        path = Path("config/decoder-config.example.yaml")
        if not path.exists():
            pytest.skip("Example decoder config not found")
        config = load_config(str(path), DecoderConfig)
        assert config.decoder.id == "decoder-01"

    def test_api_example_config(self, monkeypatch):
        path = Path("config/api-config.example.yaml")
        if not path.exists():
            pytest.skip("Example API config not found")
        # Set required env vars that the example config references
        monkeypatch.setenv("DB_USER", "testuser")
        monkeypatch.setenv("DB_PASSWORD", "testpass")
        monkeypatch.setenv("JWT_SECRET", "test-secret")
        monkeypatch.setenv("BIRDWEATHER_API_KEY", "bw-key")
        monkeypatch.setenv("BIRDWEATHER_STATION_ID", "bw-station")
        monkeypatch.setenv("EBIRD_API_KEY", "ebird-key")
        config = load_config(str(path), ApiConfig)
        assert config.api.port == 8000
