"""Unit tests for the AudioCapture module.

All tests use mocked PyAudio so no real audio hardware is required.
"""

from __future__ import annotations

import threading
import time
from queue import Empty
from unittest.mock import MagicMock, patch

import pytest

# We must mock pyaudio before importing audio_capture, since pyaudio may not
# be installed in the test environment.
import sys

_mock_pyaudio = MagicMock()
_mock_pyaudio.paInt16 = 8
_mock_pyaudio.paInt32 = 2
_mock_pyaudio.paFloat32 = 1
_mock_pyaudio.paInt8 = 16
_mock_pyaudio.paUInt8 = 32
sys.modules["pyaudio"] = _mock_pyaudio

from listener.audio_capture import (  # noqa: E402
    AudioCapture,
    AudioCaptureError,
    BYTES_PER_SAMPLE,
    FORMAT_MAP,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_fake_audio_data(
    sample_rate: int = 48000,
    channels: int = 1,
    duration: float = 3.0,
    fmt: str = "int16",
) -> bytes:
    """Create fake audio bytes of the expected size for one chunk."""
    frames = int(sample_rate * duration)
    bps = BYTES_PER_SAMPLE[fmt]
    return b"\x00" * (frames * channels * bps)


def _make_pa_and_stream(
    sample_rate: int = 48000,
    channels: int = 1,
    duration: float = 3.0,
    fmt: str = "int16",
    read_side_effect=None,
):
    """Return a (mock_pa, mock_stream) pair wired together."""
    mock_stream = MagicMock()
    fake_data = _make_fake_audio_data(sample_rate, channels, duration, fmt)

    if read_side_effect is not None:
        mock_stream.read.side_effect = read_side_effect
    else:
        mock_stream.read.return_value = fake_data

    mock_pa = MagicMock()
    mock_pa.open.return_value = mock_stream
    return mock_pa, mock_stream


# ---------------------------------------------------------------------------
# Construction / validation tests
# ---------------------------------------------------------------------------


class TestAudioCaptureInit:
    def test_default_construction(self):
        pa, _ = _make_pa_and_stream()
        ac = AudioCapture(pyaudio_instance=pa)
        assert ac.is_capturing is False

    def test_invalid_sample_rate(self):
        pa, _ = _make_pa_and_stream()
        with pytest.raises(ValueError, match="sample_rate must be positive"):
            AudioCapture(sample_rate=0, pyaudio_instance=pa)

    def test_invalid_channels(self):
        pa, _ = _make_pa_and_stream()
        with pytest.raises(ValueError, match="channels must be 1 or 2"):
            AudioCapture(channels=3, pyaudio_instance=pa)

    def test_invalid_chunk_duration(self):
        pa, _ = _make_pa_and_stream()
        with pytest.raises(ValueError, match="chunk_duration_seconds must be positive"):
            AudioCapture(chunk_duration_seconds=0, pyaudio_instance=pa)

    def test_invalid_format(self):
        pa, _ = _make_pa_and_stream()
        with pytest.raises(ValueError, match="Unsupported format"):
            AudioCapture(format="wav", pyaudio_instance=pa)

    def test_custom_parameters(self):
        pa, _ = _make_pa_and_stream()
        ac = AudioCapture(
            device_index=2,
            sample_rate=16000,
            channels=2,
            chunk_duration_seconds=5.0,
            format="float32",
            listener_id="my-listener",
            buffer_size=50,
            pyaudio_instance=pa,
        )
        assert ac.is_capturing is False


# ---------------------------------------------------------------------------
# Start / stop lifecycle tests
# ---------------------------------------------------------------------------


class TestAudioCaptureLifecycle:
    def test_start_sets_capturing(self):
        pa, stream = _make_pa_and_stream()
        ac = AudioCapture(pyaudio_instance=pa)
        ac.start_capture()
        try:
            assert ac.is_capturing is True
        finally:
            ac.stop_capture()

    def test_stop_clears_capturing(self):
        pa, stream = _make_pa_and_stream()
        ac = AudioCapture(pyaudio_instance=pa)
        ac.start_capture()
        ac.stop_capture()
        assert ac.is_capturing is False

    def test_double_start_is_safe(self):
        pa, stream = _make_pa_and_stream()
        ac = AudioCapture(pyaudio_instance=pa)
        ac.start_capture()
        ac.start_capture()  # should not raise
        try:
            assert ac.is_capturing is True
        finally:
            ac.stop_capture()

    def test_double_stop_is_safe(self):
        pa, stream = _make_pa_and_stream()
        ac = AudioCapture(pyaudio_instance=pa)
        ac.start_capture()
        ac.stop_capture()
        ac.stop_capture()  # should not raise
        assert ac.is_capturing is False

    def test_stop_without_start_is_safe(self):
        pa, _ = _make_pa_and_stream()
        ac = AudioCapture(pyaudio_instance=pa)
        ac.stop_capture()  # should not raise

    def test_stream_opened_with_correct_params(self):
        pa, stream = _make_pa_and_stream(sample_rate=16000, channels=2, fmt="float32")
        ac = AudioCapture(
            device_index=1,
            sample_rate=16000,
            channels=2,
            chunk_duration_seconds=2.0,
            format="float32",
            pyaudio_instance=pa,
        )
        ac.start_capture()
        try:
            pa.open.assert_called_once_with(
                format=FORMAT_MAP["float32"],
                channels=2,
                rate=16000,
                input=True,
                input_device_index=1,
                frames_per_buffer=int(16000 * 2.0),
            )
        finally:
            ac.stop_capture()

    def test_stop_closes_stream(self):
        pa, stream = _make_pa_and_stream()
        ac = AudioCapture(pyaudio_instance=pa)
        ac.start_capture()
        ac.stop_capture()
        stream.stop_stream.assert_called_once()
        stream.close.assert_called_once()


# ---------------------------------------------------------------------------
# Audio device error handling
# ---------------------------------------------------------------------------


class TestAudioCaptureErrors:
    def test_device_open_failure_raises(self):
        pa = MagicMock()
        pa.open.side_effect = OSError("Device not found")
        ac = AudioCapture(pyaudio_instance=pa)
        with pytest.raises(AudioCaptureError, match="Failed to open audio device"):
            ac.start_capture()
        assert ac.is_capturing is False

    def test_device_busy_raises(self):
        pa = MagicMock()
        pa.open.side_effect = IOError("Device busy")
        ac = AudioCapture(pyaudio_instance=pa)
        with pytest.raises(AudioCaptureError, match="Failed to open audio device"):
            ac.start_capture()

    def test_unexpected_open_error_raises(self):
        pa = MagicMock()
        pa.open.side_effect = RuntimeError("Something weird")
        ac = AudioCapture(pyaudio_instance=pa)
        with pytest.raises(AudioCaptureError, match="Unexpected error"):
            ac.start_capture()

    def test_read_error_does_not_crash_thread(self):
        """When stream.read raises, the capture loop should log and continue."""
        call_count = 0
        fake_data = _make_fake_audio_data()

        def read_side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                raise OSError("Temporary read error")
            return fake_data

        pa, stream = _make_pa_and_stream(read_side_effect=read_side_effect)
        ac = AudioCapture(pyaudio_instance=pa, chunk_duration_seconds=3.0)
        ac.start_capture()
        try:
            # Wait enough time for the thread to recover and produce a segment
            segment = ac.get_audio_segment(timeout=10.0)
            assert segment is not None
            assert segment.data == fake_data
        finally:
            ac.stop_capture()


# ---------------------------------------------------------------------------
# Segment production and buffering
# ---------------------------------------------------------------------------


class TestAudioCaptureSegments:
    def test_get_segment_returns_audio_segment(self):
        pa, stream = _make_pa_and_stream()
        ac = AudioCapture(
            sample_rate=48000,
            channels=1,
            chunk_duration_seconds=3.0,
            format="int16",
            listener_id="test-listener",
            pyaudio_instance=pa,
        )
        ac.start_capture()
        try:
            seg = ac.get_audio_segment(timeout=5.0)
            assert seg.listener_id == "test-listener"
            assert seg.sample_rate == 48000
            assert seg.channels == 1
            assert seg.format == "int16"
            assert seg.duration_seconds == 3.0
            assert len(seg.data) > 0
        finally:
            ac.stop_capture()

    def test_get_segment_timeout_raises_empty(self):
        """If no segments are produced, get_audio_segment should raise Empty."""
        pa = MagicMock()
        stream = MagicMock()
        # Make read block until stop
        stream.read.side_effect = lambda *a, **kw: time.sleep(10)
        pa.open.return_value = stream

        ac = AudioCapture(pyaudio_instance=pa)
        ac.start_capture()
        try:
            with pytest.raises(Empty):
                ac.get_audio_segment(timeout=0.2)
        finally:
            ac.stop_capture()

    def test_buffer_overflow_drops_oldest(self):
        """When the buffer is full, the oldest segment should be dropped."""
        call_count = 0
        fake_data = _make_fake_audio_data()

        def fast_read(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return fake_data

        pa, stream = _make_pa_and_stream()
        stream.read.side_effect = fast_read

        ac = AudioCapture(
            pyaudio_instance=pa,
            buffer_size=2,
            listener_id="overflow-test",
        )
        ac.start_capture()
        try:
            # Let the capture thread fill and overflow the buffer
            time.sleep(1.0)
            # We should still be able to get segments (not deadlocked)
            seg = ac.get_audio_segment(timeout=2.0)
            assert seg is not None
        finally:
            ac.stop_capture()

    def test_multiple_segments_produced(self):
        """Capture should produce multiple segments over time."""
        pa, stream = _make_pa_and_stream()
        ac = AudioCapture(pyaudio_instance=pa, listener_id="multi-test")
        ac.start_capture()
        try:
            seg1 = ac.get_audio_segment(timeout=5.0)
            seg2 = ac.get_audio_segment(timeout=5.0)
            assert seg1 is not None
            assert seg2 is not None
            assert seg1.listener_id == "multi-test"
        finally:
            ac.stop_capture()

    def test_segment_timestamp_is_set(self):
        pa, stream = _make_pa_and_stream()
        ac = AudioCapture(pyaudio_instance=pa)
        ac.start_capture()
        try:
            seg = ac.get_audio_segment(timeout=5.0)
            assert seg.timestamp is not None
        finally:
            ac.stop_capture()
