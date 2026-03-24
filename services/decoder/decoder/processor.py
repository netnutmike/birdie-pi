"""Message consumer and processor for the Decoder service.

Consumes audio segment messages from the message queue, runs them through
the BirdNET model, extracts audio clips for detections, and acknowledges
messages after successful processing.

Requirements:
    2.1 - Consume audio segments from the message queue
    2.2 - Process audio using BirdNET machine learning models
    2.6 - Acknowledge message consumption to prevent reprocessing
    2.7 - Support configurable confidence thresholds
"""

from __future__ import annotations

import base64
from typing import Any

import numpy as np

from birdnet_shared.logging import get_logger
from birdnet_shared.models import Detection
from birdnet_shared.mq.base import MessageConsumer
from decoder.clip_extractor import ClipExtractor
from decoder.model import BirdNETModel

logger = get_logger(__name__)

# Numpy dtype lookup for the "format" field in messages
_FORMAT_DTYPE: dict[str, type[np.generic]] = {
    "int16": np.int16,
    "int32": np.int32,
    "float32": np.float32,
    "float64": np.float64,
}


def deserialize_audio(data: dict[str, Any]) -> tuple[np.ndarray, int, str, str]:
    """Deserialize a queue message into audio data and metadata.

    Parameters
    ----------
    data:
        Message dict with keys: audio_data (base64), sample_rate, channels,
        format, listener_id, timestamp.

    Returns
    -------
    Tuple of (audio_array, sample_rate, listener_id, timestamp).
    """
    audio_bytes = base64.b64decode(data["audio_data"])
    fmt = data.get("format", "int16")
    dtype = _FORMAT_DTYPE.get(fmt, np.int16)
    audio_data = np.frombuffer(audio_bytes, dtype=dtype)

    channels = data.get("channels", 1)
    if channels == 2:
        audio_data = audio_data.reshape(-1, 2).mean(axis=1).astype(dtype)

    sample_rate = int(data["sample_rate"])
    listener_id = data.get("listener_id", "unknown")
    timestamp = data.get("timestamp", "")

    return audio_data, sample_rate, listener_id, timestamp


class DecoderProcessor:
    """Consume audio segments from a message queue and run BirdNET inference.

    The processor works with the callback-based ``MessageConsumer.consume()``
    interface.  Call :meth:`start` to begin consuming, or use
    :meth:`process_message` directly for single-message processing.

    Parameters
    ----------
    consumer:
        A connected ``MessageConsumer`` instance.
    model:
        A loaded ``BirdNETModel`` for running predictions.
    clip_extractor:
        A ``ClipExtractor`` for saving audio clips around detections.
    clips_path:
        Directory to save extracted audio clips.
    clip_padding_seconds:
        Padding in seconds around detections when extracting clips.
    filter_species:
        Whether to apply species-list filtering after prediction.
    """

    def __init__(
        self,
        consumer: MessageConsumer,
        model: BirdNETModel,
        clip_extractor: ClipExtractor,
        clips_path: str = "/data/clips",
        clip_padding_seconds: float = 2.0,
        filter_species: bool = False,
    ) -> None:
        self._consumer = consumer
        self._model = model
        self._clip_extractor = clip_extractor
        self._clips_path = clips_path
        self._clip_padding_seconds = clip_padding_seconds
        self._filter_species = filter_species

    def start(self) -> None:
        """Begin consuming messages from the queue.

        This is a blocking call that delegates to
        ``MessageConsumer.consume(callback)``.
        """
        logger.info("decoder_processor_starting")
        self._consumer.consume(self._on_message)

    def process_message(self, message_id: str, data: dict[str, Any]) -> list[Detection]:
        """Process a single audio segment message and return detections.

        The message is deserialized, run through the model, optionally
        filtered by species list, and clips are extracted for each
        detection.  On success the message is acknowledged.

        Parameters
        ----------
        message_id:
            Broker-assigned message identifier.
        data:
            Deserialized message payload.

        Returns
        -------
        List of ``Detection`` objects (may be empty).
        """
        audio_data, sample_rate, listener_id, timestamp = deserialize_audio(data)

        detections = self._model.predict(
            audio_data,
            sample_rate,
            listener_id=listener_id,
        )

        if self._filter_species:
            detections = self._model.filter_by_species_list(detections)

        for detection in detections:
            self._extract_and_save_clip(audio_data, detection, sample_rate)

        self._consumer.acknowledge(message_id)

        logger.info(
            "message_processed",
            extra={
                "context": {
                    "message_id": message_id,
                    "listener_id": listener_id,
                    "num_detections": len(detections),
                }
            },
        )

        return detections

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _on_message(self, message_id: str, data: dict[str, Any]) -> None:
        """Callback passed to ``MessageConsumer.consume()``."""
        try:
            self.process_message(message_id, data)
        except Exception:
            logger.exception(
                "processing_failed",
                extra={"context": {"message_id": message_id}},
            )

    def _extract_and_save_clip(
        self,
        audio_data: np.ndarray,
        detection: Detection,
        sample_rate: int,
    ) -> None:
        """Extract an audio clip for a detection and save it to disk."""
        clip = self._clip_extractor.extract_clip(
            audio_data,
            detection,
            sample_rate=sample_rate,
            padding_seconds=self._clip_padding_seconds,
        )
        saved_path = self._clip_extractor.save_clip(clip, self._clips_path)
        detection.audio_clip_path = saved_path
