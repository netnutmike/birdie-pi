"""Unit tests for DecoderProcessor.

All MQ, model, and clip extraction operations are mocked — no real
model, message broker, or audio hardware is needed.
"""

from __future__ import annotations

import base64
from unittest.mock import MagicMock, call, patch

import numpy as np
import pytest

from birdnet_shared.models import Detection
from decoder.processor import DecoderProcessor, deserialize_audio


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_message(
    listener_id: str = "listener-01",
    sample_rate: int = 48000,
    channels: int = 1,
    fmt: str = "int16",
    duration_seconds: float = 3.0,
) -> dict:
    """Build a message dict matching the queue format."""
    n_samples = int(sample_rate * duration_seconds * channels)
    audio = np.zeros(n_samples, dtype=np.int16)
    return {
        "listener_id": listener_id,
        "timestamp": "2024-01-15T10:30:00Z",
        "audio_data": base64.b64encode(audio.tobytes()).decode("ascii"),
        "sample_rate": sample_rate,
        "channels": channels,
        "format": fmt,
        "duration_seconds": duration_seconds,
    }


def _make_detection(**kwargs) -> Detection:
    defaults = dict(
        listener_id="listener-01",
        species_code="AR",
        common_name="American Robin",
        scientific_name="Turdus migratorius",
        confidence=0.9,
        start_time=0.0,
        end_time=3.0,
    )
    defaults.update(kwargs)
    return Detection(**defaults)


def _make_processor(
    detections: list[Detection] | None = None,
    filter_species: bool = False,
    clips_path: str = "/data/clips",
    clip_padding_seconds: float = 2.0,
) -> tuple[DecoderProcessor, MagicMock, MagicMock, MagicMock]:
    """Build a DecoderProcessor with mocked dependencies.

    Returns (processor, mock_consumer, mock_model, mock_clip_extractor).
    """
    consumer = MagicMock()
    model = MagicMock(spec=["predict", "filter_by_species_list", "is_loaded"])
    model.predict.return_value = detections or []
    model.filter_by_species_list.side_effect = lambda d: d

    clip_extractor = MagicMock()
    clip_extractor.extract_clip.return_value = MagicMock(clip_id="clip-1")
    clip_extractor.save_clip.return_value = f"{clips_path}/clip-1.wav"

    processor = DecoderProcessor(
        consumer=consumer,
        model=model,
        clip_extractor=clip_extractor,
        clips_path=clips_path,
        clip_padding_seconds=clip_padding_seconds,
        filter_species=filter_species,
    )
    return processor, consumer, model, clip_extractor


# ---------------------------------------------------------------------------
# deserialize_audio tests
# ---------------------------------------------------------------------------


class TestDeserializeAudio:
    def test_int16_mono(self):
        msg = _make_message(sample_rate=48000, channels=1, fmt="int16", duration_seconds=1.0)
        audio, sr, lid, ts = deserialize_audio(msg)

        assert sr == 48000
        assert lid == "listener-01"
        assert ts == "2024-01-15T10:30:00Z"
        assert audio.dtype == np.int16
        assert len(audio) == 48000

    def test_float32_mono(self):
        n_samples = 16000
        raw = np.ones(n_samples, dtype=np.float32)
        msg = {
            "listener_id": "l-02",
            "timestamp": "2024-06-01T00:00:00Z",
            "audio_data": base64.b64encode(raw.tobytes()).decode("ascii"),
            "sample_rate": 16000,
            "channels": 1,
            "format": "float32",
            "duration_seconds": 1.0,
        }
        audio, sr, lid, ts = deserialize_audio(msg)

        assert audio.dtype == np.float32
        assert len(audio) == n_samples
        np.testing.assert_array_equal(audio, raw)

    def test_stereo_to_mono(self):
        # 2 channels, 100 samples per channel
        stereo = np.array([[10, 20]] * 100, dtype=np.int16).flatten()
        msg = {
            "listener_id": "l-03",
            "timestamp": "2024-01-01T00:00:00Z",
            "audio_data": base64.b64encode(stereo.tobytes()).decode("ascii"),
            "sample_rate": 48000,
            "channels": 2,
            "format": "int16",
            "duration_seconds": 0.002,
        }
        audio, sr, lid, ts = deserialize_audio(msg)

        assert len(audio) == 100  # mono
        # Mean of 10 and 20 = 15
        assert audio[0] == 15

    def test_defaults_for_missing_fields(self):
        raw = np.zeros(100, dtype=np.int16)
        msg = {
            "audio_data": base64.b64encode(raw.tobytes()).decode("ascii"),
            "sample_rate": 48000,
        }
        audio, sr, lid, ts = deserialize_audio(msg)

        assert lid == "unknown"
        assert ts == ""
        assert audio.dtype == np.int16

    def test_unknown_format_defaults_to_int16(self):
        raw = np.zeros(100, dtype=np.int16)
        msg = {
            "audio_data": base64.b64encode(raw.tobytes()).decode("ascii"),
            "sample_rate": 48000,
            "format": "pcm_s24le",
        }
        audio, sr, lid, ts = deserialize_audio(msg)
        assert audio.dtype == np.int16


# ---------------------------------------------------------------------------
# DecoderProcessor.process_message tests
# ---------------------------------------------------------------------------


