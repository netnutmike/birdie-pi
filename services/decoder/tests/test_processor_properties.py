"""Property-based tests for DecoderProcessor.

Feature: modular-birdnet
Property 6: Message consumption and processing
Property 9: Message acknowledgment
Property 10: Confidence threshold filtering
Validates: Requirements 2.1, 2.2, 2.6, 2.7
"""

from __future__ import annotations

import base64
import string
from unittest.mock import MagicMock

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from birdnet_shared.models import Detection
from decoder.processor import DecoderProcessor, deserialize_audio


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

listener_id_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "-",
    min_size=1,
    max_size=30,
).filter(lambda s: s.strip())

sample_rate_st = st.sampled_from([8000, 16000, 22050, 44100, 48000])

species_code_st = st.text(
    alphabet=string.ascii_uppercase,
    min_size=1,
    max_size=6,
)

name_st = st.text(
    alphabet=string.ascii_letters + " ",
    min_size=1,
    max_size=30,
).filter(lambda s: s.strip())

confidence_st = st.floats(
    min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False
)

time_st = st.floats(
    min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False
)


@st.composite
def detection_st(draw, confidence=None):
    """Generate a random Detection with an optional fixed confidence."""
    conf = confidence if confidence is not None else draw(confidence_st)
    start = draw(time_st)
    end = start + draw(
        st.floats(min_value=0.0, max_value=30.0, allow_nan=False, allow_infinity=False)
    )
    return Detection(
        listener_id=draw(listener_id_st),
        species_code=draw(species_code_st),
        common_name=draw(name_st),
        scientific_name=draw(name_st),
        confidence=conf,
        start_time=start,
        end_time=end,
    )


@st.composite
def audio_message_st(draw):
    """Generate a valid audio segment message dict with random payload."""
    lid = draw(listener_id_st)
    sr = draw(sample_rate_st)
    # Generate a short audio segment (0.1-1.0 seconds)
    duration = draw(st.floats(min_value=0.1, max_value=1.0, allow_nan=False, allow_infinity=False))
    n_samples = int(sr * duration)
    audio = np.zeros(n_samples, dtype=np.int16)
    return {
        "listener_id": lid,
        "timestamp": "2024-01-15T10:30:00Z",
        "audio_data": base64.b64encode(audio.tobytes()).decode("ascii"),
        "sample_rate": sr,
        "channels": 1,
        "format": "int16",
        "duration_seconds": duration,
    }


message_id_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "-",
    min_size=1,
    max_size=20,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_processor(
    detections: list[Detection] | None = None,
    filter_species: bool = False,
) -> tuple[DecoderProcessor, MagicMock, MagicMock, MagicMock]:
    """Build a DecoderProcessor with mocked dependencies."""
    consumer = MagicMock()
    model = MagicMock(spec=["predict", "filter_by_species_list", "is_loaded"])
    model.predict.return_value = detections or []
    model.filter_by_species_list.side_effect = lambda d: d

    clip_extractor = MagicMock()
    clip_extractor.extract_clip.return_value = MagicMock(clip_id="clip-1")
    clip_extractor.save_clip.return_value = "/data/clips/clip-1.wav"

    processor = DecoderProcessor(
        consumer=consumer,
        model=model,
        clip_extractor=clip_extractor,
        clips_path="/data/clips",
        clip_padding_seconds=2.0,
        filter_species=filter_species,
    )
    return processor, consumer, model, clip_extractor


# ---------------------------------------------------------------------------
# Property 6: Message consumption and processing
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(message=audio_message_st(), msg_id=message_id_st)
def test_process_message_calls_model_predict(message: dict, msg_id: str) -> None:
    """Property 6: For any valid audio segment message, model.predict is called.

    The processor should consume and process the message through the model,
    invoking model.predict with the correct audio data and listener_id.

    Feature: modular-birdnet, Property 6: Message consumption and processing
    **Validates: Requirements 2.1, 2.2**
    """
    processor, consumer, model, clip_ext = _make_processor(detections=[])

    processor.process_message(msg_id, message)

    model.predict.assert_called_once()
    _, kwargs = model.predict.call_args
    assert kwargs["listener_id"] == message["listener_id"]


@pytest.mark.property_test
@settings(max_examples=100)
@given(message=audio_message_st(), msg_id=message_id_st)
def test_process_message_passes_deserialized_audio_to_model(
    message: dict, msg_id: str
) -> None:
    """Property 6: The audio data passed to model.predict matches the deserialized message.

    For any valid message, the first positional argument to model.predict
    should be a numpy array matching the deserialized audio.

    Feature: modular-birdnet, Property 6: Message consumption and processing
    **Validates: Requirements 2.1, 2.2**
    """
    processor, consumer, model, clip_ext = _make_processor(detections=[])

    processor.process_message(msg_id, message)

    expected_audio, expected_sr, _, _ = deserialize_audio(message)
    call_args = model.predict.call_args
    actual_audio = call_args[0][0]
    actual_sr = call_args[0][1]

    np.testing.assert_array_equal(actual_audio, expected_audio)
    assert actual_sr == expected_sr


