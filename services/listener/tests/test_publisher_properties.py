"""Property-based tests for AudioSegmentPublisher.

Feature: modular-birdnet
Property 3: Message publishing completeness
Property 4: Network failure buffering
Validates: Requirements 1.4, 1.5, 1.6
"""

from __future__ import annotations

import base64
import json
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st

from birdnet_shared.models import AudioSegment
from birdnet_shared.mq.base import MessagePublisher
from listener.publisher import AudioSegmentPublisher


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Valid listener IDs – non-empty printable strings
listener_id_st = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "Pd")),
    min_size=1,
    max_size=50,
)

# Valid sample rates
sample_rate_st = st.sampled_from([8000, 16000, 22050, 44100, 48000])

# Valid channel counts
channels_st = st.sampled_from([1, 2])

# Valid audio formats
format_st = st.sampled_from(["int16", "float32", "int32"])

# Duration in seconds
duration_st = st.floats(min_value=0.1, max_value=30.0, allow_nan=False, allow_infinity=False)

# Non-empty raw audio bytes (small to keep tests fast)
audio_data_st = st.binary(min_size=1, max_size=4096)

# Timestamps – aware datetimes in a reasonable range
timestamp_st = st.datetimes(
    min_value=datetime(2020, 1, 1),
    max_value=datetime(2030, 12, 31),
    timezones=st.just(timezone.utc),
)


