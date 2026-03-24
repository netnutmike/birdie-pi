"""Tests for the listener service main application.

All PyAudio usage is mocked — no real audio hardware required.
"""

from __future__ import annotations

import signal
import sys
import threading
from queue import Empty
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

# Mock pyaudio before any listener imports (pyaudio may not be installed)
if "pyaudio" not in sys.modules:
    _mock_pyaudio = MagicMock()
    _mock_pyaudio.paInt16 = 8
    _mock_pyaudio.paInt32 = 2
    _mock_pyaudio.paFloat32 = 1
    _mock_pyaudio.paInt8 = 16
    _mock_pyaudio.paUInt8 = 32
    sys.modules["pyaudio"] = _mock_pyaudio

from listener.main import ListenerApp, main, parse_args  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_config_yaml() -> str:
    """Return a minimal valid listener YAML config string."""
    return """\
listener:
  id: "test-listener"
  location: "test-location"
  audio:
    device_index: 0
    sample_rate: 48000
    channels: 1
    chunk_duration_seconds: 3
    format: "int16"
message_queue:
  type: "redis"
  host: "localhost"
  port: 6379
  queue_name: "audio_segments"
storage:
  buffer_path: "/tmp/test-buffer"
  max_buffer_size_mb: 100
api:
  backend_url: "http://localhost:8000"
  registration_interval_seconds: 60
streaming:
  enabled: false
  port: 8001
  format: "opus"
"""


@pytest.fixture
def config_file(tmp_path):
    """Write a minimal config YAML and return its path."""
    p = tmp_path / "listener-config.yaml"
    p.write_text(_minimal_config_yaml())
    return str(p)


# ---------------------------------------------------------------------------
# CLI / parse_args tests
# ---------------------------------------------------------------------------

class TestParseArgs:
    def test_defaults(self):
        args = parse_args([])
        assert args.config == "listener-config.yaml"
        assert args.log_level == "INFO"

    def test_custom_config_path(self):
        args = parse_args(["--config", "/etc/bird/config.yaml"])
        assert args.config == "/etc/bird/config.yaml"

    def test_custom_log_level(self):
        args = parse_args(["--log-level", "DEBUG"])
        assert args.log_level == "DEBUG"

    def test_env_var_config_path(self, monkeypatch):
        monkeypatch.setenv("LISTENER_CONFIG_PATH", "/env/config.yaml")
        args = parse_args([])
        assert args.config == "/env/config.yaml"

    def test_env_var_log_level(self, monkeypatch):
        monkeypatch.setenv("LOG_LEVEL", "ERROR")
        args = parse_args([])
        assert args.log_level == "ERROR"

    def test_cli_overrides_env(self, monkeypatch):
        monkeypatch.setenv("LISTENER_CONFIG_PATH", "/env/config.yaml")
        args = parse_args(["--config", "/cli/config.yaml"])
        assert args.config == "/cli/config.yaml"


# ---------------------------------------------------------------------------
# Config loading tests
# ---------------------------------------------------------------------------

class TestConfigLoading:
    def test_load_valid_config(self, config_file):
        """main() should load config without error when given a valid file."""
        from birdnet_shared.config import ListenerConfig, load_config

        config = load_config(config_file, ListenerConfig)
        assert config.listener.id == "test-listener"
        assert config.listener.location == "test-location"
        assert config.message_queue.type == "redis"
        assert config.streaming.enabled is False

    def test_load_missing_config_raises(self, tmp_path):
        from birdnet_shared.config import ConfigError, load_config, ListenerConfig

        with pytest.raises(ConfigError, match="not found"):
            load_config(str(tmp_path / "nope.yaml"), ListenerConfig)


# ---------------------------------------------------------------------------
# Component initialisation tests
# ---------------------------------------------------------------------------

class TestComponentInit:
    @patch("listener.main.create_publisher")
    def test_init_components_creates_all(self, mock_create_pub, config_file):
        """_init_components should create capture, registration, publisher, streaming."""
        from birdnet_shared.config import ListenerConfig, load_config

        mock_pub = MagicMock()
        mock_pub.is_connected = True
        mock_create_pub.return_value = mock_pub

        config = load_config(config_file, ListenerConfig)
        app = ListenerApp(config)

        # Patch AudioCapture so PyAudio is never touched
        with patch("listener.main.AudioCapture") as MockCapture:
            mock_capture_inst = MagicMock()
            MockCapture.return_value = mock_capture_inst

            app._init_components()

        assert app._capture is mock_capture_inst
        assert app._registration is not None
        assert app._publisher is not None
        assert app._streaming_server is not None
        mock_pub.connect.assert_called_once()

    @patch("listener.main.create_publisher")
    def test_init_passes_config_to_capture(self, mock_create_pub, config_file):
        from birdnet_shared.config import ListenerConfig, load_config

        mock_pub = MagicMock()
        mock_pub.is_connected = True
        mock_create_pub.return_value = mock_pub

        config = load_config(config_file, ListenerConfig)
        app = ListenerApp(config)

        with patch("listener.main.AudioCapture") as MockCapture:
            MockCapture.return_value = MagicMock()
            app._init_components()

        MockCapture.assert_called_once_with(
            device_index=0,
            sample_rate=48000,
            channels=1,
            chunk_duration_seconds=3.0,
            format="int16",
            listener_id="test-listener",
        )


# ---------------------------------------------------------------------------
# Graceful shutdown tests
# ---------------------------------------------------------------------------