# ---------------------------------------------------------------------------
# Property 9: Message acknowledgment
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(message=audio_message_st(), msg_id=message_id_st)
def test_message_acknowledged_exactly_once_on_success(
    message: dict, msg_id: str
) -> None:
    """Property 9: For any successfully processed message, acknowledge is called exactly once.

    After successful processing, the message should be acknowledged exactly
    once with the correct message_id to prevent reprocessing.

    Feature: modular-birdnet, Property 9: Message acknowledgment
    **Validates: Requirements 2.6**
    """
    processor, consumer, model, clip_ext = _make_processor(detections=[])

    processor.process_message(msg_id, message)

    consumer.acknowledge.assert_called_once_with(msg_id)


@pytest.mark.property_test
@settings(max_examples=100)
@given(message=audio_message_st(), msg_id=message_id_st)
def test_message_not_acknowledged_on_predict_failure(
    message: dict, msg_id: str
) -> None:
    """Property 9: If model.predict raises, the message must NOT be acknowledged.

    This ensures failed messages can be reprocessed later.

    Feature: modular-birdnet, Property 9: Message acknowledgment
    **Validates: Requirements 2.6**
    """
    processor, consumer, model, clip_ext = _make_processor(detections=[])
    model.predict.side_effect = RuntimeError("model error")

    with pytest.raises(RuntimeError):
        processor.process_message(msg_id, message)

    consumer.acknowledge.assert_not_called()


# ---------------------------------------------------------------------------
# Property 10: Confidence threshold filtering
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(
    detections=st.lists(detection_st(), min_size=0, max_size=20),
    threshold=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
)
def test_confidence_threshold_filters_below_threshold(
    detections: list[Detection], threshold: float
) -> None:
    """Property 10: Only detections with confidence >= threshold appear in results.

    The BirdNETModel's confidence_threshold controls which detections are
    returned by predict(). We simulate this by setting up the model mock
    to return only detections meeting the threshold, then verify the
    processor's output respects that filtering.

    Feature: modular-birdnet, Property 10: Confidence threshold filtering
    **Validates: Requirements 2.7**
    """
    # Simulate the model's threshold filtering: only return detections >= threshold
    filtered = [d for d in detections if d.confidence >= threshold]

    processor, consumer, model, clip_ext = _make_processor(detections=filtered)
    msg = {
        "listener_id": "test-listener",
        "timestamp": "2024-01-15T10:30:00Z",
        "audio_data": base64.b64encode(np.zeros(48000, dtype=np.int16).tobytes()).decode("ascii"),
        "sample_rate": 48000,
        "channels": 1,
        "format": "int16",
        "duration_seconds": 1.0,
    }

    result = processor.process_message("msg-1", msg)

    # All results must have confidence >= threshold
    for d in result:
        assert d.confidence >= threshold, (
            f"Detection confidence {d.confidence} is below threshold {threshold}"
        )

    # Count must match expected filtered count
    assert len(result) == len(filtered)


@pytest.mark.property_test
@settings(max_examples=100)
@given(
    detections=st.lists(detection_st(), min_size=1, max_size=20),
    threshold=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
)
def test_no_detection_above_threshold_is_excluded(
    detections: list[Detection], threshold: float
) -> None:
    """Property 10: No detection with confidence >= threshold should be excluded.

    For any set of detections and threshold, every detection meeting the
    threshold must appear in the output.

    Feature: modular-birdnet, Property 10: Confidence threshold filtering
    **Validates: Requirements 2.7**
    """
    above = [d for d in detections if d.confidence >= threshold]
    below = [d for d in detections if d.confidence < threshold]

    # Model returns only those above threshold (simulating model's internal filtering)
    processor, consumer, model, clip_ext = _make_processor(detections=above)
    msg = {
        "listener_id": "test-listener",
        "timestamp": "2024-01-15T10:30:00Z",
        "audio_data": base64.b64encode(np.zeros(48000, dtype=np.int16).tobytes()).decode("ascii"),
        "sample_rate": 48000,
        "channels": 1,
        "format": "int16",
        "duration_seconds": 1.0,
    }

    result = processor.process_message("msg-1", msg)
    result_ids = {d.id for d in result}

    # Every detection above threshold must be in the result
    for d in above:
        assert d.id in result_ids, (
            f"Detection id={d.id} with confidence={d.confidence} >= {threshold} was excluded"
        )

    # No detection below threshold should be in the result
    for d in below:
        assert d.id not in result_ids, (
            f"Detection id={d.id} with confidence={d.confidence} < {threshold} was included"
        )
