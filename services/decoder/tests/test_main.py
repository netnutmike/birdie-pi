"""Tests for the decoder service main application.

All model loading, MQ connections, and HTTP calls are mocked —
no real model, message queue, or API backend required.
"""

from __future__ import annotations

import signal
import threading
from unittest.mock import MagicMock, patch, call

import pytest

from decoder.main import DecoderApp, main, parse_args


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_config_yaml() -> str:
    """Return a minimal valid decoder YAML config string."""
    return """\
decoder:
  id: "decoder-01"
  model:
    path: "/models/BirdNET_GLOBAL_6K_V2.4_Model_FP32.tflite"
    labels_path: "/models/BirdNET_GLOBAL_6K_V2.4_Labels.txt"
  detection:
    confidence_threshold: 0.7
    overlap_seconds: 0.0
    sensitivity: 1.0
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
"""


@pytest.fixture
def config_file(tmp_path):
    """Write a minimal config YAML and return its path."""
    p = tmp_path / "decoder-config.yaml"
    p.write_text(_minimal_config_yaml())
    return str(p)


@pytest.fixture
def decoder_config(config_file):
    """Load and return a DecoderConfig from the minimal YAML."""
    from birdnet_shared.config import DecoderConfig, load_config
    return load_config(config_file, DecoderConfig)


# ---------------------------------------------------------------------------
# CLI / parse_args tests
# ---------------------------------------------------------------------------

class TestParseArgs:
    def test_defaults(self):
        args = parse_args([])
        assert args.config == "decoder-config.yaml"
        assert args.log_level == "INFO"

    def test_custom_config_path(self):
        args = parse_args(["--config", "/etc/bird/decoder.yaml"])
        assert args.config == "/etc/bird/decoder.yaml"

    def test_custom_log_level(self):
        args = parse_args(["--log-level", "DEBUG"])
        assert args.log_level == "DEBUG"

    def test_env_var_config_path(self, monkeypatch):
        monkeypatch.setenv("DECODER_CONFIG_PATH", "/env/decoder.yaml")
        args = parse_args([])
        assert args.config == "/env/decoder.yaml"

    def test_env_var_log_level(self, monkeypatch):
        monkeypatch.setenv("LOG_LEVEL", "ERROR")
        args = parse_args([])
        assert args.log_level == "ERROR"

    def test_cli_overrides_env(self, monkeypatch):
        monkeypatch.setenv("DECODER_CONFIG_PATH", "/env/decoder.yaml")
        args = parse_args(["--config", "/cli/decoder.yaml"])
        assert args.config == "/cli/decoder.yaml"


# ---------------------------------------------------------------------------
# Config loading tests
# ---------------------------------------------------------------------------

class TestConfigLoading:
    def test_load_valid_config(self, decoder_config):
        assert decoder_config.decoder.id == "decoder-01"
        assert decoder_config.decoder.detection.confidence_threshold == 0.7
        assert decoder_config.message_queue.type == "redis"
        assert decoder_config.processing.max_workers == 2
        assert decoder_config.storage.clip_format == "wav"

    def test_load_missing_config_raises(self, tmp_path):
        from birdnet_shared.config import ConfigError, DecoderConfig, load_config

        with pytest.raises(ConfigError, match="not found"):
            load_config(str(tmp_path / "nope.yaml"), DecoderConfig)


# ---------------------------------------------------------------------------
# Component initialisation tests
# ---------------------------------------------------------------------------

class TestComponentInit:
    @patch("decoder.main.create_consumer")
    @patch("decoder.main.BirdNETModel")
    def test_init_components_creates_all(
        self, MockModel, mock_create_consumer, decoder_config
    ):
        mock_model = MagicMock()
        MockModel.return_value = mock_model

        mock_consumer = MagicMock()
        mock_create_consumer.return_value = mock_consumer

        app = DecoderApp(decoder_config)
        app._init_components()

        # Model loaded
        assert app._model is mock_model
        mock_model.load_model.assert_called_once()

        # Publisher created
        assert app._publisher is not None

        # Two workers configured (max_workers=2)
        assert len(app._consumers) == 2
        assert len(app._processors) == 2
        assert mock_create_consumer.call_count == 2
        assert mock_consumer.connect.call_count == 2

    @patch("decoder.main.create_consumer")
    @patch("decoder.main.BirdNETModel")
    def test_init_passes_model_config(
        self, MockModel, mock_create_consumer, decoder_config
    ):
        mock_model = MagicMock()
        MockModel.return_value = mock_model
        mock_create_consumer.return_value = MagicMock()

        app = DecoderApp(decoder_config)
        app._init_components()

        MockModel.assert_called_once_with(
            confidence_threshold=0.7,
            sensitivity=1.0,
            species_list_path=None,
        )
        mock_model.load_model.assert_called_once_with(
            "/models/BirdNET_GLOBAL_6K_V2.4_Model_FP32.tflite",
            "/models/BirdNET_GLOBAL_6K_V2.4_Labels.txt",
        )

    @patch("decoder.main.create_consumer")
    @patch("decoder.main.BirdNETModel")
    def test_species_filter_enabled_when_species_list_set(
        self, MockModel, mock_create_consumer, config_file
    ):
        """When species_list_path is set, filter_species should be True."""
        from birdnet_shared.config import DecoderConfig, load_config

        # Rewrite config with species_list_path
        import pathlib
        p = pathlib.Path(config_file)
        text = p.read_text().replace(
            "sensitivity: 1.0",
            "sensitivity: 1.0\n    species_list_path: /config/species.txt",
        )
        p.write_text(text)
        config = load_config(config_file, DecoderConfig)

        MockModel.return_value = MagicMock()
        mock_create_consumer.return_value = MagicMock()

        app = DecoderApp(config)
        app._init_components()

        # All processors should have filter_species=True
        for proc in app._processors:
            assert proc._filter_species is True