class TestGracefulShutdown:
    @patch("listener.main.create_publisher")
    def test_shutdown_stops_all_components(self, mock_create_pub, config_file):
        from birdnet_shared.config import ListenerConfig, load_config

        mock_pub = MagicMock()
        mock_pub.is_connected = True
        mock_create_pub.return_value = mock_pub

        config = load_config(config_file, ListenerConfig)
        app = ListenerApp(config)

        with patch("listener.main.AudioCapture") as MockCapture:
            mock_capture = MagicMock()
            MockCapture.return_value = mock_capture
            app._init_components()

        # Manually set registration to a mock so we can verify calls
        mock_reg = MagicMock()
        app._registration = mock_reg

        app.shutdown()

        mock_capture.stop_capture.assert_called_once()
        mock_reg.unregister.assert_called_once()
        mock_reg.close.assert_called_once()
        assert app._shutdown_event.is_set()

    @patch("listener.main.create_publisher")
    def test_shutdown_is_idempotent(self, mock_create_pub, config_file):
        from birdnet_shared.config import ListenerConfig, load_config

        mock_pub = MagicMock()
        mock_pub.is_connected = True
        mock_create_pub.return_value = mock_pub

        config = load_config(config_file, ListenerConfig)
        app = ListenerApp(config)

        with patch("listener.main.AudioCapture") as MockCapture:
            MockCapture.return_value = MagicMock()
            app._init_components()

        mock_reg = MagicMock()
        app._registration = mock_reg

        app.shutdown()
        app.shutdown()  # second call should be a no-op

        # unregister should only be called once
        mock_reg.unregister.assert_called_once()

    @patch("listener.main.create_publisher")
    def test_shutdown_flushes_publisher_buffer(self, mock_create_pub, config_file):
        from birdnet_shared.config import ListenerConfig, load_config

        mock_pub = MagicMock()
        mock_pub.is_connected = True
        mock_create_pub.return_value = mock_pub

        config = load_config(config_file, ListenerConfig)
        app = ListenerApp(config)

        with patch("listener.main.AudioCapture") as MockCapture:
            MockCapture.return_value = MagicMock()
            app._init_components()

        mock_publisher = MagicMock()
        app._publisher = mock_publisher

        app.shutdown()

        mock_publisher.flush_buffer.assert_called_once()


# ---------------------------------------------------------------------------
# Main capture loop tests
# ---------------------------------------------------------------------------

class TestCaptureLoop:
    @patch("listener.main.create_publisher")
    def test_capture_loop_publishes_segments(self, mock_create_pub, config_file):
        """The capture loop should get segments and publish them."""
        from birdnet_shared.config import ListenerConfig, load_config

        mock_pub = MagicMock()
        mock_pub.is_connected = True
        mock_create_pub.return_value = mock_pub

        config = load_config(config_file, ListenerConfig)
        app = ListenerApp(config)

        mock_capture = MagicMock()
        mock_publisher = MagicMock()
        app._capture = mock_capture
        app._publisher = mock_publisher
        app._streaming_server = None

        # Simulate: return one segment, then trigger shutdown
        fake_segment = MagicMock()
        call_count = 0

        def side_effect(timeout=1.0):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return fake_segment
            # After first segment, trigger shutdown
            app._shutdown_event.set()
            raise Empty()

        mock_capture.get_audio_segment.side_effect = side_effect

        app._capture_loop()

        mock_publisher.publish.assert_called_once_with(fake_segment)

    @patch("listener.main.create_publisher")
    def test_capture_loop_handles_empty_queue(self, mock_create_pub, config_file):
        """The loop should continue when no segment is available."""
        from birdnet_shared.config import ListenerConfig, load_config

        mock_pub = MagicMock()
        mock_pub.is_connected = True
        mock_create_pub.return_value = mock_pub

        config = load_config(config_file, ListenerConfig)
        app = ListenerApp(config)

        mock_capture = MagicMock()
        mock_publisher = MagicMock()
        app._capture = mock_capture
        app._publisher = mock_publisher
        app._streaming_server = None

        call_count = 0

        def side_effect(timeout=1.0):
            nonlocal call_count
            call_count += 1
            if call_count >= 3:
                app._shutdown_event.set()
            raise Empty()

        mock_capture.get_audio_segment.side_effect = side_effect

        app._capture_loop()

        # No segments were returned, so publish should not be called
        mock_publisher.publish.assert_not_called()
        assert call_count >= 3


# ---------------------------------------------------------------------------
# main() entry point tests
# ---------------------------------------------------------------------------

class TestMainEntryPoint:
    @patch("listener.main.ListenerApp")
    @patch("listener.main.load_config")
    @patch("listener.main.setup_logging")
    @patch("listener.main.signal.signal")
    def test_main_wires_everything(
        self, mock_signal, mock_setup_log, mock_load_cfg, mock_app_cls, config_file
    ):
        mock_config = MagicMock()
        mock_load_cfg.return_value = mock_config

        mock_app = MagicMock()
        mock_app_cls.return_value = mock_app

        main(["--config", config_file, "--log-level", "DEBUG"])

        mock_setup_log.assert_called_once_with("listener", level="DEBUG")
        mock_load_cfg.assert_called_once()
        mock_app_cls.assert_called_once_with(mock_config)
        mock_app.run.assert_called_once()

        # Verify signal handlers were registered
        signal_calls = {call.args[0] for call in mock_signal.call_args_list}
        assert signal.SIGINT in signal_calls
        assert signal.SIGTERM in signal_calls