@st.composite
def audio_segment_st(draw: st.DrawFn) -> AudioSegment:
    """Generate a random valid AudioSegment."""
    return AudioSegment(
        listener_id=draw(listener_id_st),
        timestamp=draw(timestamp_st),
        sample_rate=draw(sample_rate_st),
        channels=draw(channels_st),
        data=draw(audio_data_st),
        format=draw(format_st),
        duration_seconds=draw(duration_st),
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

REQUIRED_MESSAGE_FIELDS = {
    "listener_id",
    "timestamp",
    "audio_data",
    "sample_rate",
    "channels",
    "format",
    "duration_seconds",
}


def _mock_publisher(*, fail: bool = False) -> MagicMock:
    """Create a mock MessagePublisher.

    Args:
        fail: If True, ``publish`` raises ``ConnectionError``.
    """
    pub = MagicMock(spec=MessagePublisher)
    if fail:
        pub.publish.side_effect = ConnectionError("offline")
    else:
        pub.publish.return_value = "msg-id"
    return pub


# ---------------------------------------------------------------------------
# Property 3: Message publishing completeness
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(segment=audio_segment_st())
def test_message_contains_all_required_fields(segment: AudioSegment) -> None:
    """Property 3: Message publishing completeness – all fields present.

    For any completed audio segment, the formatted message must contain
    every required metadata field.

    Feature: modular-birdnet, Property 3: Message publishing completeness
    **Validates: Requirements 1.4, 1.5**
    """
    mock_pub = _mock_publisher()
    publisher = AudioSegmentPublisher(mock_pub, topic="audio_segments")

    message = publisher.format_message(segment)

    missing = REQUIRED_MESSAGE_FIELDS - set(message.keys())
    assert not missing, f"Missing required fields: {missing}"


@pytest.mark.property_test
@settings(max_examples=100)
@given(segment=audio_segment_st())
def test_message_metadata_matches_segment(segment: AudioSegment) -> None:
    """Property 3: Message publishing completeness – field values correct.

    For any completed audio segment, the published message metadata must
    match the original segment values exactly.

    Feature: modular-birdnet, Property 3: Message publishing completeness
    **Validates: Requirements 1.4, 1.5**
    """
    mock_pub = _mock_publisher()
    publisher = AudioSegmentPublisher(mock_pub, topic="audio_segments")

    message = publisher.format_message(segment)

    # Scalar metadata must match exactly
    assert message["listener_id"] == segment.listener_id
    assert message["sample_rate"] == segment.sample_rate
    assert message["channels"] == segment.channels
    assert message["format"] == segment.format
    assert message["duration_seconds"] == segment.duration_seconds

    # Timestamp must round-trip through ISO format
    assert message["timestamp"] == segment.timestamp.isoformat()

    # Audio data must be valid base64 that decodes to the original bytes
    decoded = base64.b64decode(message["audio_data"])
    assert decoded == segment.data


@pytest.mark.property_test
@settings(max_examples=100)
@given(segment=audio_segment_st())
def test_publish_sends_formatted_message_to_topic(segment: AudioSegment) -> None:
    """Property 3: Message publishing completeness – publish call.

    For any completed audio segment, ``publish`` must forward the correctly
    formatted message to the configured topic on the underlying publisher.

    Feature: modular-birdnet, Property 3: Message publishing completeness
    **Validates: Requirements 1.4, 1.5**
    """
    mock_pub = _mock_publisher()
    topic = "audio_segments"
    publisher = AudioSegmentPublisher(mock_pub, topic=topic)

    result = publisher.publish(segment)

    assert result is True
    mock_pub.publish.assert_called_once()
    call_args = mock_pub.publish.call_args[0]
    assert call_args[0] == topic

    sent_message = call_args[1]
    assert sent_message["listener_id"] == segment.listener_id
    assert sent_message["sample_rate"] == segment.sample_rate


# ---------------------------------------------------------------------------
# Property 4: Network failure buffering
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(segments=st.lists(audio_segment_st(), min_size=1, max_size=10))
def test_segments_buffered_on_connection_failure(
    segments: list[AudioSegment],
) -> None:
    """Property 4: Network failure buffering – segments are buffered.

    For any audio segments captured during a network outage, each must be
    saved to the local buffer directory.

    Feature: modular-birdnet, Property 4: Network failure buffering
    **Validates: Requirements 1.6**
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        mock_pub = _mock_publisher(fail=True)
        buf = Path(tmp_dir) / "buf"
        publisher = AudioSegmentPublisher(mock_pub, topic="t", buffer_path=str(buf))

        for seg in segments:
            result = publisher.publish(seg)
            assert result is False, "publish must return False during outage"

        buffered_files = sorted(buf.glob("*.json"))
        assert len(buffered_files) == len(segments), (
            f"Expected {len(segments)} buffered files, found {len(buffered_files)}"
        )

        # Each buffered file must be valid JSON with the required fields
        for f in buffered_files:
            data = json.loads(f.read_text(encoding="utf-8"))
            missing = REQUIRED_MESSAGE_FIELDS - set(data.keys())
            assert not missing, f"Buffered message missing fields: {missing}"


@pytest.mark.property_test
@settings(max_examples=100)
@given(segments=st.lists(audio_segment_st(), min_size=2, max_size=10))
def test_flush_publishes_in_chronological_order(
    segments: list[AudioSegment],
) -> None:
    """Property 4: Network failure buffering – chronological flush order.

    For any buffered segments, flushing must publish them in the same
    chronological order they were buffered (FIFO).

    Feature: modular-birdnet, Property 4: Network failure buffering
    **Validates: Requirements 1.6**
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        mock_pub = _mock_publisher(fail=True)
        buf = Path(tmp_dir) / "buf"
        publisher = AudioSegmentPublisher(mock_pub, topic="t", buffer_path=str(buf))

        # Buffer all segments during "outage"
        for seg in segments:
            publisher.publish(seg)

        # Record the order of listener_ids as buffered (file sort order)
        buffered_files = sorted(buf.glob("*.json"))
        expected_order = [
            json.loads(f.read_text(encoding="utf-8"))["listener_id"]
            for f in buffered_files
        ]

        # "Restore" connectivity and flush
        published_ids: list[str] = []

        def _track(topic: str, data: dict[str, Any]) -> str:
            published_ids.append(data["listener_id"])
            return "ok"

        mock_pub.publish.side_effect = _track

        count = publisher.flush_buffer()

        assert count == len(segments)
        assert published_ids == expected_order, (
            f"Flush order mismatch: expected {expected_order}, got {published_ids}"
        )


@pytest.mark.property_test
@settings(max_examples=100)
@given(segment=audio_segment_st())
def test_buffered_message_matches_original(
    segment: AudioSegment,
) -> None:
    """Property 4: Network failure buffering – data integrity.

    For any audio segment buffered during an outage, the buffered message
    must contain the same data as the original formatted message.

    Feature: modular-birdnet, Property 4: Network failure buffering
    **Validates: Requirements 1.6**
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        mock_pub = _mock_publisher(fail=True)
        buf = Path(tmp_dir) / "buf"
        publisher = AudioSegmentPublisher(mock_pub, topic="t", buffer_path=str(buf))

        # Get the expected formatted message
        expected = publisher.format_message(segment)

        # Buffer via failed publish
        publisher.publish(segment)

        buffered_files = list(buf.glob("*.json"))
        assert len(buffered_files) == 1

        actual = json.loads(buffered_files[0].read_text(encoding="utf-8"))
        assert actual == expected, "Buffered message does not match formatted message"
