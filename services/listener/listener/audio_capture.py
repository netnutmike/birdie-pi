"""Audio capture module for the Listener Service.

Provides continuous audio capture using PyAudio with configurable parameters,
thread-safe buffering, and graceful error handling.

Requirements: 1.3 (configurable time segments), 1.7 (configurable audio quality)
"""

from __future__ import annotations

import struct
import threading
import time
from queue import Empty, Full, Queue
from typing import Optional

import pyaudio

from birdnet_shared.logging import get_logger
from birdnet_shared.models import AudioSegment

logger = get_logger(__name__)

# Map format strings to PyAudio format constants
FORMAT_MAP: dict[str, int] = {
    "int16": pyaudio.paInt16,
    "int32": pyaudio.paInt32,
    "float32": pyaudio.paFloat32,
    "int8": pyaudio.paInt8,
    "uint8": pyaudio.paUInt8,
}

# Bytes per sample for each format
BYTES_PER_SAMPLE: dict[str, int] = {
    "int16": 2,
    "int32": 4,
    "float32": 4,
    "int8": 1,
    "uint8": 1,
}


class AudioCaptureError(Exception):
    """Raised when audio capture encounters an unrecoverable error."""


class AudioCapture:
    """Continuous audio capture with configurable parameters and buffering.

    Captures audio from a PyAudio device in a background thread and places
    completed segments into an internal queue for consumption.

    Args:
        device_index: Index of the audio input device.
        sample_rate: Audio sample rate in Hz.
        channels: Number of audio channels (1 or 2).
        chunk_duration_seconds: Duration of each audio segment in seconds.
        format: Audio sample format string (e.g. "int16", "float32").
        listener_id: Identifier for the listener producing segments.
        buffer_size: Maximum number of segments to buffer in the queue.
        pyaudio_instance: Optional PyAudio instance (for dependency injection / testing).
    """

    def __init__(
        self,
        device_index: int = 0,
        sample_rate: int = 48000,
        channels: int = 1,
        chunk_duration_seconds: float = 3.0,
        format: str = "int16",
        listener_id: str = "listener-unknown",
        buffer_size: int = 100,
        pyaudio_instance: Optional[object] = None,
    ) -> None:
        if sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if channels not in (1, 2):
            raise ValueError("channels must be 1 or 2")
        if chunk_duration_seconds <= 0:
            raise ValueError("chunk_duration_seconds must be positive")
        if format not in FORMAT_MAP:
            raise ValueError(f"Unsupported format '{format}'. Must be one of: {list(FORMAT_MAP)}")

        self._device_index = device_index
        self._sample_rate = sample_rate
        self._channels = channels
        self._chunk_duration_seconds = chunk_duration_seconds
        self._format = format
        self._listener_id = listener_id
        self._buffer_size = buffer_size

        self._pa: Optional[object] = pyaudio_instance
        self._owns_pa = pyaudio_instance is None
        self._stream: Optional[object] = None
        self._capture_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._queue: Queue[AudioSegment] = Queue(maxsize=buffer_size)
        self._capturing = False
        self._lock = threading.Lock()

    @property
    def is_capturing(self) -> bool:
        """Whether audio capture is currently active."""
        return self._capturing

    def start_capture(self) -> None:
        """Start continuous audio capture in a background thread.

        Raises:
            AudioCaptureError: If the audio device cannot be opened.
        """
        with self._lock:
            if self._capturing:
                logger.warning("Audio capture is already running")
                return

            try:
                if self._pa is None:
                    self._pa = pyaudio.PyAudio()
                    self._owns_pa = True

                pa_format = FORMAT_MAP[self._format]
                frames_per_buffer = int(self._sample_rate * self._chunk_duration_seconds)

                self._stream = self._pa.open(
                    format=pa_format,
                    channels=self._channels,
                    rate=self._sample_rate,
                    input=True,
                    input_device_index=self._device_index,
                    frames_per_buffer=frames_per_buffer,
                )
            except (OSError, IOError) as exc:
                self._cleanup_pa()
                raise AudioCaptureError(f"Failed to open audio device {self._device_index}: {exc}")
            except Exception as exc:
                self._cleanup_pa()
                raise AudioCaptureError(f"Unexpected error opening audio device: {exc}")

            self._stop_event.clear()
            self._capturing = True

            self._capture_thread = threading.Thread(
                target=self._capture_loop, daemon=True, name="audio-capture"
            )
            self._capture_thread.start()

            logger.info(
                "Audio capture started",
                extra={
                    "context": {
                        "device_index": self._device_index,
                        "sample_rate": self._sample_rate,
                        "channels": self._channels,
                        "chunk_duration": self._chunk_duration_seconds,
                        "format": self._format,
                    }
                },
            )

    def stop_capture(self) -> None:
        """Stop capture and clean up resources."""
        with self._lock:
            if not self._capturing:
                return

            self._stop_event.set()
            self._capturing = False

        # Wait for the capture thread outside the lock
        if self._capture_thread is not None:
            self._capture_thread.join(timeout=5.0)
            self._capture_thread = None

        self._close_stream()
        self._cleanup_pa()

        logger.info("Audio capture stopped")

    def get_audio_segment(self, timeout: float = 5.0) -> AudioSegment:
        """Get the next audio segment from the internal buffer.

        Blocks until a segment is available or the timeout expires.

        Args:
            timeout: Maximum seconds to wait for a segment.

        Returns:
            The next AudioSegment from the buffer.

        Raises:
            Empty: If no segment is available within the timeout.
        """
        return self._queue.get(timeout=timeout)

    def _capture_loop(self) -> None:
        """Background loop that reads audio and enqueues segments."""
        frames_per_chunk = int(self._sample_rate * self._chunk_duration_seconds)
        bytes_per_sample = BYTES_PER_SAMPLE[self._format]
        chunk_bytes = frames_per_chunk * self._channels * bytes_per_sample

        while not self._stop_event.is_set():
            try:
                data = self._stream.read(frames_per_chunk, exception_on_overflow=False)
            except (OSError, IOError) as exc:
                logger.error(
                    "Error reading from audio device",
                    extra={"context": {"error": str(exc)}},
                )
                # Brief pause before retrying to avoid tight error loops
                if self._stop_event.wait(0.5):
                    break
                continue
            except Exception as exc:
                logger.error(
                    "Unexpected error during audio capture",
                    extra={"context": {"error": str(exc)}},
                )
                if self._stop_event.wait(0.5):
                    break
                continue

            from datetime import datetime, timezone

            segment = AudioSegment(
                listener_id=self._listener_id,
                timestamp=datetime.now(timezone.utc),
                sample_rate=self._sample_rate,
                channels=self._channels,
                data=data,
                format=self._format,
                duration_seconds=self._chunk_duration_seconds,
            )

            try:
                self._queue.put_nowait(segment)
            except Full:
                # Drop oldest segment to make room
                try:
                    self._queue.get_nowait()
                except Empty:
                    pass
                try:
                    self._queue.put_nowait(segment)
                except Full:
                    pass
                logger.warning("Audio buffer full, dropped oldest segment")

    def _close_stream(self) -> None:
        """Close the PyAudio stream if open."""
        if self._stream is not None:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception as exc:
                logger.warning(
                    "Error closing audio stream",
                    extra={"context": {"error": str(exc)}},
                )
            finally:
                self._stream = None

    def _cleanup_pa(self) -> None:
        """Terminate the PyAudio instance if we own it."""
        if self._pa is not None and self._owns_pa:
            try:
                self._pa.terminate()
            except Exception as exc:
                logger.warning(
                    "Error terminating PyAudio",
                    extra={"context": {"error": str(exc)}},
                )
            finally:
                self._pa = None