class TestProcessMessage:
    def test_no_detections(self):
        processor, consumer, model, clip_ext = _make_processor(detections=[])
        msg = _make_message()

        result = processor.process_message("msg-1", msg)

        assert result == []
        model.predict.assert_called_once()
        consumer.acknowledge.assert_called_once_with("msg-1")
        clip_ext.extract_clip.assert_not_called()

    def test_single_detection(self):
        det = _make_detection()
        processor, consumer, model, clip_ext = _make_processor(detections=[det])
        msg = _make_message()

        result = processor.process_message("msg-2", msg)

        assert len(result) == 1
        assert result[0].species_code == "AR"
        consumer.acknowledge.assert_called_once_with("msg-2")
        clip_ext.extract_clip.assert_called_once()
        clip_ext.save_clip.assert_called_once()
        assert result[0].audio_clip_path is not None

    def test_multiple_detections(self):
        d1 = _make_detection(species_code="AR", confidence=0.95)
        d2 = _make_detection(species_code="BJ", common_name="Blue Jay", confidence=0.85)
        processor, consumer, model, clip_ext = _make_processor(detections=[d1, d2])
        msg = _make_message()

        result = processor.process_message("msg-3", msg)

        assert len(result) == 2
        assert clip_ext.extract_clip.call_count == 2
        assert clip_ext.save_clip.call_count == 2
        consumer.acknowledge.assert_called_once_with("msg-3")

    def test_acknowledge_called_after_processing(self):
        """Message is acknowledged only after successful processing."""
        det = _make_detection()
        processor, consumer, model, clip_ext = _make_processor(detections=[det])
        msg = _make_message()

        processor.process_message("msg-4", msg)

        # acknowledge should be called exactly once
        consumer.acknowledge.assert_called_once_with("msg-4")

    def test_no_acknowledge_on_predict_error(self):
        """If model.predict raises, acknowledge should NOT be called."""
        processor, consumer, model, clip_ext = _make_processor()
        model.predict.side_effect = RuntimeError("model error")
        msg = _make_message()

        with pytest.raises(RuntimeError, match="model error"):
            processor.process_message("msg-5", msg)

        consumer.acknowledge.assert_not_called()

    def test_listener_id_passed_to_model(self):
        processor, consumer, model, clip_ext = _make_processor()
        msg = _make_message(listener_id="my-listener")

        processor.process_message("msg-6", msg)

        _, kwargs = model.predict.call_args
        assert kwargs["listener_id"] == "my-listener"

    def test_clip_padding_passed_to_extractor(self):
        det = _make_detection()
        processor, consumer, model, clip_ext = _make_processor(
            detections=[det], clip_padding_seconds=5.0
        )
        msg = _make_message()

        processor.process_message("msg-7", msg)

        _, kwargs = clip_ext.extract_clip.call_args
        assert kwargs["padding_seconds"] == 5.0

    def test_clips_path_passed_to_save(self):
        det = _make_detection()
        processor, consumer, model, clip_ext = _make_processor(
            detections=[det], clips_path="/my/clips"
        )
        msg = _make_message()

        processor.process_message("msg-8", msg)

        clip_ext.save_clip.assert_called_once()
        args = clip_ext.save_clip.call_args[0]
        assert args[1] == "/my/clips"


# ---------------------------------------------------------------------------
# Species filtering tests
# ---------------------------------------------------------------------------


class TestSpeciesFiltering:
    def test_filter_species_enabled(self):
        d1 = _make_detection(species_code="AR")
        d2 = _make_detection(species_code="BJ", common_name="Blue Jay")
        processor, consumer, model, clip_ext = _make_processor(
            detections=[d1, d2], filter_species=True
        )
        # Override side_effect so return_value is used
        model.filter_by_species_list.side_effect = None
        model.filter_by_species_list.return_value = [d1]
        msg = _make_message()

        result = processor.process_message("msg-f1", msg)

        assert len(result) == 1
        assert result[0].species_code == "AR"
        model.filter_by_species_list.assert_called_once()

    def test_filter_species_disabled(self):
        d1 = _make_detection(species_code="AR")
        processor, consumer, model, clip_ext = _make_processor(
            detections=[d1], filter_species=False
        )
        msg = _make_message()

        result = processor.process_message("msg-f2", msg)

        assert len(result) == 1
        model.filter_by_species_list.assert_not_called()


# ---------------------------------------------------------------------------
# start() / callback tests
# ---------------------------------------------------------------------------


class TestStart:
    def test_start_calls_consume_with_callback(self):
        processor, consumer, model, clip_ext = _make_processor()

        processor.start()

        consumer.consume.assert_called_once()
        callback = consumer.consume.call_args[0][0]
        assert callable(callback)

    def test_callback_processes_message(self):
        det = _make_detection()
        processor, consumer, model, clip_ext = _make_processor(detections=[det])
        msg = _make_message()

        # Simulate what consume() does: call the callback
        processor._on_message("msg-cb1", msg)

        model.predict.assert_called_once()
        consumer.acknowledge.assert_called_once_with("msg-cb1")

    def test_callback_does_not_raise_on_error(self):
        """The callback should catch exceptions so consume() keeps running."""
        processor, consumer, model, clip_ext = _make_processor()
        model.predict.side_effect = RuntimeError("boom")
        msg = _make_message()

        # Should not raise
        processor._on_message("msg-cb2", msg)

        consumer.acknowledge.assert_not_called()