# ---------------------------------------------------------------------------
# Worker thread tests
# ---------------------------------------------------------------------------

class TestWorkerThreads:
    @patch("decoder.main.create_consumer")
    @patch("decoder.main.BirdNETModel")
    def test_run_starts_worker_threads(
        self, MockModel, mock_create_consumer, decoder_config
    ):
        MockModel.return_value = MagicMock()

        mock_consumer = MagicMock()
        # Make consume() block briefly then return
        mock_consumer.consume.side_effect = lambda cb: None
        mock_create_consumer.return_value = mock_consumer

        app = DecoderApp(decoder_config)

        # Run in a thread so we can shut it down
        run_thread = threading.Thread(target=app.run, daemon=True)
        run_thread.start()

        # Give workers time to start
        import time
        time.sleep(0.2)

        assert len(app._workers) == 2
        for t in app._workers:
            assert t.name.startswith("decoder-worker-")

        app.shutdown()
        run_thread.join(timeout=2.0)

    @patch("decoder.main.create_consumer")
    @patch("decoder.main.BirdNETModel")
    def test_single_worker_config(self, MockModel, mock_create_consumer, config_file):
        """With max_workers=1, only one worker thread should be created."""
        from birdnet_shared.config import DecoderConfig, load_config
        import pathlib

        p = pathlib.Path(config_file)
        text = p.read_text().replace("max_workers: 2", "max_workers: 1")
        p.write_text(text)
        config = load_config(config_file, DecoderConfig)

        MockModel.return_value = MagicMock()
        mock_consumer = MagicMock()
        mock_consumer.consume.side_effect = lambda cb: None
        mock_create_consumer.return_value = mock_consumer

        app = DecoderApp(config)

        run_thread = threading.Thread(target=app.run, daemon=True)
        run_thread.start()

        import time
        time.sleep(0.2)

        assert len(app._workers) == 1
        assert len(app._consumers) == 1

        app.shutdown()
        run_thread.join(timeout=2.0)


# ---------------------------------------------------------------------------
# Graceful shutdown tests
# ---------------------------------------------------------------------------

class TestGracefulShutdown:
    @patch("decoder.main.create_consumer")
    @patch("decoder.main.BirdNETModel")
    def test_shutdown_disconnects_consumers(
        self, MockModel, mock_create_consumer, decoder_config
    ):
        MockModel.return_value = MagicMock()
        mock_consumer = MagicMock()
        mock_create_consumer.return_value = mock_consumer

        app = DecoderApp(decoder_config)
        app._init_components()
        app.shutdown()

        assert mock_consumer.disconnect.call_count == 2
        assert app._shutdown_event.is_set()

    @patch("decoder.main.create_consumer")
    @patch("decoder.main.BirdNETModel")
    def test_shutdown_closes_publisher(
        self, MockModel, mock_create_consumer, decoder_config
    ):
        MockModel.return_value = MagicMock()
        mock_create_consumer.return_value = MagicMock()

        app = DecoderApp(decoder_config)
        app._init_components()

        mock_pub = MagicMock()
        app._publisher = mock_pub

        app.shutdown()

        mock_pub.close.assert_called_once()

    @patch("decoder.main.create_consumer")
    @patch("decoder.main.BirdNETModel")
    def test_shutdown_is_idempotent(
        self, MockModel, mock_create_consumer, decoder_config
    ):
        MockModel.return_value = MagicMock()
        mock_consumer = MagicMock()
        mock_create_consumer.return_value = mock_consumer

        app = DecoderApp(decoder_config)
        app._init_components()

        app.shutdown()
        app.shutdown()  # second call should be a no-op

        # disconnect should only be called once per consumer
        assert mock_consumer.disconnect.call_count == 2  # 2 consumers, 1 call each


# ---------------------------------------------------------------------------
# main() entry point tests
# ---------------------------------------------------------------------------

class TestMainEntryPoint:
    @patch("decoder.main.DecoderApp")
    @patch("decoder.main.load_config")
    @patch("decoder.main.setup_logging")
    @patch("decoder.main.signal.signal")
    def test_main_wires_everything(
        self, mock_signal, mock_setup_log, mock_load_cfg, mock_app_cls, config_file
    ):
        mock_config = MagicMock()
        mock_load_cfg.return_value = mock_config

        mock_app = MagicMock()
        mock_app_cls.return_value = mock_app

        main(["--config", config_file, "--log-level", "DEBUG"])

        mock_setup_log.assert_called_once_with("decoder", level="DEBUG")
        mock_load_cfg.assert_called_once()
        mock_app_cls.assert_called_once_with(mock_config)
        mock_app.run.assert_called_once()

        # Verify signal handlers were registered
        signal_calls = {c.args[0] for c in mock_signal.call_args_list}
        assert signal.SIGINT in signal_calls
        assert signal.SIGTERM in signal_calls

    @patch("decoder.main.DecoderApp")
    @patch("decoder.main.load_config")
    @patch("decoder.main.setup_logging")
    @patch("decoder.main.signal.signal")
    def test_main_uses_default_config_path(
        self, mock_signal, mock_setup_log, mock_load_cfg, mock_app_cls
    ):
        mock_load_cfg.return_value = MagicMock()
        mock_app_cls.return_value = MagicMock()

        main(["--config", "decoder-config.yaml"])

        # Verify load_config was called with the default path
        args, _ = mock_load_cfg.call_args
        assert args[0] == "decoder-config.yaml"
