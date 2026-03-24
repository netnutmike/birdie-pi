"""Listener service main application.

Wires together audio capture, registration, publishing, and streaming
components. Provides a CLI entry point with graceful shutdown handling.

Requirements: 1.1 (Listener_Service SHALL run independently)
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time
from queue import Empty
from typing import Optional

import uvicorn

from birdnet_shared.config import ListenerConfig, load_config
from birdnet_shared.logging import get_logger, setup_logging
from birdnet_shared.mq.factory import create_publisher

from listener.audio_capture import AudioCapture
from listener.publisher import AudioSegmentPublisher
from listener.registration import ListenerRegistration
from listener.streaming import StreamingServer, create_app

logger = get_logger(__name__)


class ListenerApp:
    """Main listener application that orchestrates all components.

    Args:
        config: Validated listener configuration.
    """

    def __init__(self, config: ListenerConfig) -> None:
        self._config = config
        self._shutdown_event = threading.Event()
        self._capture: Optional[AudioCapture] = None
        self._registration: Optional[ListenerRegistration] = None
        self._publisher: Optional[AudioSegmentPublisher] = None
        self._streaming_server: Optional[StreamingServer] = None
        self._uvicorn_server: Optional[uvicorn.Server] = None
        self._streaming_thread: Optional[threading.Thread] = None

    def _init_components(self) -> None:
        """Initialise all listener components from configuration."""
        cfg = self._config
        listener_id = cfg.listener.id

        # Audio capture
        self._capture = AudioCapture(
            device_index=cfg.listener.audio.device_index,
            sample_rate=cfg.listener.audio.sample_rate,
            channels=cfg.listener.audio.channels,
            chunk_duration_seconds=cfg.listener.audio.chunk_duration_seconds,
            format=cfg.listener.audio.format,
            listener_id=listener_id,
        )

        # Registration
        self._registration = ListenerRegistration(
            backend_url=cfg.api.backend_url,
            listener_id=listener_id,
            location=cfg.listener.location,
            registration_interval_seconds=cfg.api.registration_interval_seconds,
        )

        # Message queue publisher
        mq_publisher = create_publisher(cfg.message_queue)
        mq_publisher.connect()
        self._publisher = AudioSegmentPublisher(
            publisher=mq_publisher,
            topic=cfg.message_queue.queue_name,
            buffer_path=cfg.storage.buffer_path,
            max_buffer_size_mb=cfg.storage.max_buffer_size_mb,
        )

        # Streaming server
        self._streaming_server = StreamingServer(
            audio_source=self._capture,
            queue_connected=mq_publisher.is_connected,
        )

        logger.info(
            "All components initialised",
            extra={"context": {"listener_id": listener_id}},
        )

    def _run_streaming(self) -> None:
        """Start the streaming FastAPI server in a background thread."""
        if not self._config.streaming.enabled:
            return

        app = create_app(
            audio_source=self._capture,
            queue_connected=True,
        )
        config = uvicorn.Config(
            app,
            host="0.0.0.0",
            port=self._config.streaming.port,
            log_level="warning",
        )
        self._uvicorn_server = uvicorn.Server(config)
        self._streaming_thread = threading.Thread(
            target=self._uvicorn_server.run,
            daemon=True,
            name="streaming-server",
        )
        self._streaming_thread.start()
        logger.info(
            "Streaming server started",
            extra={"context": {"port": self._config.streaming.port}},
        )

    def _capture_loop(self) -> None:
        """Main loop: capture audio → publish → broadcast."""
        while not self._shutdown_event.is_set():
            try:
                segment = self._capture.get_audio_segment(timeout=1.0)
            except Empty:
                continue

            # Publish to message queue
            self._publisher.publish(segment)

            # Broadcast to streaming clients
            if self._streaming_server is not None:
                import asyncio

                try:
                    loop = asyncio.new_event_loop()
                    loop.run_until_complete(
                        self._streaming_server.broadcast(segment.data)
                    )
                    loop.close()
                except Exception:
                    pass

    def run(self) -> None:
        """Start the listener service and block until shutdown."""
        self._init_components()

        # Register with API backend
        self._registration.register()
        self._registration.start_heartbeat()

        # Start audio capture
        self._capture.start_capture()

        # Start streaming server
        self._run_streaming()

        # Flush any previously buffered messages
        self._publisher.flush_buffer()

        logger.info("Listener service running")

        # Run the main capture loop
        try:
            self._capture_loop()
        except Exception as exc:
            logger.error(
                "Capture loop error",
                extra={"context": {"error": str(exc)}},
            )
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """Gracefully shut down all components."""
        if self._shutdown_event.is_set():
            return
        self._shutdown_event.set()
        logger.info("Shutting down listener service")

        # Stop audio capture
        if self._capture is not None:
            self._capture.stop_capture()

        # Flush publisher buffer
        if self._publisher is not None:
            self._publisher.flush_buffer()

        # Stop streaming server
        if self._uvicorn_server is not None:
            self._uvicorn_server.should_exit = True

        # Unregister and close registration
        if self._registration is not None:
            self._registration.unregister()
            self._registration.close()

        logger.info("Listener service stopped")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments.

    Args:
        argv: Argument list (defaults to ``sys.argv[1:]``).
    """
    parser = argparse.ArgumentParser(
        prog="birdnet-listener",
        description="BirdNET Listener Service — capture and publish audio segments",
    )
    parser.add_argument(
        "--config",
        default=os.environ.get("LISTENER_CONFIG_PATH", "listener-config.yaml"),
        help="Path to YAML configuration file (default: $LISTENER_CONFIG_PATH or listener-config.yaml)",
    )
    parser.add_argument(
        "--log-level",
        default=os.environ.get("LOG_LEVEL", "INFO"),
        choices=["DEBUG", "INFO", "WARN", "WARNING", "ERROR", "CRITICAL"],
        help="Log level (default: $LOG_LEVEL or INFO)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """Entry point for the listener service."""
    args = parse_args(argv)

    setup_logging("listener", level=args.log_level)

    logger.info(
        "Loading configuration",
        extra={"context": {"path": args.config}},
    )
    config = load_config(args.config, ListenerConfig)

    app = ListenerApp(config)

    # Handle SIGINT / SIGTERM for graceful shutdown
    def _signal_handler(signum: int, frame: object) -> None:
        logger.info("Received signal %s, initiating shutdown", signum)
        app.shutdown()

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    app.run()


if __name__ == "__main__":
    main()
