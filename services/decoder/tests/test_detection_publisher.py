"""Unit tests for DetectionPublisher.

All HTTP calls are mocked — no real API backend is needed.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

from birdnet_shared.models import Detection
from decoder.detection_publisher import DetectionPublisher


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_detection(**kwargs) -> Detection:
    defaults = dict(
        listener_id="listener-01",
        species_code="AMRO",
        common_name="American Robin",
        scientific_name="Turdus migratorius",
        confidence=0.92,
        start_time=1.0,
        end_time=4.0,
    )
    defaults.update(kwargs)
    return Detection(**defaults)


def _make_publisher(
    client: httpx.Client | None = None,
    backend_url: str = "http://api.local:8000",
    max_retries: int = 3,
    base_delay: float = 0.0,
    max_delay: float = 0.0,
) -> DetectionPublisher:
    return DetectionPublisher(
        backend_url=backend_url,
        max_retries=max_retries,
        base_delay=base_delay,
        max_delay=max_delay,
        http_client=client,
    )


def _mock_response(status_code: int = 201) -> httpx.Response:
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    return resp


# ---------------------------------------------------------------------------
# Successful publishing
# ---------------------------------------------------------------------------


class TestSuccessfulPublishing:
    def test_publish_returns_true_on_201(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 100)

        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(201)
        publisher = _make_publisher(client=client)

        detection = _make_detection()
        result = publisher.publish_detection(detection, str(clip_file), "listener-01")

        assert result is True
        client.post.assert_called_once()

    def test_publish_returns_true_on_200(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 100)

        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(200)
        publisher = _make_publisher(client=client)

        detection = _make_detection()
        result = publisher.publish_detection(detection, str(clip_file), "listener-01")

        assert result is True

    def test_publish_sends_to_correct_url(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 100)

        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(201)
        publisher = _make_publisher(client=client, backend_url="http://myapi:9000")

        detection = _make_detection()
        publisher.publish_detection(detection, str(clip_file), "listener-01")

        call_args = client.post.call_args
        assert call_args[0][0] == "http://myapi:9000/api/v1/detections"


# ---------------------------------------------------------------------------
# Audio clip upload
# ---------------------------------------------------------------------------


class TestAudioClipUpload:
    def test_clip_uploaded_as_multipart(self, tmp_path: Path):
        clip_file = tmp_path / "bird.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 50)

        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(201)
        publisher = _make_publisher(client=client)

        detection = _make_detection()
        publisher.publish_detection(detection, str(clip_file), "listener-01")

        call_kwargs = client.post.call_args[1]
        assert "files" in call_kwargs
        assert "audio_clip" in call_kwargs["files"]

    def test_missing_clip_sends_metadata_only(self):
        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(201)
        publisher = _make_publisher(client=client)

        detection = _make_detection()
        result = publisher.publish_detection(detection, "/nonexistent/clip.wav", "listener-01")

        assert result is True
        call_kwargs = client.post.call_args[1]
        assert "files" not in call_kwargs


# ---------------------------------------------------------------------------
# Metadata completeness
# ---------------------------------------------------------------------------


class TestMetadataCompleteness:
    def test_all_required_metadata_included(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 50)

        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(201)
        publisher = _make_publisher(client=client)

        detection = _make_detection(
            species_code="BLJA",
            common_name="Blue Jay",
            scientific_name="Cyanocitta cristata",
            confidence=0.87,
            start_time=2.5,
            end_time=5.5,
            audio_clip_path="/clips/blja.wav",
        )
        publisher.publish_detection(detection, str(clip_file), "listener-42")

        call_kwargs = client.post.call_args[1]
        data = call_kwargs["data"]

        assert data["species_code"] == "BLJA"
        assert data["common_name"] == "Blue Jay"
        assert data["scientific_name"] == "Cyanocitta cristata"
        assert data["confidence"] == 0.87
        assert data["start_time"] == 2.5
        assert data["end_time"] == 5.5
        assert data["listener_id"] == "listener-42"
        assert data["audio_clip_path"] == "/clips/blja.wav"
        assert "detected_at" in data

    def test_audio_clip_path_defaults_to_empty_string(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 50)

        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(201)
        publisher = _make_publisher(client=client)

        detection = _make_detection()
        detection.audio_clip_path = None
        publisher.publish_detection(detection, str(clip_file), "listener-01")

        call_kwargs = client.post.call_args[1]
        assert call_kwargs["data"]["audio_clip_path"] == ""


# ---------------------------------------------------------------------------
# Retry on transient errors
# ---------------------------------------------------------------------------


class TestRetryOnTransientErrors:
    def test_retries_on_500(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 50)

        client = MagicMock(spec=httpx.Client)
        client.post.side_effect = [
            _mock_response(500),
            _mock_response(500),
            _mock_response(201),
        ]
        publisher = _make_publisher(client=client, max_retries=3)

        detection = _make_detection()
        result = publisher.publish_detection(detection, str(clip_file), "listener-01")

        assert result is True
        assert client.post.call_count == 3

    def test_retries_on_502(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 50)

        client = MagicMock(spec=httpx.Client)
        client.post.side_effect = [
            _mock_response(502),
            _mock_response(201),
        ]
        publisher = _make_publisher(client=client, max_retries=3)

        detection = _make_detection()
        result = publisher.publish_detection(detection, str(clip_file), "listener-01")

        assert result is True
        assert client.post.call_count == 2

    def test_retries_on_connection_error(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 50)

        client = MagicMock(spec=httpx.Client)
        client.post.side_effect = [
            httpx.ConnectError("connection refused"),
            _mock_response(201),
        ]
        publisher = _make_publisher(client=client, max_retries=3)

        detection = _make_detection()
        result = publisher.publish_detection(detection, str(clip_file), "listener-01")

        assert result is True
        assert client.post.call_count == 2

    def test_returns_false_after_all_retries_exhausted(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 50)

        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(503)
        publisher = _make_publisher(client=client, max_retries=3)

        detection = _make_detection()
        result = publisher.publish_detection(detection, str(clip_file), "listener-01")

        assert result is False
        assert client.post.call_count == 3


# ---------------------------------------------------------------------------
# No retry on client errors (4xx)
# ---------------------------------------------------------------------------


class TestNoRetryOnClientErrors:
    def test_no_retry_on_400(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 50)

        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(400)
        publisher = _make_publisher(client=client, max_retries=3)

        detection = _make_detection()
        result = publisher.publish_detection(detection, str(clip_file), "listener-01")

        assert result is False
        assert client.post.call_count == 1

    def test_no_retry_on_404(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 50)

        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(404)
        publisher = _make_publisher(client=client, max_retries=3)

        detection = _make_detection()
        result = publisher.publish_detection(detection, str(clip_file), "listener-01")

        assert result is False
        assert client.post.call_count == 1

    def test_no_retry_on_422(self, tmp_path: Path):
        clip_file = tmp_path / "clip.wav"
        clip_file.write_bytes(b"RIFF" + b"\x00" * 50)

        client = MagicMock(spec=httpx.Client)
        client.post.return_value = _mock_response(422)
        publisher = _make_publisher(client=client, max_retries=3)

        detection = _make_detection()
        result = publisher.publish_detection(detection, str(clip_file), "listener-01")

        assert result is False
        assert client.post.call_count == 1


# ---------------------------------------------------------------------------
# Close / cleanup
# ---------------------------------------------------------------------------


class TestCloseCleanup:
    def test_close_closes_owned_client(self):
        publisher = DetectionPublisher(backend_url="http://api.local:8000")
        # Replace internal client with a mock to verify close
        mock_client = MagicMock(spec=httpx.Client)
        publisher._client = mock_client
        publisher._owns_client = True

        publisher.close()

        mock_client.close.assert_called_once()

    def test_close_does_not_close_injected_client(self):
        client = MagicMock(spec=httpx.Client)
        publisher = _make_publisher(client=client)

        publisher.close()

        client.close.assert_not_called()
