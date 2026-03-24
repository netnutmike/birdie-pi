"""Decoder service main application.

Wires together BirdNET model, message queue consumer, clip extractor,
detection publisher, and decoder processor. Supports multiple worker
threads for parallel processing and graceful shutdown.

Requirements: 2.5 (Decoder_Service SHALL support running multiple
instances for parallel processing)
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
from typing import Optional

from birdnet_shared.config import DecoderConfig, load_config
from birdnet_shared.logging import get_logger, setup_logging
from birdnet_shared.mq.factory import create_consumer

from decoder.clip_extractor import ClipExtractor
from decoder.detection_publisher import DetectionPublisher
from decoder.model import BirdNETModel
from decoder.processor import DecoderProcessor

logger = get_logger(__name__)


class DecoderApp:
    """Main decoder application that orchestrates all components.

    Args:
        config: Validated decoder configuration.
    """

    def __init__(self, config: DecoderConfig) -> None:
        self._config = config
        self._shutdown_event = threading.Event()
        self._model: Optional[BirdNETModel] = None
        self._publisher: Optional[DetectionPublisher] = None
        self._workers: list[threading.Thread] = []
        self._consumers: list = []
        self._processors: list[DecoderProcessor] = []

    def _init_model(self) -> BirdNETModel:
        """Load the BirdNET model (shared across workers)."""
        cfg = self._config.decoder
        model = BirdNETModel(
            confidence_threshold=cfg.detection.confidence_threshold,
            sensitivity=cfg.detection.sensitivity,
            species_list_path=cfg.detection.species_list_path,
        )
        model.load_model(cfg.model.path, cfg.model.labels_path)
        logger.info(
            "BirdNET model loaded",
            extra={"context": {"model_path": cfg.model.path}},
        )
        return model

    def _init_components(self) -> None:
        """Initialise all decoder components from configuration."""
        cfg = self._config

        # Load model (thread-safe, shared across workers)
        self._model = self._init_model()

        # Detection publisher (shared)
        self._publisher = DetectionPublisher(
            backend_url=cfg.api.backend_url,
        )

        # Clip extractor config
        clip_format = cfg.storage.clip_format

        # Create one consumer + processor per worker thread
        max_workers = cfg.processing.max_workers
        filter_species = cfg.decoder.detection.species_list_path is not None

        for i in range(max_workers):
            consumer = create_consumer(cfg.message_queue)
            consumer.connect()
            self._consumers.append(consumer)

            extractor = ClipExtractor(default_format=clip_format)

            processor = DecoderProcessor(
                consumer=consumer,
                model=self._model,
                clip_extractor=extractor,
                clips_path=cfg.storage.clips_path,
                clip_padding_seconds=cfg.storage.clip_padding_seconds,
                filter_species=filter_species,
            )
            self._processors.append(processor)

        logger.info(
            "All components initialised",
            extra={"context": {
                "decoder_id": cfg.decoder.id,
                "max_workers": max_workers,
            }},
        )

    def run(self) -> None:
        """Start the decoder service and block until shutdown."""
        self._init_components()

        # Start worker threads
        for i, processor in enumerate(self._processors):
            t = threading.Thread(
                target=processor.start,
                daemon=True,
                name=f"decoder-worker-{i}",
            )
            t.start()
            self._workers.append(t)

        logger.info(
            "Decoder service running",
            extra={"context": {"num_workers": len(self._workers)}},
        )

        # Block until shutdown signal
        self._shutdown_event.wait()

    def shutdown(self) -> None:
        """Gracefully shut down all components."""
        if self._shutdown_event.is_set():
            return
        self._shutdown_event.set()
        logger.info("Shutting down decoder service")

        # Disconnect consumers (will cause consume() loops to exit)
        for consumer in self._consumers:
            try:
                consumer.disconnect()
            except Exception:
                logger.exception("Error disconnecting consumer")

        # Wait for worker threads to finish
        for t in self._workers:
            t.join(timeout=5.0)

        # Close detection publisher
        if self._publisher is not None:
            self._publisher.close()

        logger.info("Decoder service stopped")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments.

    Args:
        argv: Argument list (defaults to ``sys.argv[1:]``).
    """
    parser = argparse.ArgumentParser(
        prog="birdnet-decoder",
        description="BirdNET Decoder Service — process audio segments for bird detection",
    )
    parser.add_argument(
        "--config",
        default=os.environ.get("DECODER_CONFIG_PATH", "decoder-config.yaml"),
        help="Path to YAML configuration file (default: $DECODER_CONFIG_PATH or decoder-config.yaml)",
    )
    parser.add_argument(
        "--log-level",
        default=os.environ.get("LOG_LEVEL", "INFO"),
        choices=["DEBUG", "INFO", "WARN", "WARNING", "ERROR", "CRITICAL"],
        help="Log level (default: $LOG_LEVEL or INFO)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """Entry point for the decoder service."""
    args = parse_args(argv)

    setup_logging("decoder", level=args.log_level)

    logger.info(
        "Loading configuration",
        extra={"context": {"path": args.config}},
    )
    config = load_config(args.config, DecoderConfig)

    app = DecoderApp(config)

    # Handle SIGINT / SIGTERM for graceful shutdown
    def _signal_handler(signum: int, frame: object) -> None:
        logger.info("Received signal %s, initiating shutdown", signum)
        app.shutdown()

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    app.run()


if __name__ == "__main__":
    main()
