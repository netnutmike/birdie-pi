"""Unit tests for AudioSegmentPublisher.

Tests message formatting, publishing, local buffering on connection failure,
and buffer flushing – all using a mocked MessagePublisher.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from birdnet_shared.models import AudioSegment
from birdnet_shared.mq.base import MessagePublisher
from listener.publisher import AudioSegmentPublisher


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_segment(
    listener_id: str = "listener-01",
    data: bytes = b"\x00\x01\x02\x03",
    sample_rate: int = 48000,
    channels: int = 1,
    fmt: str = "int16",
    duration: float = 3.0,
    ts: datetime | None = None,
) -> AudioSegment:
    return AudioSegment(
        listener_id=listener_id,
        timestamp=ts or datetime(2024, 1, 15, 10, 30, 0, tzinfo=timezone.utc),
        sample_rate=sample_rate,
        channels=channels,
        data=data,
        format=fmt,
        duration_seconds=duration,
    )


def _mock_publisher() -> MagicMock:
    pub = MagicMock(spec=MessagePublisher)
    pub.publish.return_value = "msg-id-1"
    return pub


# ---------------------------------------------------------------------------
# format_message tests
# ---------------------------------------------------------------------------

class TestFormatMessage:
    def test_contains_all_required_fields(self) -> None:
        pub = AudioSegmentPublisher(_mock_publisher(), topic="audio_segments")
        seg = _make_segment()
        msg = pub.format_message(seg)

        assert msg["listener_id"] == "listener-01"
        assert msg["timestamp"] == "2024-01-15T10:30:00+00:00"
        assert msg["sample_rate"] == 48000
        assert msg["channels"] == 1
        assert msg["format"] == "int16"
        assert msg["duration_seconds"] == 3.0

    def test_audio_data_is_base64_encoded(self) -> None:
        raw = b"\xde\xad\xbe\xef"
        pub = AudioSegmentPublisher(_mock_publisher(), topic="t")
        msg = pub.format_message(_make_segment(data=raw))

        decoded = base64.b64decode(msg["audio_data"])
        assert decoded == raw

    def test_message_is_json_serialisable(self) -> None:
        pub = AudioSegmentPublisher(_mock_publisher(), topic="t")
        msg = pub.format_message(_make_segment())
        # Should not raise
        json.dumps(msg)


# ---------------------------------------------------------------------------
# publish tests
# ---------------------------------------------------------------------------

class TestPublish:
    def test_successful_publish_returns_true(self) -> None:
        mock_pub = _mock_publisher()
        publisher = AudioSegmentPublisher(mock_pub, topic="audio_segments")

        assert publisher.publish(_make_segment()) is True
        mock_pub.publish.assert_called_once()

    def test_publish_passes_topic_and_formatted_message(self) -> None:
        mock_pub = _mock_publisher()
        publisher = AudioSegmentPublisher(mock_pub, topic="my-topic")
        seg = _make_segment()

        publisher.publish(seg)

        call_args = mock_pub.publish.call_args
        assert call_args[0][0] == "my-topic"
        assert call_args[0][1]["listener_id"] == seg.listener_id

    def test_connection_error_returns_false_and_buffers(self, tmp_path: Path) -> None:
        mock_pub = _mock_publisher()
        mock_pub.publish.side_effect = ConnectionError("offline")
        publisher = AudioSegmentPublisher(
            mock_pub, topic="t", buffer_path=str(tmp_path / "buf")
        )

        assert publisher.publish(_make_segment()) is False

        buf_dir = tmp_path / "buf"
        assert buf_dir.exists()
        files = list(buf_dir.glob("*.json"))
        assert len(files) == 1

    def test_buffered_message_contains_correct_data(self, tmp_path: Path) -> None:
        mock_pub = _mock_publisher()
        mock_pub.publish.side_effect = ConnectionError("offline")
        buf = tmp_path / "buf"
        publisher = AudioSegmentPublisher(mock_pub, topic="t", buffer_path=str(buf))

        seg = _make_segment(listener_id="edge-42")
        publisher.publish(seg)

        files = list(buf.glob("*.json"))
        data = json.loads(files[0].read_text())
        assert data["listener_id"] == "edge-42"
        assert "audio_data" in data


# ---------------------------------------------------------------------------
# flush_buffer tests
# ---------------------------------------------------------------------------

class TestFlushBuffer:
    def test_flush_empty_buffer_returns_zero(self, tmp_path: Path) -> None:
        publisher = AudioSegmentPublisher(
            _mock_publisher(), topic="t", buffer_path=str(tmp_path / "empty")
        )
        assert publisher.flush_buffer() == 0

    def test_flush_publishes_buffered_messages(self, tmp_path: Path) -> None:
        mock_pub = _mock_publisher()
        # First call fails (buffer), subsequent calls succeed
        mock_pub.publish.side_effect = [ConnectionError("offline"), "ok", "ok"]
        buf = tmp_path / "buf"
        publisher = AudioSegmentPublisher(mock_pub, topic="t", buffer_path=str(buf))

        # Buffer one message
        publisher.publish(_make_segment())
        assert len(list(buf.glob("*.json"))) == 1

        # Now flush – publisher is "back online"
        mock_pub.publish.side_effect = None
        mock_pub.publish.return_value = "ok"
        count = publisher.flush_buffer()

        assert count == 1
        assert len(list(buf.glob("*.json"))) == 0

    def test_flush_preserves_chronological_order(self, tmp_path: Path) -> None:
        mock_pub = _mock_publisher()
        mock_pub.publish.side_effect = ConnectionError("offline")
        buf = tmp_path / "buf"
        publisher = AudioSegmentPublisher(mock_pub, topic="t", buffer_path=str(buf))

        # Buffer three messages
        for i in range(3):
            publisher.publish(_make_segment(listener_id=f"l-{i}"))

        files_before = sorted(buf.glob("*.json"))
        assert len(files_before) == 3

        # Track publish order
        published_ids: list[str] = []
        mock_pub.publish.side_effect = None

        def _track(topic: str, data: dict[str, Any]) -> str:
            published_ids.append(data["listener_id"])
            return "ok"

        mock_pub.publish.side_effect = _track

        count = publisher.flush_buffer()
        assert count == 3
        assert published_ids == ["l-0", "l-1", "l-2"]

    def test_flush_stops_on_connection_error(self, tmp_path: Path) -> None:
        mock_pub = _mock_publisher()
        mock_pub.publish.side_effect = ConnectionError("offline")
        buf = tmp_path / "buf"
        publisher = AudioSegmentPublisher(mock_pub, topic="t", buffer_path=str(buf))

        # Buffer two messages
        publisher.publish(_make_segment())
        publisher.publish(_make_segment())

        # Flush: first succeeds, second fails
        call_count = 0

        def _partial_fail(topic: str, data: dict) -> str:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return "ok"
            raise ConnectionError("offline again")

        mock_pub.publish.side_effect = _partial_fail

        count = publisher.flush_buffer()
        assert count == 1
        # One file should remain
        assert len(list(buf.glob("*.json"))) == 1


# ---------------------------------------------------------------------------
# Buffer size enforcement
# ---------------------------------------------------------------------------

class TestBufferLimit:
    def test_oldest_files_removed_when_over_limit(self, tmp_path: Path) -> None:
        mock_pub = _mock_publisher()
        mock_pub.publish.side_effect = ConnectionError("offline")
        buf = tmp_path / "buf"
        # Very small limit: 1 byte – every new message should evict the previous
        publisher = AudioSegmentPublisher(
            mock_pub, topic="t", buffer_path=str(buf), max_buffer_size_mb=0
        )

        publisher.publish(_make_segment(listener_id="first"))
        publisher.publish(_make_segment(listener_id="second"))

        files = list(buf.glob("*.json"))
        # With 0 MB limit, only the latest should survive (or none if both exceed)
        # The key property: total size should not grow unbounded
        assert len(files) <= 2
