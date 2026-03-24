"""Property-based tests for the AudioCapture module.

Feature: modular-birdnet
Property 2: Audio segmentation consistency
Property 5: Audio configuration application
Validates: Requirements 1.3, 1.7
"""

from __future__ import annotations

import sys
from unittest.mock import MagicMock

# Mock pyaudio before importing audio_capture (pyaudio may not be installed)
_mock_pyaudio = MagicMock()
_mock_pyaudio.paInt16 = 8
_mock_pyaudio.paInt32 = 2
_mock_pyaudio.paFloat32 = 1
_mock_pyaudio.paInt8 = 16
_mock_pyaudio.paUInt8 = 32
sys.modules["pyaudio"] = _mock_pyaudio

import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st

from listener.audio_capture import (
    AudioCapture,
    BYTES_PER_SAMPLE,
    FORMAT_MAP,
)


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Valid segment durations (seconds) – keep reasonable to avoid huge allocations
duration_st = st.floats(min_value=0.5, max_value=30.0, allow_nan=False, allow_infinity=False)

# Valid sample rates used in audio applications
sample_rate_st = st.sampled_from([8000, 16000, 22050, 44100, 48000])

# Valid channel counts
channels_st = st.sampled_from([1, 2])

# Valid audio formats that AudioCapture supports
format_st = st.sampled_from(["int16", "float32"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_fake_audio_bytes(
    sample_rate: int,
    channels: int,
    duration: float,
    fmt: str,
) -> bytes:
    """Create fake audio bytes of the expected size for one chunk."""
    frames = int(sample_rate * duration)
    bps = BYTES_PER_SAMPLE[fmt]
    return b"\x00" * (frames * channels * bps)


def _make_mock_pa_and_stream(
    sample_rate: int,
    channels: int,
    duration: float,
    fmt: str,
):
    """Return a (mock_pa, mock_stream) pair wired to return correct-sized data."""
    mock_stream = MagicMock()
    fake_data = _make_fake_audio_bytes(sample_rate, channels, duration, fmt)
    mock_stream.read.return_value = fake_data

    mock_pa = MagicMock()
    mock_pa.open.return_value = mock_stream
    return mock_pa, mock_stream


# ---------------------------------------------------------------------------
# Property 2: Audio segmentation consistency
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(duration=duration_st)
def test_audio_segmentation_consistency(duration: float) -> None:
    """Property 2: Audio segmentation consistency.

    For any configured segment duration, captured audio should be split into
    segments matching that duration (within tolerance).

    Feature: modular-birdnet, Property 2: Audio segmentation consistency
    **Validates: Requirements 1.3**
    """
    sample_rate = 48000
    channels = 1
    fmt = "int16"

    mock_pa, mock_stream = _make_mock_pa_and_stream(
        sample_rate, channels, duration, fmt,
    )

    ac = AudioCapture(
        sample_rate=sample_rate,
        channels=channels,
        chunk_duration_seconds=duration,
        format=fmt,
        listener_id="prop-test",
        pyaudio_instance=mock_pa,
    )

    ac.start_capture()
    try:
        segment = ac.get_audio_segment(timeout=5.0)

        # The segment's reported duration must match the configured duration
        assert segment.duration_seconds == pytest.approx(duration), (
            f"Expected duration {duration}, got {segment.duration_seconds}"
        )

        # The raw data length must be consistent with the configured duration
        expected_frames = int(sample_rate * duration)
        expected_bytes = expected_frames * channels * BYTES_PER_SAMPLE[fmt]
        assert len(segment.data) == expected_bytes, (
            f"Expected {expected_bytes} bytes, got {len(segment.data)}"
        )
    finally:
        ac.stop_capture()


# ---------------------------------------------------------------------------
# Property 5: Audio configuration application
# ---------------------------------------------------------------------------


@pytest.mark.property_test
@settings(max_examples=100)
@given(
    sample_rate=sample_rate_st,
    channels=channels_st,
    fmt=format_st,
)
def test_audio_configuration_application(
    sample_rate: int,
    channels: int,
    fmt: str,
) -> None:
    """Property 5: Audio configuration application.

    For any valid audio configuration (sample_rate, channels, format),
    captured audio should match the specified parameters.

    Feature: modular-birdnet, Property 5: Audio configuration application
    **Validates: Requirements 1.7**
    """
    duration = 3.0  # fixed duration to focus on config params

    mock_pa, mock_stream = _make_mock_pa_and_stream(
        sample_rate, channels, duration, fmt,
    )

    ac = AudioCapture(
        sample_rate=sample_rate,
        channels=channels,
        chunk_duration_seconds=duration,
        format=fmt,
        listener_id="config-test",
        pyaudio_instance=mock_pa,
    )

    ac.start_capture()
    try:
        # Verify the PyAudio stream was opened with the correct parameters
        mock_pa.open.assert_called_once_with(
            format=FORMAT_MAP[fmt],
            channels=channels,
            rate=sample_rate,
            input=True,
            input_device_index=0,
            frames_per_buffer=int(sample_rate * duration),
        )

        segment = ac.get_audio_segment(timeout=5.0)

        # The segment metadata must reflect the requested configuration
        assert segment.sample_rate == sample_rate, (
            f"Expected sample_rate {sample_rate}, got {segment.sample_rate}"
        )
        assert segment.channels == channels, (
            f"Expected channels {channels}, got {segment.channels}"
        )
        assert segment.format == fmt, (
            f"Expected format '{fmt}', got '{segment.format}'"
        )

        # Data size must be consistent with the configuration
        expected_frames = int(sample_rate * duration)
        expected_bytes = expected_frames * channels * BYTES_PER_SAMPLE[fmt]
        assert len(segment.data) == expected_bytes, (
            f"Expected {expected_bytes} bytes for "
            f"sr={sample_rate} ch={channels} fmt={fmt}, got {len(segment.data)}"
        )
    finally:
        ac.stop_capture()
